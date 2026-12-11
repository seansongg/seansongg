"""Runs: storage, locks, the step log (Ctx), starting a run and the shared run view (get_run)."""
import asyncio
import contextvars
import json
import threading
import traceback
import uuid
from datetime import datetime, timezone

from .. import assets, direction, motion_stats, listing, products, review, store
from .. import recipes  # the package: names other parts or tests may swap are read from it when used


ACT: dict = {}            # name -> async callable, filled by bind()
POLL = 3                  # parts read it as recipes.POLL, where tests set it
_tasks: set = set()


# what the person wrote for the run being worked on, so a paid prompt naming something nobody asked for is caught
# before it is sent (a car in 4 of 6 paid mug pictures, 2026-12-11)
OWN = contextvars.ContextVar("own_text", default=None)
CHECKED = ("images", "generate")      # the paid actions whose prompt the studio writes


class PromptProblem(ValueError):
    pass


def _checked(name: str, fn):
    def call(prompt, *a, **k):
        own = OWN.get()
        if own is not None and isinstance(prompt, str):
            from .. import promptlint
            notes = promptlint.check(prompt, own)
            if notes:
                import os
                if os.getenv("STUDIO_DEBUG_PROMPTS"):
                    print("PROMPT REFUSED:", notes, "\nOWN:", own[:400], "\nPROMPT:", prompt)
                raise PromptProblem(f"Nothing was sent: the prompt for this {'picture' if name == 'images' else 'clip'} "
                                    f"has a problem. {notes[0]}")
        return fn(prompt, *a, **k)
    call.__wrapped__ = fn
    return call


def bind(actions: dict) -> None:
    ACT.update({k: (_checked(k, v) if k in CHECKED else v) for k, v in actions.items()})


def _own_text(f: dict) -> str:
    """Everything the person wrote for this run: what a prompt may name without inviting something nobody asked for."""
    card = products.get(f.get("product_card")) or {}
    bits = [str(v) for k, v in f.items() if not k.startswith("_") and isinstance(v, str)]
    bits += [sh.get("text") or "" for sh in f.get("_shots") or []]
    bits += [str(x) for x in card.get("facts") or []] + [str(card.get("name") or "")]
    try:                                  # the brand kit's look and words are the person's too
        brand = ACT["brand"](f.get("brand_kit"))[0] if "brand" in ACT else {}
        bits += [str(v) for v in brand.values() if isinstance(v, str)]
    except Exception:  # noqa: BLE001 - a missing kit adds nothing
        pass
    return " ".join(bits)



def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


SCHEMA = """
create table if not exists runs (
  id text primary key, created_at text, updated_at text, recipe text, status text,
  fields text, steps text, outputs text, error text, project_code text
);"""


def init() -> None:
    with store.conn() as c:
        c.executescript(SCHEMA)


def _save(run: dict) -> None:
    run["updated_at"] = now()
    with store.conn() as c:
        c.execute("""insert or replace into runs values (?,?,?,?,?,?,?,?,?,?)""",
                  (run["id"], run["created_at"], run["updated_at"], run["recipe"], run["status"],
                   json.dumps(run["fields"]), json.dumps(run["steps"]), json.dumps(run["outputs"]),
                   run.get("error"), run.get("project_code")))


def list_runs(limit: int = 30) -> list[dict]:
    with store.conn() as c:
        rows = c.execute("select * from runs order by created_at desc limit ?", (limit,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        for k in ("fields", "steps", "outputs"):
            d[k] = json.loads(d[k] or "null")
        out.append(d)
    return out


class Ctx:
    """What a template's run() can use: the studio's actions, waiting, and the step log."""

    def __init__(self, run: dict):
        self.run = run
        self.act = ACT
        self._mark()

    def _mark(self) -> None:
        import copy
        self._fields = copy.deepcopy(self.run["fields"])
        self._outs = copy.deepcopy(self.run["outputs"])

    def save(self) -> None:
        """Save what the runner changed, on top of the run as stored now. The runner used to write its whole copy,
        made when the run started, over edits made meanwhile (a headline changed while the music was being made was
        undone at the next step) (2026-12-11)."""
        with _run_lock(self.run["id"]):
            try:
                cur = get_run(self.run["id"])
            except Exception:  # noqa: BLE001 - not stored yet
                cur = None
            if cur:
                mine, miss = self.run["fields"], object()
                changed = {k for k in set(mine) | set(self._fields) if mine.get(k, miss) != self._fields.get(k, miss)}
                merged = dict(cur["fields"])
                for k in changed:
                    if k in mine:
                        merged[k] = mine[k]
                    else:
                        merged.pop(k, None)
                mine.clear()
                mine.update(merged)                       # the recipe keeps its reference and sees the edits
                new = [o for o in self.run["outputs"] if o not in self._outs]
                slots = {o.get("slot") for o in new if o.get("slot")}
                self.run["outputs"][:] = [o for o in cur["outputs"] if not (o.get("slot") and o.get("slot") in slots)] + new
            _save(self.run)
            self._mark()

    def step(self, title: str) -> dict:
        s = {"title": title, "status": "running", "jobs": [], "started": now()}
        self.run["steps"].append(s)
        self.save()
        return s

    def done(self, s: dict, note: str = "") -> None:
        s["status"], s["note"], s["ended"] = "done", note, now()
        self.save()

    def add_job(self, s: dict, job: dict) -> dict:
        s["jobs"].append(job["id"])
        self.save()
        return job

    def output(self, label: str, url: str, job_id: str | None = None) -> None:
        self.run["outputs"].append({"label": label, "url": url, "job": job_id})
        self.save()

    async def wait(self, job_ids: list[str], timeout: int = 1800) -> list[dict]:
        """Wait until every job has finished; raise if any failed."""
        waited = 0
        while True:
            jobs = [store.get_job(j) for j in job_ids]
            if all(j["status"] in ("succeeded", "failed", "cancelled") for j in jobs):
                bad = [j for j in jobs if j["status"] != "succeeded"]
                if bad:
                    raise RuntimeError(f"{len(bad)} step(s) failed: {bad[0].get('error') or bad[0]['status']}")
                return jobs
            if waited > timeout:
                raise RuntimeError("A step took too long.")
            await asyncio.sleep(recipes.POLL)
            waited += recipes.POLL


# recipes that work this computer hard (YouTube edits: recognition, cutting, encoding) run one at a time; several
# videos dropped in together wait their turn instead of slowing each other down
_heavy: dict[int, asyncio.Semaphore] = {}       # one queue per event loop (tests run several)


async def _go(run: dict, recipe: dict) -> None:
    ctx = Ctx(run)
    OWN.set(_own_text(run["fields"]))
    try:
        if recipe.get("heavy"):
            sem = _heavy.setdefault(id(asyncio.get_running_loop()), asyncio.Semaphore(1))
            if sem.locked():
                w = ctx.step("Waiting: the video before this one is being made")
                async with sem:
                    ctx.done(w)
                    await recipe["run"](ctx, run["fields"])
            else:
                async with sem:
                    await recipe["run"](ctx, run["fields"])
        else:
            await recipe["run"](ctx, run["fields"])
        run["status"] = "done"
    except Exception as e:  # noqa: BLE001 - show the reason on the run card
        msg = getattr(e, "detail", None) or str(e)
        if hasattr(e, "errors"):   # pydantic: say which field and why, in plain words
            first = e.errors()[0]
            msg = f"{'.'.join(map(str, first.get('loc', [])))}: {first.get('msg')}"
        run["status"], run["error"] = "failed", str(msg)[:400]
        for s in run["steps"]:
            if s["status"] == "running":
                s["status"] = "failed"
        traceback.print_exc()
    ctx.save()


def start(recipe_id: str, fields: dict) -> dict:
    recipe = recipes.RECIPES[recipe_id]
    run = {"id": "run_" + uuid.uuid4().hex[:10], "created_at": now(), "updated_at": now(), "recipe": recipe_id,
           "status": "running", "fields": fields, "steps": [], "outputs": [], "error": None,
           "project_code": fields.get("project_code") or None}
    _save(run)
    t = asyncio.create_task(_go(run, recipe))
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)
    return run


_run_locks: dict[str, threading.Lock] = {}


def _run_lock(rid: str) -> threading.Lock:
    """One change at a time per run: two edits saving the same run at once would undo each other."""
    return _run_locks.setdefault(rid, threading.Lock())


_inflight: set = set()
_inflight_lock = threading.Lock()


def _once(what):
    """A paid action runs once at a time per run (and per scene or shot where `what` names one): a double click or a
    retry checked a busy mark that was only set after the paid jobs had started, so both clicks paid (2026-12-11)."""
    import functools

    def deco(fn):
        @functools.wraps(fn)
        async def wrapped(rid, *a, **k):
            key = (rid, what(rid, *a, **k) if callable(what) else what)
            try:
                OWN.set(_own_text(get_run(rid)["fields"]))
            except KeyError:
                pass
            with _inflight_lock:
                if key in _inflight:
                    raise ValueError("This is already being made: wait for it to finish.")
                _inflight.add(key)
            try:
                return await fn(rid, *a, **k)
            finally:
                with _inflight_lock:
                    _inflight.discard(key)
        return wrapped
    return deco


# ---------------------------------------------------------------- listing review actions

def get_run(rid: str) -> dict:
    with store.conn() as c:
        r = c.execute("select * from runs where id = ?", (rid,)).fetchone()
    if not r:
        raise KeyError(rid)
    d = dict(r)
    for k in ("fields", "steps", "outputs"):
        d[k] = json.loads(d[k] or "null")
    urls = {}
    for k, aid in ((d["fields"] or {}).get("_scenes") or {}).items():
        if aid:
            try:
                urls[k] = assets.get(aid)["url"]
            except Exception:  # noqa: BLE001 - a deleted picture just shows as missing
                pass
    d["scene_urls"] = urls
    busy = (d["fields"] or {}).get("_busy") or {}
    for k, jid in list(busy.items()):   # a job lost to a restart would otherwise show "Making…" forever
        j = store.get_job(jid)
        if not j or j["status"] in ("failed", "cancelled"):
            busy.pop(k)
    takes = {}
    for k, t in ((d["fields"] or {}).get("_takes") or {}).items():
        lst = []
        for aid in t.get("assets") or []:
            try:
                lst.append({"asset": aid, "url": assets.get(aid)["url"], "picked": aid == t.get("picked"),
                            "review": review.get(aid)})
            except Exception:  # noqa: BLE001
                pass
        if lst:
            takes[k] = lst
    d["scene_takes"] = takes
    try:
        card = products.get((d["fields"] or {}).get("product_card"))
        d["card_photos"] = [{"part": p["part"], "url": assets.get(p["asset"])["url"]} for p in (card or {}).get("photos", [])]
    except Exception:  # noqa: BLE001
        d["card_photos"] = []
    d["scene_reviews"] = {k: review.get(a) for k, a in ((d["fields"] or {}).get("_scenes") or {}).items() if a and review.get(a)}
    d["review_available"] = review.available()
    d["checklist"] = review.checklist((d["fields"] or {}).get("product_card"),
                                      products.get((d["fields"] or {}).get("product_card"))) if d.get("recipe") == "amazon_listing" else []
    try:
        fl = d["fields"] or {}
        steps = recipes._lines(fl.get("steps")) or [sh["text"] for sh in fl.get("_shots") or []]
        d["card_gaps"] = products.gaps(products.get(fl.get("product_card")), steps)
    except Exception:  # noqa: BLE001
        d["card_gaps"] = []
    d["set_review"] = recipes._set_review_view(d["fields"] or {})
    if d.get("recipe") == "storyboard_film":
        recipes._refresh_videos(d)
        fj = store.get_job((d["fields"] or {}).get("_film")) if (d["fields"] or {}).get("_film") else None
        d["film"] = ({"status": fj["status"], "url": f"/files/outputs/{fj['output_path']}" if fj["status"] == "succeeded" else None}
                     if fj else None)
        fin = (d["fields"] or {}).get("_finish")
        if fin:
            d["finished"] = recipes.finished_view(fin)
        try:
            model = ACT["video_model"]() if "video_model" in ACT else ""
            table = motion_stats.stats()
            d["camera_advice"] = {c: a for c in recipes.CAMERA if (a := motion_stats.advice(model, c, table))}
        except Exception:  # noqa: BLE001
            d["camera_advice"] = {}
        for sh in (d["fields"] or {}).get("_shots") or []:
            sh["key_url"] = assets.get(sh["key"])["url"] if sh.get("key") else None
            sh["take_urls"] = [{"asset": a_, "url": assets.get(a_)["url"], "review": review.get(a_)} for a_ in sh.get("takes", [])]
            sh["box"] = review.marked_box(sh.get("key"))
            sh["box_by"] = review.box_source(sh.get("key"))
        shots_ = (d["fields"] or {}).get("_shots") or []
        d["direction"] = direction.check(shots_, [sh.get("box") for sh in shots_], (d["fields"] or {}).get("look") or "",
                                         [recipes._asset_path(sh.get("key")) for sh in shots_])
    if d.get("recipe") == "ad_batch":
        try:
            d["perf"] = recipes.perf_view(d)
        except Exception as e:  # noqa: BLE001
            d["perf"] = {"error": str(e)[:200]}
    ads = {}
    for x in (d["fields"] or {}).get("_ad_scenes") or []:
        try:
            ads.setdefault(x["from"], []).append({**x, "url": assets.get(x["asset"])["url"], "box": review.marked_box(x["asset"])})
        except Exception:  # noqa: BLE001
            pass
    d["ad_scenes"] = ads
    d["set_usd"] = review.USD_PER_SET
    d["scene_undo"] = {k: len(v) for k, v in ((d["fields"] or {}).get("_history") or {}).items() if v}
    if d.get("recipe") == "amazon_listing":
        try:
            d["product_url"] = assets.get(d["fields"]["product_photo"])["url"]
            imgs = {o["slot"]: assets.get(o["asset"])["path"] for o in d["outputs"] if o.get("slot") and o.get("asset")}
            d["set_checks"] = listing.set_checks(imgs) if imgs else []
            sr = d.get("set_review")
            if sr:
                for k, v in sr["by_key"].items():
                    if not v["same"] and k not in sr["changed"]:
                        d["set_checks"].insert(0, {"level": "warn", "text": f"{recipes._scene_label(k)} doesn't match the rest of the set: "
                                                   + "; ".join(v["differences"][:3])})
        except Exception:  # noqa: BLE001 - a missing file shouldn't hide the run
            d["set_checks"] = []
    return d
