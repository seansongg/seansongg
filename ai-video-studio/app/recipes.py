"""Templates: finished multi-step flows that run on their own.

Each template is data (title, what it makes, the fields to fill) plus a run() that chains the
studio's own actions: generate, edit, mix, deliver... Every step is an ordinary job, so all results
land in the library and can be reviewed or redone one by one. A run is stored with its step log.

The studio's actions are bound from main.py at start-up (bind()), so this module never imports
main and the API stays the single place where inputs are checked.
"""
import asyncio
import os
import re
import shutil
import subprocess
import json
import threading
import traceback
import uuid
from datetime import datetime, timezone

import tempfile
from pathlib import Path

from . import aplus, assets, beats, config, faces, youtube, depth, finishing, router, direction, sfx, locate, media, motion_stats, perf, reframe, voice, lessons, listing, products, regions, review, social, store, metrics, translate, mosaic
from .config import OUTPUTS
from .providers.audio import DUB_LANGS

ACT: dict = {}            # name -> async callable, filled by bind()
POLL = 3
_tasks: set = set()


def bind(actions: dict) -> None:
    ACT.update(actions)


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
            await asyncio.sleep(POLL)
            waited += POLL


# recipes that work this computer hard (YouTube edits: recognition, cutting, encoding) run one at a time; several
# videos dropped in together wait their turn instead of slowing each other down
_heavy: dict[int, asyncio.Semaphore] = {}       # one queue per event loop (tests run several)


async def _go(run: dict, recipe: dict) -> None:
    ctx = Ctx(run)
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
    recipe = RECIPES[recipe_id]
    run = {"id": "run_" + uuid.uuid4().hex[:10], "created_at": now(), "updated_at": now(), "recipe": recipe_id,
           "status": "running", "fields": fields, "steps": [], "outputs": [], "error": None,
           "project_code": fields.get("project_code") or None}
    _save(run)
    t = asyncio.create_task(_go(run, recipe))
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)
    return run


# ---------------------------------------------------------------- templates

CAMERA_SHOTS = [
    ("Hero push-in", "Slow cinematic push-in on {name}, premium studio light, shallow depth of field"),
    ("Orbit", "Smooth orbit around {name}, light gliding across the surfaces, elegant reflections"),
    ("Detail", "Macro detail of {name}, a soft light sweep reveals texture and finish, gentle camera drift"),
]
MOODS = {
    "Uplifting": "Uplifting modern pop instrumental, bright piano and plucked synths, light drums, optimistic, 110 BPM",
    "Luxury": "Slow elegant cinematic strings and soft piano, minimal, refined, 70 BPM, spacious reverb",
    "Tech": "Clean minimal electronic, pulsing synth bass, crisp percussion, futuristic, 120 BPM",
    "Lo-fi": "Warm lo-fi hip hop beat, vinyl crackle, mellow keys, relaxed, 85 BPM",
    "Epic": "Epic orchestral build, low brass, rising strings, big drums, ends on a powerful hit",
}


def _url(job: dict) -> str:
    ra = job["inputs"].get("result_asset")
    return ra["url"] if ra else f"/files/outputs/{job['output_path']}"


async def _deliver(ctx: Ctx, job: dict, formats: list[str], title: str) -> None:
    s = ctx.step(f"Deliver {title}: {', '.join(formats)}")
    r = await ctx.act["deliver"](job["id"], formats)
    for f in r["files"]:
        if f["format"] != "provenance":
            ctx.output(f"{title} {f['format']}", f["url"], job["id"])
    ctx.done(s, f"{len(r['files']) - 1} files")


async def run_product_launch(ctx: Ctx, f: dict) -> None:
    name, project, board = f["product_name"], f.get("project_code", ""), f.get("board") or None
    s = ctx.step("Three product shots from the photo")
    jobs = []
    for title, prompt in CAMERA_SHOTS:
        j = await ctx.act["generate"](prompt.format(name=name), image=f["product_photo"], duration=5, brand=True,
                                      ratio="720:1280", project_code=project, board=board)
        jobs.append(ctx.add_job(s, j))
    shots = await ctx.wait([j["id"] for j in jobs])
    notes = [f"Shot {i + 1}: " + "; ".join(c["text"] for c in (j["inputs"].get("vcheck") or {}).get("checks", []) if c["level"] == "warn")
             for i, j in enumerate(shots) if (j["inputs"].get("vcheck") or {}).get("verdict") == "warn"]
    ctx.done(s, "3 × 5 s" + (". Motion check: " + " | ".join(notes) + " Look before sending." if notes else ""))

    s = ctx.step("Voiceover and music")
    vo = ctx.add_job(s, await ctx.act["audio"]("tts", text=f["tagline"], voice=f.get("voice") or "Serene", project_code=project))
    mu = ctx.add_job(s, await ctx.act["audio"]("music", prompt=MOODS.get(f.get("mood"), MOODS["Luxury"]), duration=15, project_code=project))
    vo, mu = await ctx.wait([vo["id"], mu["id"]])
    ctx.done(s)

    s = ctx.step("Edit the three shots together")
    seq = ctx.add_job(s, await ctx.act["sequence"]([j["id"] for j in shots], "9:16", 0.5, project))
    ctx.done(s, f"{seq.get('est_seconds')} s")

    s = ctx.step("Mix voice and music (music dips under the voice)")
    vlen = (vo["inputs"]["result_asset"].get("seconds") or 3)
    start = max(0.5, (seq.get("est_seconds") or 14) - vlen - 1.2)   # line lands near the end
    mix = ctx.add_job(s, await ctx.act["mix"](seq["id"], [
        {"asset": vo["inputs"]["result_asset"]["id"], "kind": "voice", "volume": 1.1, "start": round(start, 2)},
        {"asset": mu["inputs"]["result_asset"]["id"], "kind": "music", "volume": 0.55, "start": 0}]))
    ctx.done(s)
    ctx.output("Master (9:16, with sound)", _url(mix), mix["id"])
    await _deliver(ctx, mix, ["9:16", "1:1", "16:9"], "Launch film")

    for lang, text in (f.get("languages") or {}).items():
        if not text.strip():
            continue
        s = ctx.step(f"{DUB_LANGS.get(lang, lang)} version")
        loc = ctx.add_job(s, await ctx.act["localise"](mix["id"], lang, text))
        await ctx.wait([loc["id"]])
        # the worker rebuilds the mix right after the voice lands; give it a moment
        remix = None
        for _ in range(40):
            remix = next((x for x in store.list_jobs(200) if x["task_type"] == "mix" and x["status"] == "succeeded"
                          and x["parent_id"] == mix["params"]["base"] and x["params"].get("lang") == lang), None)
            if remix:
                break
            await asyncio.sleep(1)
        if remix:
            ctx.output(f"{DUB_LANGS.get(lang, lang)} version (9:16)", _url(remix), remix["id"])
        ctx.done(s)


def _srt_file(script: str, seconds: float, lang: str | None, name: str) -> dict:
    """Captions spread over the clip by how long each line takes to say; written as an SRT asset."""
    cs = voice.cues(script, 0.2, max(0.5, seconds - 0.4), lang=lang)
    fd, tmp = tempfile.mkstemp(suffix=".srt")
    os.close(fd)
    Path(tmp).write_text(voice.srt(cs), encoding="utf-8")
    return assets.register(Path(tmp), origin=name)


from .providers.avatar import PRESET_VOICES as _AVATAR_VOICES  # noqa: E402


async def run_presenter(ctx: Ctx, f: dict) -> None:
    """A person in a photo says the script, with optional music, captions, three shapes and language versions."""
    project, who = f.get("project_code", ""), (f.get("avatar_voice") or "victoria").lower()
    s = ctx.step("The person says the script")
    j = ctx.add_job(s, ctx.act["talking"](f["person_photo"], f["script"].strip(), who, project))
    (j,) = await ctx.wait([j["id"]])
    secs = (media.probe(OUTPUTS / j["output_path"]).get("seconds") or j.get("est_seconds") or 5)
    ctx.done(s, f"{secs:.1f} s")
    master = j
    if f.get("mood") in MOODS:
        s = ctx.step("Music under the voice")
        mu = ctx.add_job(s, await ctx.act["audio"]("music", prompt=MOODS[f["mood"]], duration=max(5, round(secs) + 2),
                                                   instrumental=True, project_code=project))
        (mu,) = await ctx.wait([mu["id"]])
        master = ctx.add_job(s, await ctx.act["mix"](j["id"], [{"asset": mu["inputs"]["result_asset"]["id"], "kind": "music",
                                                                  "volume": 0.3, "start": 0}], 1.0))
        ctx.done(s)
    ctx.output("Master (with sound)", _url(master), master["id"])
    if f.get("captions", True) is not False:
        s = ctx.step("Captions (SRT)")
        a = _srt_file(f["script"], secs, voice.lang_of(f["script"]), f"run:{ctx.run['id']}")
        ctx.output("Captions (SRT)", a["url"])
        ctx.done(s)
    await _deliver(ctx, master, ["9:16", "1:1", "16:9"], "Presenter video")
    for lang, text in (f.get("languages") or {}).items():
        if not (text or "").strip():
            continue
        s = ctx.step(f"{DUB_LANGS.get(lang, lang)} version")
        lj = ctx.add_job(s, ctx.act["talking"](f["person_photo"], text.strip(), who, project))
        (lj,) = await ctx.wait([lj["id"]])
        ctx.output(f"{DUB_LANGS.get(lang, lang)} version", _url(lj), lj["id"])
        if f.get("captions", True) is not False:
            ls = media.probe(OUTPUTS / lj["output_path"]).get("seconds") or lj.get("est_seconds") or 5
            ctx.output(f"{DUB_LANGS.get(lang, lang)} captions (SRT)", _srt_file(text, ls, lang, f"run:{ctx.run['id']}")["url"])
        ctx.done(s)


async def run_social_3cut(ctx: Ctx, f: dict) -> None:
    project, board = f.get("project_code", ""), f.get("board") or None
    prompts = [p for p in (f.get("shot1"), f.get("shot2"), f.get("shot3")) if p and p.strip()]
    s = ctx.step(f"{len(prompts)} shots from the prompts")
    jobs = [ctx.add_job(s, await ctx.act["generate"](p, duration=4, ratio="720:1280", project_code=project, board=board, brand=True))
            for p in prompts]
    shots = await ctx.wait([j["id"] for j in jobs])
    ctx.done(s)
    s = ctx.step("Music")
    mu = ctx.add_job(s, await ctx.act["audio"]("music", prompt=MOODS.get(f.get("mood"), MOODS["Uplifting"]),
                                               duration=4 * len(prompts) + 2, project_code=project))
    (mu,) = await ctx.wait([mu["id"]])
    ctx.done(s)
    s = ctx.step("Cut and mix")
    seq = ctx.add_job(s, await ctx.act["sequence"]([j["id"] for j in shots], "9:16", 0.3, project))
    mix = ctx.add_job(s, await ctx.act["mix"](seq["id"], [{"asset": mu["inputs"]["result_asset"]["id"], "kind": "music", "volume": 0.8, "start": 0}]))
    ctx.done(s)
    ctx.output("Social cut (9:16)", _url(mix), mix["id"])
    await _deliver(ctx, mix, ["9:16", "4:5"], "Social cut")


async def run_dance(ctx: Ctx, f: dict) -> None:
    ref = assets.get(f["dance_video"])
    start, end = float(f.get("start") or 0), float(f.get("end") or min(ref.get("seconds") or 10, 15))
    crop = ref.get("crop") or {"x": 0, "y": 0, "w": 1, "h": 1}
    s = ctx.step("3-second test (checks the vendor accepts this dance clip)")
    t = ctx.add_job(s, await ctx.act["dance"](f["person_photo"], f["dance_video"], start, end, crop, 3, f.get("project_code", "")))
    await ctx.wait([t["id"]])
    ctx.done(s, "accepted")
    s = ctx.step("Full dance with the song")
    full = ctx.add_job(s, await ctx.act["dance"](f["person_photo"], f["dance_video"], start, end, crop, None, f.get("project_code", "")))
    (full,) = await ctx.wait([full["id"]], timeout=3600)
    ctx.done(s)
    ctx.output("Dance video (with the song)", _url(full), full["id"])
    if full["inputs"].get("compare"):
        ctx.output("Side-by-side with the reference", f"/files/outputs/{full['inputs']['compare']}", full["id"])
    await _deliver(ctx, full, ["9:16"], "Dance")


SOCIAL_MUSIC = ("Short upbeat-but-refined instrumental for a premium product ad: clean pulse, warm synth, light "
                "percussion, 100 BPM, no vocals")


def _social_prompt(f: dict, brand: dict) -> str:
    name = direction.bare(f["product_name"])         # "It shows the a teal mug" (2026-12-09)
    people = listing.people_prompt(brand) if not f.get("people") else f["people"].strip().rstrip(".") + "."
    brief = (f.get("scene_brief") or "where it would really be used at home").strip().rstrip(".")
    card = products.get(f.get("product_card"))
    text = (f"Vertical photograph for a social media ad: {name}, {brief}. The product is seen whole and sharp, "
            "centred, entirely within the upper 45% of the frame and about a third of the frame wide; the lower half "
            "is calm, uncluttered surface or background (it will carry text). "
            f"{(f.get('look') or brand.get('scene_look') or LISTING_LOOK).strip().rstrip('.')}. {people} "
            "The product exactly as in the reference image: same shape, colour, materials and hardware. "
            "No text, no logos, no watermarks.")
    guards = lessons.guards(f.get("product_card"), text=_about(f))
    if guards:
        text += " " + guards
    if card:
        text += " " + products.prompt(card, products.refs(card))
    return text


def _guide_in(texts: list[str], info: dict) -> dict:
    """What an ad's guide checks need, kept with it so a changed guide re-checks it without remaking it."""
    return {"texts": [t for t in texts if t], "parts": info.get("parts") or {}, "size": info.get("size")}


def refresh_guide(run: dict) -> dict:
    """The run with every ad's brand-guide checks made against the guide as it is now. Setting a do-not-use word
    left ads made before it saying "All checks passed" (2026-12-10). Not saved: read each time it is shown."""
    outs = [o for o in run.get("outputs") or [] if o.get("guide_in")]
    held = [x for x in (run.get("fields") or {}).get("_held") or [] if x.get("guide_in")]
    if not outs and not held:
        return run
    try:
        brand, logo = ACT["brand"]((run.get("fields") or {}).get("brand_kit"))
    except Exception:  # noqa: BLE001 - a removed kit: leave the checks as they were made
        return run
    st, g = _style(brand, logo), social.guide(brand)
    tag = "Brand guide:"
    for o in outs:
        gi = o["guide_in"]
        o["checks"] = [c for c in o.get("checks") or [] if not c.get("text", "").startswith(tag)] + \
            social.guide_checks(g, gi["texts"], st, {"parts": gi["parts"], "size": gi["size"]})
    for x in held:
        gi = x["guide_in"]
        x["reasons"] = [r for r in x.get("reasons") or [] if not r.startswith(tag)] + \
            [c["text"] for c in social.guide_checks(g, gi["texts"], st, {"parts": gi["parts"], "size": gi["size"]})]
    return run


def _store_social(run: dict, slot: str, label: str, img, checks: list[dict], extra: dict | None = None) -> dict:
    fd, tmp = tempfile.mkstemp(suffix=".jpg")
    os.close(fd)
    img.save(tmp, quality=93, subsampling=0)
    a = assets.register(Path(tmp), origin=f"run:{run['id']}")
    entry = {"label": label, "url": a["url"], "job": None, "slot": slot, "asset": a["id"], "checks": checks, **(extra or {})}
    run["outputs"] = [o for o in run["outputs"] if o.get("slot") != slot] + [entry]
    _save(run)
    return entry


async def run_social_ads(ctx: Ctx, f: dict) -> None:
    brand, logo = ctx.act["brand"](f.get("brand_kit"))
    st = _style(brand, logo)
    pid = f.get("product_card")
    texts = [f.get("ad_headline", ""), f.get("ad_sub", ""), f.get("ad_offer", "")]
    s = ctx.step("Check the wording")
    words = _checks(texts, f)
    if len((f.get("ad_headline") or "").split()) > 9:
        words.append({"level": "warn", "text": "The headline is long for an ad; 3 to 7 words read at a glance."})
    ctx.done(s, _report(words) if words else "No risky claims found.")

    product = Path(assets.get(f["product_photo"])["path"])
    scene = Path(assets.get(f["scene_photo"])["path"]) if f.get("scene_photo") else None
    if not scene and f.get("generate_scene"):
        s = ctx.step("Scene with the product as reference")
        j = ctx.add_job(s, await ctx.act["images"](_social_prompt(f, brand), refs=_scene_refs(f), aspect="9:16",
                                                    project_code=f.get("project_code", ""), board=f.get("board") or None))
        (j,) = await ctx.wait([j["id"]])
        aid = j["inputs"]["result_asset"]["id"]
        if brand.get("auto_review") and review.available():
            try:
                r = await asyncio.to_thread(review.review, aid, f["product_photo"], products.get(pid), pid,
                                            f"a social ad scene: {f.get('scene_brief') or 'the product in use'}")
            except RuntimeError as e:
                r = {"verdict": None, "summary": str(e)}
            if r.get("verdict") == "fail":
                ctx.output("Generated scene (failed its check, not used)", _url(j), j["id"])
                ctx.done(s, f"Failed check: {r.get('summary', '')}")
                raise ValueError("The generated scene failed its check, so no ads were made from it. "
                                 "Run again, or add your own scene photo.")
        scene = Path(assets.get(aid)["path"])
        f["_scene"] = aid
        ctx.done(s)

    f["_scene"] = f.get("_scene") or f.get("scene_photo") or None
    f["_box"] = review.marked_box(f["_scene"]) if scene is not None else None
    if scene is not None and not f["_box"] and review.available():
        s = ctx.step("Find the product in the scene (Claude, about $0.02)")
        f["_box"] = await asyncio.to_thread(review.locate, scene, product, f["product_name"].strip())
        ctx.done(s, "Found it: the photo can fill the frame." if f["_box"] else "Not found: the whole photo is shown, never cropped into.")
    ctx.save()
    s = ctx.step("Feed 1:1, feed 4:5 and story 9:16")
    await asyncio.to_thread(build_social_set, ctx.run, "a")
    ctx.done(s, " | ".join(f"{o['label']}: " + (", ".join(c["text"][:40] for c in o["checks"] if c["level"] == "warn") or "OK")
                          for o in ctx.run["outputs"] if o.get("slot")))
    if f.get("make_reel"):
        s = ctx.step("9:16 reel")
        music = None
        if f.get("reel_music"):
            mj = ctx.add_job(s, await ctx.act["audio"]("music", prompt=SOCIAL_MUSIC, duration=12, instrumental=True,
                                                       project_code=f.get("project_code", "")))
            try:
                (mj,) = await ctx.wait([mj["id"]])
                f["_reel_music"] = mj["inputs"]["result_asset"]["id"]
                music = Path(assets.get(f["_reel_music"])["path"])
            except Exception:  # noqa: BLE001 - a silent reel is still useful
                music = None
        secs = await asyncio.to_thread(build_social_reel, ctx.run)
        ctx.done(s, f"{secs:.1f} s" + ("" if music or not f.get("reel_music") else " (music didn't come through; silent)"))


AD_FIELDS = ("ad_headline", "ad_sub", "ad_cta", "ad_offer")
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


def _ad_words(f: dict, variant: str) -> dict:
    """The words of one version. A language version (en, ja, ...) is all its own: a line it leaves out stays out
    rather than showing the original language beside the new one."""
    v = (f.get("_variants") or {}).get(variant) or {}
    if variant in translate.LANGS:
        w = {k: (v.get(k) or "") for k in AD_FIELDS}
        w["ad_cta"] = w["ad_cta"] or translate.DEFAULT_CTA[variant]
        return w
    w = {k: (v.get(k) if v.get(k) is not None else f.get(k)) or "" for k in AD_FIELDS}
    if not w["ad_cta"]:                      # a Korean ad got an English "Shop now" button
        w["ad_cta"] = translate.DEFAULT_CTA.get(voice.lang_of(w["ad_headline"] + w["ad_sub"]), "Shop now")
    return w


def _version_label(variant: str) -> str:
    if variant == "a":
        return ""
    if variant in translate.LANGS:
        return f" · {translate.LANGS[variant]}"
    return f" · version {variant.upper()}"


def _hand_layout(f: dict, variant: str) -> dict:
    """A version's hand layout; a language version without its own follows the original's."""
    lay = f.get("_layout") or {}
    return lay.get(variant) or (lay.get("a") if variant in translate.LANGS else None) or {}


def _ad_guide_checks(brand: dict, st, words: dict, info: dict) -> list[dict]:
    return social.guide_checks(social.guide(brand), [words["ad_headline"], words["ad_sub"], words["ad_cta"], words["ad_offer"]],
                               st, info)


def build_social_set(run: dict, variant: str = "a") -> None:
    """(Re)build the three ad images of one version from the run's stored words, scene and product box. Local."""
    f = run["fields"]
    brand, logo = ACT["brand"](f.get("brand_kit"))
    st = _style(brand, logo)
    product = Path(assets.get(f["product_photo"])["path"])
    sid = f["_scene"] if "_scene" in f else f.get("scene_photo")
    scene = Path(assets.get(sid)["path"]) if sid else None
    words = _ad_words(f, variant)
    if not words["ad_headline"].strip():
        raise ValueError("Write a headline first.")
    wchecks = _checks([words["ad_headline"], words["ad_sub"], words["ad_offer"]], f)
    if len(words["ad_headline"].split()) > 9:
        wchecks.append({"level": "warn", "text": "The headline is long for an ad; 3 to 7 words read at a glance."})
    if variant in translate.LANGS and variant != "en":
        wchecks.append({"level": "info", "text": "The claim check reads English: have someone who reads "
                                                 f"{translate.LANGS[variant]} check this version before it runs."})
    box = tuple(f["_box"]) if f.get("_box") else None
    hand = _hand_layout(f, variant)
    for fmt, spec in social.FORMATS.items():
        info = {}
        img, checks = social.compose(fmt, scene, product, st, words["ad_headline"].strip(), words["ad_sub"].strip(),
                                     words["ad_cta"], words["ad_offer"].strip(), box, adj=hand.get(fmt), info=info)
        slot = fmt if variant == "a" else f"{fmt}_{variant}"
        label = spec["label"] + _version_label(variant)
        _store_social(run, slot, label, img, checks + _ad_guide_checks(brand, st, words, info)
                      + [c for c in wchecks if c.get("level") != "ok"],
                      {"guide_in": _guide_in([words["ad_headline"], words["ad_sub"], words["ad_cta"], words["ad_offer"]], info)})
    order = ["a", "b"] + list(translate.LANGS)
    rank = {(x if v == "a" else f"{x}_{v}"): i * 10 + j for i, v in enumerate(order) for j, x in enumerate(social.FORMATS)}
    run["outputs"] = sorted(run["outputs"], key=lambda o: rank.get(o.get("slot"), 50 if o.get("reel") else 99))
    _save(run)


def social_reel(rid: str) -> dict:
    with _run_lock(rid):
        build_social_reel(get_run(rid))
    return get_run(rid)


def build_social_reel(run: dict) -> float:
    """The version-A story ad as a short vertical video ending on the logo. Local; reuses music if the run has it."""
    f = run["fields"]
    brand, logo = ACT["brand"](f.get("brand_kit"))
    st = _style(brand, logo)
    story = next((o for o in run["outputs"] if o.get("slot") == "story_9x16"), None)
    if not story:
        raise ValueError("Make the story ad first.")
    sid = f["_scene"] if "_scene" in f else f.get("scene_photo")
    scene = Path(assets.get(sid)["path"]) if sid else None
    music = Path(assets.get(f["_reel_music"])["path"]) if f.get("_reel_music") else None
    words = _ad_words(f, "a")
    fd, tmp = tempfile.mkstemp(suffix=".mp4")
    os.close(fd)
    work = Path(tempfile.mkdtemp())
    secs = listing.slideshow([Path(assets.get(story["asset"])["path"])], st, "9:16", Path(tmp), music, work, [3.4], 0.6,
                             words["ad_cta"] or "", scene, (words["ad_headline"].strip(), words["ad_sub"].strip()))
    shutil.rmtree(work, ignore_errors=True)
    a = assets.register(Path(tmp), origin=f"run:{run['id']}")
    run["outputs"] = [o for o in run["outputs"] if not o.get("reel") and not o["url"].endswith(".mp4")] + [
        {"label": f"Reel 9:16 · {secs:.1f} s", "url": a["url"], "job": None, "reel": True, "asset": a["id"]}]
    _save(run)
    return secs


def social_update(rid: str, changes: dict, variant: str = "a", scene: str | None = None) -> dict:
    """Change the words (of version A or B) and/or the background, then rebuild that version. Free."""
    with _run_lock(rid):
        return _social_update(rid, changes, variant, scene)


def _social_update(rid: str, changes: dict, variant: str, scene: str | None) -> dict:
    run = get_run(rid)
    if run["recipe"] != "social_ads":
        raise ValueError("This run is not a social ad set.")
    f = run["fields"]
    if variant not in ("a", "b"):
        raise ValueError("Unknown version.")
    clean = {k: str(v)[:200] for k, v in (changes or {}).items() if k in AD_FIELDS}
    if variant == "a":
        f.update(clean)
    else:
        f.setdefault("_variants", {}).setdefault("b", {}).update(clean)
    rebuild_b = bool((f.get("_variants") or {}).get("b"))
    if scene is not None:                       # "" = product on the brand colour; an asset id = that photo
        if scene:
            a = assets.get(scene)
            if a["kind"] != "image":
                raise ValueError("The background must be a photo.")
        f["_scene"] = scene or None
        f["_box"] = None
        if scene and review.available():
            f["_box"] = review.locate(Path(assets.get(scene)["path"]), Path(assets.get(f["product_photo"])["path"]),
                                      f["product_name"].strip())
    build_social_set(run, variant)
    if scene is not None and variant == "a" and rebuild_b:
        build_social_set(run, "b")
    return get_run(rid)


def _social_inputs(run: dict, variant: str):
    f = run["fields"]
    if run["recipe"] != "social_ads":
        raise ValueError("This run is not a social ad set.")
    if variant not in ("a", "b") and variant not in translate.LANGS:
        raise ValueError("Unknown version.")
    if variant in translate.LANGS and variant not in (f.get("_variants") or {}):
        raise ValueError("Save this language's words first.")
    brand, logo = ACT["brand"](f.get("brand_kit"))
    sid = f["_scene"] if "_scene" in f else f.get("scene_photo")
    w = _ad_words(f, variant)
    return dict(scene=Path(assets.get(sid)["path"]) if sid else None, product=Path(assets.get(f["product_photo"])["path"]),
                st=_style(brand, logo), headline=w["ad_headline"].strip() or " ", sub=w["ad_sub"].strip(),
                cta=w["ad_cta"], offer=w["ad_offer"].strip(), box=tuple(f["_box"]) if f.get("_box") else None,
                brand=brand, words=w)


def social_preview(rid: str, variant: str, fmt: str, adj: dict | None) -> dict:
    """One ad laid out with these hand changes, not saved: the picture, where the words are and the checks. Local, free."""
    import base64, io
    if fmt not in social.FORMATS:
        raise ValueError("Unknown size.")
    a = _social_inputs(get_run(rid), variant)
    info = {}
    img, checks = social.compose(fmt, a["scene"], a["product"], a["st"], a["headline"], a["sub"], a["cta"], a["offer"],
                                 a["box"], adj=adj, info=info)
    checks = checks + _ad_guide_checks(a["brand"], a["st"], a["words"], info)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return {"image": "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode(), "info": info,
            "checks": checks, "adj": social.clean_adj(adj)}


def social_layout(rid: str, variant: str, fmt: str, adj: dict | None, all_sizes: bool = False) -> dict:
    """Keep a hand layout for one size (or the same layout on every size), then remake that version. None goes back
    to the automatic layout. Free."""
    with _run_lock(rid):
        run = get_run(rid)
        _social_inputs(run, variant)
        if fmt not in social.FORMATS:
            raise ValueError("Unknown size.")
        hand = run["fields"].setdefault("_layout", {}).setdefault(variant, {})
        adj = social.clean_adj(adj) if adj else {}
        for k in (social.FORMATS if all_sizes else [fmt]):
            if adj:
                hand[k] = social.map_adj(adj, fmt, k)
            else:
                hand.pop(k, None)
        build_social_set(run, variant)
        return get_run(rid)


def social_lang_save(rid: str, lang: str, words: dict) -> dict:
    """Keep a language version's words (typed, or a translation a person has read) and lay out its three ads. Free."""
    if lang not in translate.LANGS:
        raise ValueError("Unknown language.")
    w = {k: str(words.get(k) or "").strip()[:200] for k in AD_FIELDS}
    if not w["ad_headline"]:
        raise ValueError("Write the headline in this language first.")
    with _run_lock(rid):
        run = get_run(rid)
        if run["recipe"] != "social_ads":
            raise ValueError("Languages are for social ad sets.")
        run["fields"].setdefault("_variants", {})[lang] = w
        build_social_set(run, lang)
        return get_run(rid)


def social_lang_drop(rid: str, lang: str) -> dict:
    with _run_lock(rid):
        run = get_run(rid)
        (run["fields"].get("_variants") or {}).pop(lang, None)
        (run["fields"].get("_layout") or {}).pop(lang, None)
        run["outputs"] = [o for o in run["outputs"] if not (o.get("slot") or "").endswith("_" + lang)]
        _save(run)
        return run


def social_translate(rid: str, langs: list[str]) -> dict:
    """Suggested words for each language, from Claude (costs a few cents; the page asks first). Nothing is saved:
    a person reads them, changes what they like, then saves each language."""
    run = get_run(rid)
    f = run["fields"]
    brand, _ = ACT["brand"](f.get("brand_kit"))
    return translate.translate(_ad_words(f, "a"), langs, brand.get("name") or "", f.get("product_name") or "",
                               social.guide(brand)["banned"])


def social_drop_variant(rid: str) -> dict:
    with _run_lock(rid):
        run = get_run(rid)
        run["fields"].pop("_variants", None)
        (run["fields"].get("_layout") or {}).pop("b", None)
        run["outputs"] = [o for o in run["outputs"] if not (o.get("slot") or "").endswith("_b")]
        _save(run)
        return run


def recent_scenes(limit: int = 24) -> list[dict]:
    """Scene pictures from listing and social runs, newest first, to reuse as an ad background."""
    out, seen = [], set()
    with store.conn() as c:
        rows = c.execute("select id, recipe, fields from runs order by created_at desc limit 40").fetchall()
    for r in rows:
        f = json.loads(r["fields"] or "{}")
        ids = [x["asset"] for x in reversed(f.get("_ad_scenes") or []) if not x.get("copy") and x.get("verdict") != "fail"] + \
            list((f.get("_scenes") or {}).values()) + [f.get("_scene"), f.get("scene_photo"), f.get("lifestyle_photo")]
        for aid in ids:
            if aid and aid not in seen and (review.get(aid) or {}).get("verdict") != "fail":   # never offer a failed picture
                try:
                    a = assets.get(aid)
                except Exception:  # noqa: BLE001
                    continue
                seen.add(aid)
                out.append({"asset": aid, "url": a["url"], "run": r["id"], "box": review.marked_box(aid)})
    return out[:limit]


# ---------------------------------------------------------------- storyboard film (keyframes first)

CAMERA = {
    "Static": "The camera stays still on a tripod; only small natural movement in the scene.",
    "Push in": "The camera pushes in slowly and smoothly toward the product, one continuous move, no cuts.",
    "Pull back": "The camera pulls back slowly and smoothly to reveal more of the scene, one continuous move, no cuts.",
    "Orbit left": "The camera arcs slowly to the left around the product, keeping it centred, one continuous move.",
    "Orbit right": "The camera arcs slowly to the right around the product, keeping it centred, one continuous move.",
    "Tilt up": "The camera tilts up slowly and smoothly, one continuous move.",
    "Slide sideways": "The camera slides sideways slowly on a dolly, parallel to the product, one continuous move.",
    "Handheld": "Gentle handheld camera, slight natural sway, following the action, no cuts.",
}
SHOT_RATIOS = {"Vertical 9:16": ("720:1280", "9:16"), "Square 1:1": ("960:960", "1:1"), "Wide 16:9": ("1280:720", "16:9")}
HOLD_STILL = ("The product keeps exactly its shape, parts, colours and proportions in every frame: nothing bends, melts, "
              "stretches, merges, appears or disappears. Hands keep five fingers.")


SHOT_RULES = [
    (r"\b(hang\w*|dangl\w*|undone|unfastened|loose)\b",
     "Describing loose or hanging hardware makes the model invent it (a hanging U-shaped loop, 2026-12-08). Say what "
     "happens and let the open-product photo show the hardware."),
    # the verb only: "close-up of the latch" and "closed, latch fastened" describe one moment (2026-12-08)
    (r"\b(closes|closing|close (the|its|it))\b.{0,40}\b(fasten\w*|lock\w*|latch\w*|clasp\w*)\b",
     "One still can't both close and fasten: it shows a half-closed lid with the latch done up. Make the still the "
     "closed lid, the latch already fastened, the hand resting on it (a clip can't animate the press either)."),
    # camera angle words only: "lit from the side" is light, not where the camera stands. Any shot size: a medium
    # "side view" showed the latch at an angle and it grew a hinge column too (2026-12-09)
    (r"\b(three-quarter|3/4|at an angle|angled|side view|in profile|oblique)\b",
     "Seen from an angle, hardware known only from straight-on photos gets invented sides: a latch seen at an angle "
     "grew a hinge column, twice (2026-12-09). Show the hardware straight on, or turn it out of view (the plain side "
     "of the product)."),
    (r"\b(then|after that|and then|before)\b",
     "A still shows one moment. Split a sequence of actions into separate shots."),
    (r"\b(press\w*|push\w*|snap\w*|click\w*|turn\w*|twist\w*|clip\w*|unclip\w*|fasten\w*|unfasten\w*|flip\w*)\b.{0,40}"
     r"\b(latch\w*|clasp\w*|buckle\w*|zip\w*|button\w*|lock|hinge\w*|switch\w*)\b",
     "AI video can't work small mechanisms: a hand 'pressing the latch' slid the whole latch as one block "
     "(2026-12-08). Let the hand rest still on the fastened latch, or cut from open to closed; don't ask the clip "
     "to move the hardware."),
    (r"\b(drop\w*|toss\w*|throw\w*|lets? go|falls?|tips?)\b",
     "Dropped or tossed small objects stick to the fingers or float in AI video: a car key hung under the fingers "
     "(2026-12-08). Start with the object already in place, or have the hand lower it all the way down and set it "
     "down before letting go."),
]
# shot words that put a hand at work in the clip: the motion check can't judge physics, so a person must watch it
HAND_ACTION = re.compile(r"\b(hands?|fingers?|arms?|man|woman|person|someone)\b", re.I)
VIDEO_PHYSICS = ("Real-world physics: anything held stays in the fingers until it is set down on a surface; nothing "
                 "floats, hovers or sticks to a hand. Hands and arms enter and leave from the edge of the frame and "
                 "never appear, vanish or multiply. The product's hardware stays exactly as in the first frame unless "
                 "the shot says it moves.")
CARD_PARTS = ("latch", "clasp", "lid", "lining", "hinge", "zip", "strap", "handle", "button", "buckle", "cap", "drawer")


def _video_prompt(sh: dict, f: dict) -> str:
    """What the video model gets for one shot: the action, the camera, shape and physics rules, and the card's facts
    about the parts the shot names (the latch's two halves were never sent to the video model, 2026-12-08)."""
    name = direction.bare(f["product_name"])
    card = products.get(f.get("product_card"))
    said = sh["text"].lower()
    facts = [x.rstrip(".") for x in (card or {}).get("facts") or [] if any(p in said and p in x.lower() for p in CARD_PARTS)]
    bits = [f"{sh['text']} The {name}.", CAMERA[sh["camera"]], HOLD_STILL]
    if HAND_ACTION.search(sh["text"]):
        bits.append(VIDEO_PHYSICS)
    # within the video model's limit: longer card facts made the prompt 1000+ characters and every clip of a
    # storyboard was refused (2026-12-09). The facts go last first, the action, camera and shape rules never
    while facts and len(" ".join(bits + ["The real product: " + "; ".join(facts) + "."])) > VIDEO_PROMPT_MAX:
        facts.pop()
    if facts:
        bits.append("The real product: " + "; ".join(facts) + ".")
    return " ".join(bits)[:VIDEO_PROMPT_MAX]


VIDEO_PROMPT_MAX = 980     # the video models take 1000 characters; keep a margin


OPEN_RX = re.compile(r"\b(open\w*|inside|into the|drops?|puts?|places?|takes? out|lid (stands|is) up)\b", re.I)
CLOSED_RX = re.compile(r"\b(closed|shut|fasten\w*|latch\w*|locks?|locked|clasp\w*)\b", re.I)


def shot_state(text: str) -> str | None:
    """'open', 'closed' or None, from what the shot says happens."""
    o, c = bool(OPEN_RX.search(text)), bool(CLOSED_RX.search(text))
    if o and not re.search(r"\b(closed|shut)\b", text, re.I):
        return "open"
    if c:
        return "closed"
    return None


def _state_photos(card: dict | None, state: str) -> list[dict]:
    """The card's close-ups of the product in this state ('box closed', 'latch, closed'...)."""
    return [p for p in (card or {}).get("photos", []) if re.search(rf"\b{state}\b", p["part"], re.I)]


def _shot_state(text: str, card: dict | None) -> str | None:
    """A shot that doesn't say the product is open shows it closed, when the card has closed photos. A lid macro that
    said neither was sent the open-box photo, whose lid clasp faces up, and came back with a second latch on the lid
    (2026-12-09)."""
    return shot_state(text) or ("closed" if _state_photos(card, "closed") else None)


PLACE_LIT = 0.25       # share of a still's pixels brighter than black: below it there is no room to copy


def _place(i: int, f: dict) -> str | None:
    """The first still as the place reference (room, table, light) for shot i, if it shows a place. A near-black
    first still (light catching only the lid's edge) was sent as the place, and the model invented a wooden table and
    a grey wall for two of the black-studio shots (2026-12-09)."""
    if i <= 0:
        return None
    key = (f["_shots"][0] or {}).get("key")
    path = _asset_path(key)
    if not path:
        return key
    try:
        import numpy as np
        from PIL import Image
        g = np.asarray(Image.open(path).convert("L").resize((96, 96)))
        return key if float((g > 40).mean()) >= PLACE_LIT else None
    except Exception:  # noqa: BLE001 - an unreadable still is still a reference
        return key


def shot_warnings(text: str) -> list[str]:
    """Wording that makes still pictures go wrong, learnt from real failures."""
    return [why for rx, why in SHOT_RULES if re.search(rx, text, re.I)]


def parse_shots(text: str) -> list[dict]:
    """One shot per line: 'what happens // camera move'. The camera move is optional (default Push in)."""
    out = []
    for line in _lines(text)[:8]:
        what, _, cam = line.partition("//")
        cam = next((k for k in CAMERA if k.lower() == cam.strip().lower()), "Push in" if not cam.strip() else None)
        if cam is None:
            raise ValueError(f"Unknown camera move in \"{line.strip()[:60]}\". Use one of: {', '.join(CAMERA)}.")
        if what.strip():
            out.append({"text": what.strip(), "camera": cam, "warnings": shot_warnings(what)})
    return out


# how a film is cut means nothing to a still picture; an ad's copied structure put it in the look (2026-12-09)
PACE = re.compile(r"[;,]?\s*\b(fast|steady|slow)\b[^;]*?\b(cutting|shots)\b[^;]*", re.I)


def _about(f: dict) -> str:
    """What the run's product is, for choosing the lessons that can apply to it (no latch lessons for a mug). The
    shots count too: a close-up of "the brass buckle" says the bag has polished metal even with no card."""
    shots = " ".join(sh.get("text") or "" for sh in f.get("_shots") or [])
    return lessons.about(f.get("product_name"), products.get(f.get("product_card"))) + " " + shots.lower()


def _keyframe_prompt(i: int, f: dict, brand: dict) -> str:
    sh = f["_shots"][i]
    name = direction.bare(f["product_name"])         # "It shows the a teal mug" (2026-12-09)
    people = listing.people_prompt(brand) if not f.get("people") else f["people"].strip().rstrip(".") + "."
    look = (f.get("look") or brand.get("scene_look") or LISTING_LOOK).strip().rstrip(".") + "."
    card = products.get(f.get("product_card"))
    head = (f"The opening frame of a film shot, one single photograph, no text: {sh['text']} It shows the {name}, "
            f"exactly the product in the reference, composed so the camera can move ({sh['camera'].lower()}).")
    if fr := direction.framing(sh["text"]):      # without a size every still came out the same mid-shot (2026-12-08)
        head += " " + fr
    if card and card.get("photos") and direction.shot_size(sh["text"]) in ("close", "detail"):
        # the model only knows a part from its close-up: seen from another angle it invented a hinge column and a
        # block-thick latch (2026-12-09)
        head += (" Show any part that has a close-up reference photo from that photo's straight-on angle, so its shape "
                 "is copied, not imagined.")
    state = _shot_state(sh["text"], card)
    main_open = f.get("product_photo") in {p["asset"] for p in _state_photos(card, "open")}
    if state == "closed":
        # in general words: "the latch is fastened" asked a jar or a zipped bag for a latch it doesn't have
        head += (" In this shot the product is fully closed, exactly as in the closed product photos: no gap where it "
                 "opens, nothing of the inside shows, and any fastening is done up as in those photos."
                 + (" The main product photo shows it open; do not copy its open state." if main_open else ""))
    elif state == "open":
        head += " In this shot the product is open, exactly as in the open product photo; its hardware stays as in that photo."
    pr = f.get("person_ref") and f.get("person_ref") != sh.get("key")    # never a shot's own still as its reference
    person = ("Any hands or arms belong to the same person as in the person reference photo: same skin, watch and sleeves "
              "(or bare forearm)." if pr else "")
    place = _place(i, f)
    if place:
        person += (" Unless this shot happens somewhere else (outdoors, at a car), it is the same room, the same table "
                   "surface and the same light as the place reference photo. Take only the room, surface and light from "
                   "it: this shot has its own camera distance and angle, never the place photo's framing.")
    # with a person reference the photo shows who it is, so the written people line goes first when space runs out
    # the look is what the person asked for: never dropped for length. It was ranked below the lessons and dropped
    # from all 8 stills of a black-studio storyboard, which then came back on a wooden table and before a wall (2026-12-09)
    # lessons that can't apply to this picture make room for those that can (the prompt is full with a real card)
    skip = ((() if pr or router.HANDS.search(sh["text"]) else ("hands",))
            + (("open-state", "state-physics") if state == "closed" else ()))      # the closed sentence above says it
    look = PACE.sub("", look).strip().rstrip(";,").rstrip(".") + "."
    return _fit_prompt([(0, head), (0, look), (4 if pr else 2, people), (1, lessons.guards(f.get("product_card"), skip, _about(f))), (0, person),
                        (0, products.prompt(card, _sent_parts(i, f, card), closed=state == "closed") if card else "")])


def _sent_parts(i: int, f: dict, card: dict) -> list[dict]:
    """The card's part photos as they are actually sent with shot i, under the tags they are sent with. The prompt
    listed "part2 = box open, lid up" while closed shots were sent no open photo and other tags (2026-12-09)."""
    parts = {p["asset"]: p["part"] for p in card.get("photos", [])}
    return [{"tag": r["tag"], "part": parts[r["asset"]]} for r in _keyframe_refs(i, f) if r["asset"] in parts]


def _keyframe_refs(i: int, f: dict) -> list[dict]:
    """Product references in the state the shot shows: a closed shot leads with closed-state photos and leaves out
    open ones (an open photo taught the model a raised lining and a split latch, 2026-12-08)."""
    sh = f["_shots"][i]
    card = products.get(f.get("product_card"))
    state = _shot_state(sh["text"], card)
    other = {"open": "closed", "closed": "open"}.get(state)
    same = _state_photos(card, state) if state else []
    opposite = {p["asset"] for p in _state_photos(card, other)} if other else set()
    main_is_opposite = f["product_photo"] in opposite
    same = [p for p in same if p["asset"] != f["product_photo"]]
    whole = [p for p in same if products.is_whole(p["part"])]
    lead = [{"asset": p["asset"], "tag": "product" if n == 0 and main_is_opposite and whole else f"state{n + 1}", "person": False}
            for n, p in enumerate(whole + [p for p in same if p not in whole])]
    if main_is_opposite and whole:
        refs = lead                      # a whole photo in the right state replaces the opposite-state main photo
    elif main_is_opposite:               # only close-ups of this state: keep the main photo for the overall look, after them
        refs = lead + [{"asset": f["product_photo"], "tag": "product_other_state", "person": False}]
    else:
        refs = [{"asset": f["product_photo"], "tag": "product", "person": False}] + lead
    seen = {r["asset"] for r in refs}
    refs += [{"asset": r["asset"], "tag": r["tag"], "person": False} for r in products.refs(card)
             if r["asset"] not in seen and r["asset"] not in opposite]
    pr = f.get("person_ref")
    if pr and pr != sh.get("key"):
        refs.append({"asset": pr, "tag": "person", "person": True})
    place = _place(i, f)
    if place and place not in (pr, sh.get("key")):      # the first still sets the room, table and light for the rest
        refs.append({"asset": place, "tag": "place", "person": True})
    return refs


async def run_storyboard(ctx: Ctx, f: dict) -> None:
    shots = parse_shots(f.get("shots"))
    if not shots:
        raise ValueError("Write at least one shot.")
    f["_shots"] = [{**sh, "key": None, "takes": [], "approved": False, "videos": [], "video": None} for sh in shots]
    brand, _ = ctx.act["brand"](f.get("brand_kit"))
    _, aspect = SHOT_RATIOS.get(f.get("ratio") or "Vertical 9:16", SHOT_RATIOS["Vertical 9:16"])
    warn = [f"Shot {i + 1}: {w}" for i, sh in enumerate(shots) for w in sh["warnings"]]
    if warn:
        s = ctx.step("Check the shot wording")
        ctx.done(s, " | ".join(warn))
    s = ctx.step(f"{len(shots)} keyframe(s): stills first, motion only after you approve them")
    # the first still sets the room, table and light: make it first, then the rest with it as a reference
    first = ctx.add_job(s, await ctx.act["images"](_keyframe_prompt(0, f, brand), refs=_keyframe_refs(0, f), aspect=aspect,
                                                    project_code=f.get("project_code", ""), board=f.get("board") or None))
    (first,) = await ctx.wait([first["id"]])
    f["_shots"][0]["key"] = first["inputs"]["result_asset"]["id"]
    jobs = []
    for i in range(1, len(shots)):
        j = ctx.add_job(s, await ctx.act["images"](_keyframe_prompt(i, f, brand), refs=_keyframe_refs(i, f), aspect=aspect,
                                                    project_code=f.get("project_code", ""), board=f.get("board") or None))
        jobs.append(j)
    done = [first] + (await ctx.wait([j["id"] for j in jobs]) if jobs else [])
    use_claude = _auto_claude()
    echoes = []
    for i, j in enumerate(done):
        aid = j["inputs"]["result_asset"]["id"]
        f["_shots"][i]["key"] = aid
        f["_shots"][i]["takes"] = [aid]
        if i and await asyncio.to_thread(_flag_echo, aid, f):
            echoes.append(i + 1)
        f["_shots"][i]["found"] = await asyncio.to_thread(auto_mark, aid, f["product_photo"], f["product_name"].strip(), use_claude)
        metrics.log("made", rid=ctx.run["id"], key=f"shot{i}", asset=aid, credits=metrics.job_credits(j["id"]), source="keyframe", used=True)
    # the first keyframe sets the person for the rest, when a shot shows one: a near-black product macro became the
    # "person" reference for every remake of a storyboard with no people in it (2026-12-09)
    if not f.get("person_ref") and f["_shots"] and any(router.HANDS.search(sh["text"]) for sh in f["_shots"]):
        f["person_ref"] = f["_shots"][0]["key"]
    ctx.save()
    ctx.done(s, "Review the keyframes: pick, remake or approve each one, then animate the approved shots."
             + (f" Shot {', '.join(map(str, echoes))} came back as a copy of the first still: make another still for it."
                if echoes else ""))


def _asset_path(aid: str | None) -> str | None:
    try:
        return assets.get(aid)["path"] if aid else None
    except Exception:  # noqa: BLE001
        return None


ECHO_LIMIT = 4.0      # mean grey difference: a model echoing a reference is ~1; different shots in one room are 7+


def _flag_echo(aid: str, f: dict) -> bool:
    """A still that is a copy of the first shot's still (its place reference) or the person reference is kept but
    marked failed, so it can't be approved by mistake. A medium shot came back 1.3 grey levels from the wide shot it
    was given as the place reference (2026-12-08); the copy check had gone with the near-copy filter."""
    first = (f.get("_shots") or [{}])[0].get("key")
    for ref in {first, f.get("person_ref")} - {None, aid}:
        try:
            if regions.near_copy(assets.get(aid)["path"], assets.get(ref)["path"], limit=ECHO_LIMIT):
                review.mark(aid, False, "A copy of the first shot's still (its place reference), not a new picture. "
                                        "Make another still for this shot.", by="echo-check")
                return True
        except Exception:  # noqa: BLE001 - a missing file is no reason to stop
            continue
    return False


def auto_mark(asset_id: str, product_photo: str, name: str, use_claude: bool) -> dict:
    """Find the product in a still: locally first (free), then Claude when allowed (about $0.02); never over a
    person's mark. Returns what happened."""
    if review.box_source(asset_id) == "person":
        return {"by": "person"}
    scene = Path(assets.get(asset_id)["path"])
    r = locate.find(Path(assets.get(product_photo)["path"]), scene)
    if r["sure"]:
        review.mark_box(asset_id, r["box"], by="auto-local")
        return {"by": "auto-local", "why": r["why"]}
    b = depth.find_in_studio(scene)      # dark studio stills: the nearest lit object (photo matching found none)
    if b:
        review.mark_box(asset_id, list(b), by="auto-local")
        return {"by": "auto-local", "why": "Found as the nearest lit object in a dark studio. Check it, and correct it if it's off."}
    if use_claude and review.available():
        b = review.locate(scene, Path(assets.get(product_photo)["path"]), name)
        if b:
            review.mark_box(asset_id, list(b), by="auto-claude")
            return {"by": "auto-claude", "why": "Found by Claude. Check it, and correct it if it's off."}
    return {"by": None, "why": r["why"]}


def _auto_claude() -> bool:
    brand, _ = ACT["brand"]()
    return bool(brand.get("auto_review"))       # the person already agreed to automatic Claude checks


def _shot(run: dict, i: int) -> dict:
    sh = (run["fields"].get("_shots") or [])
    if run["recipe"] != "storyboard_film" or not 0 <= i < len(sh):
        raise ValueError("No such shot.")
    return sh[i]


@_once(lambda rid, i, *a, **k: f"keyframes:{i}")
async def new_keyframes(rid: str, i: int, count: int = 1) -> dict:
    """More keyframe takes for one shot (about 7 credits each). They wait to be picked."""
    run = get_run(rid)
    f = run["fields"]
    _shot(run, i)
    if (f.get("_kbusy") or {}).get(str(i)):
        raise ValueError("Keyframes for this shot are already being made.")
    count = max(1, min(4, int(count)))
    _check_credits(count * SCENE_CREDITS)
    brand, _ = ACT["brand"](f.get("brand_kit"))
    _, aspect = SHOT_RATIOS.get(f.get("ratio") or "Vertical 9:16", SHOT_RATIOS["Vertical 9:16"])
    jobs = [await ACT["images"](_keyframe_prompt(i, f, brand), refs=_keyframe_refs(i, f), aspect=aspect,
                                project_code=f.get("project_code", ""), board=f.get("board") or None) for _ in range(count)]
    with _run_lock(rid):
        run = get_run(rid)
        run["fields"].setdefault("_kbusy", {})[str(i)] = [j["id"] for j in jobs]
        run["error"] = None
        _save(run)
    t = asyncio.create_task(_collect_keyframes(rid, i, [j["id"] for j in jobs]))
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)
    return get_run(rid)


async def _collect_keyframes(rid: str, i: int, job_ids: list[str]) -> None:
    waited, done = 0, []
    while waited < 1800:
        done = [store.get_job(j) for j in job_ids]
        if all(j and j["status"] in ("succeeded", "failed", "cancelled") for j in done):
            break
        await asyncio.sleep(POLL)
        waited += POLL
    got = []
    for j in done:
        if j and j["status"] == "succeeded":
            aid = j["inputs"]["result_asset"]["id"]
            got.append(aid)
            metrics.log("made", rid=rid, key=f"shot{i}", asset=aid, credits=metrics.job_credits(j["id"]), source="keyframe")
    # the checks run before the run is locked: awaiting them while holding the (thread) lock froze the whole server
    # when three shots were remade at once, since the next shot's collector blocked the event loop on it (2026-12-09)
    f = get_run(rid)["fields"]
    for aid in got:
        if i:
            await asyncio.to_thread(_flag_echo, aid, f)
        await asyncio.to_thread(auto_mark, aid, f["product_photo"], f["product_name"].strip(), _auto_claude())
    with _run_lock(rid):
        run = get_run(rid)
        f = run["fields"]
        f.setdefault("_kbusy", {}).pop(str(i), None)
        sh = f["_shots"][i]
        # every paid still is kept for the person to judge. Comparing with the shot's old still threw away 3 of 4
        # good new stills (2026-12-08): shots in the same room differ by only 7-13 grey levels, under the copy limit
        for aid in got:
            if aid not in sh["takes"]:
                sh["takes"].append(aid)
        if not got:
            run["error"] = "None of the new keyframes came through."
        _save(run)


def find_product(rid: str, i: int) -> dict:
    """Find the product in a shot's still with Claude (about $0.02), when the local match wasn't sure."""
    run = get_run(rid)
    sh = _shot(run, i)
    if not review.available():
        raise ValueError("Finding the product with Claude needs Claude on this computer; mark it by hand meanwhile.")
    r = auto_mark(sh["key"], run["fields"]["product_photo"], run["fields"]["product_name"].strip(), True)
    if not r.get("by"):
        raise ValueError("Claude couldn't find the product either; mark it by hand.")
    return get_run(rid)


def clear_interrupted(limit: int = 500) -> list[str]:
    """After a restart: what was mid-way in memory is gone, so its marks are cleared and the run says so. Scene and
    ad-scene marks, a listing video being made, voice and music being mixed, and a template still running stayed
    "being made" for good: the scene couldn't be made again or undone (2026-12-11). Storyboard stills are waited for
    again (resume_collectors), so those marks stay."""
    fixed = []
    for run in list_runs(limit):
        f = run.get("fields") or {}
        hit = []
        for k in ("_busy", "_ad_busy"):
            if f.get(k):
                hit.append(k)
        if f.get("_video_busy"):
            hit.append("_video_busy")
        if (f.get("_finish") or {}).get("status") == "running":
            hit.append("_finish")
        if not hit and run.get("status") != "running":
            continue
        with _run_lock(run["id"]):
            r = get_run(run["id"])
            g = r["fields"]
            for k in ("_busy", "_ad_busy"):
                g.pop(k, None)
            g.pop("_video_busy", None)
            if (g.get("_finish") or {}).get("status") == "running":
                g["_finish"] = {**g["_finish"], "status": "failed", "error": "Stopped by a restart. Make it again."}
            if r.get("status") == "running":
                r["status"] = "failed"
                r["error"] = "Stopped by a restart before it finished. Run the step again."
            _save(r)
        fixed.append(run["id"])
    return fixed


def resume_collectors(limit: int = 200) -> int:
    """After a restart, wait again for stills a storyboard was still waiting for. A restart lost the waiting, so
    paid stills never joined their shots and the shots stayed 'being made' for good (2026-12-09)."""
    n = 0
    for run in list_runs(limit):
        for k, ids in ((run.get("fields") or {}).get("_kbusy") or {}).items():
            jobs = [store.get_job(j) for j in ids]
            fix = len(ids) == 1 and jobs[0] and jobs[0]["task_type"] != "image_gen"
            coro = _collect_shot_fix(run["id"], int(k), ids[0]) if fix else _collect_keyframes(run["id"], int(k), ids)
            t = asyncio.create_task(coro)
            _tasks.add(t)
            t.add_done_callback(_tasks.discard)
            n += 1
    return n


def track_shot_fix(rid: str, i: int, job_id: str) -> dict:
    """Wait for a partial fix of a shot's still; the result joins the takes to be picked (never swapped in)."""
    _shot(get_run(rid), i)
    with _run_lock(rid):
        run = get_run(rid)
        run["fields"].setdefault("_kbusy", {})[str(i)] = [job_id]
        _save(run)
    t = asyncio.create_task(_collect_shot_fix(rid, i, job_id))
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)
    return get_run(rid)


async def _collect_shot_fix(rid: str, i: int, job_id: str) -> None:
    waited, j = 0, None
    while waited < 1800:
        j = store.get_job(job_id)
        if j and j["status"] in ("succeeded", "failed", "cancelled"):
            break
        await asyncio.sleep(POLL)
        waited += POLL
    with _run_lock(rid):
        run = get_run(rid)
        run["fields"].setdefault("_kbusy", {}).pop(str(i), None)
        if j and j["status"] == "succeeded":
            aid = j["inputs"]["result_asset"]["id"]
            run["fields"]["_shots"][i]["takes"].append(aid)
            metrics.log("fixed", rid=rid, key=f"shot{i}", asset=None, credits=metrics.job_credits(job_id), source="fix")
        else:
            run["error"] = f"The fix didn't come through: {(j or {}).get('error') or (j or {}).get('status')}"
        _save(run)


def shot_update(rid: str, i: int, pick: str | None = None, approve: bool | None = None, camera: str | None = None,
                video: str | None = None, text: str | None = None) -> dict:
    """Pick a keyframe, approve it, change the camera move or pick a video take. Free."""
    with _run_lock(rid):
        run = get_run(rid)
        sh = _shot(run, i)
        if pick is not None:
            if pick not in sh["takes"]:
                raise ValueError("That keyframe isn't one of this shot's.")
            if pick != sh["key"]:
                sh["key"], sh["approved"], sh["video"] = pick, False, None
                metrics.log("used", rid=rid, key=f"shot{i}", asset=pick)
        if text is not None and text.strip() and text.strip() != sh["text"]:
            sh["text"], sh["warnings"], sh["approved"] = text.strip()[:400], shot_warnings(text), False
        if camera is not None:
            if camera not in CAMERA:
                raise ValueError("Unknown camera move.")
            if camera != sh["camera"]:
                sh["camera"], sh["video"] = camera, None
        if approve is not None:
            if approve and (review.get(sh["key"]) or {}).get("verdict") == "fail":
                raise ValueError("This keyframe failed its check; pick or make another one first.")
            sh["approved"] = bool(approve)
        if video is not None:
            if video not in [v["job"] for v in sh["videos"]]:
                raise ValueError("That clip isn't one of this shot's.")
            sh["video"] = video
        _save(run)
    return get_run(rid)


def _animate_plan(run: dict, only: list[int] | None = None) -> list[int]:
    """Approved shots with no clip yet; or, when asked for, more clips for chosen approved shots."""
    _refresh_videos(run)
    shots = run["fields"].get("_shots") or []
    if only is not None:
        return [i for i in only if 0 <= i < len(shots) and shots[i]["approved"]
                and not any(v.get("status") == "running" for v in shots[i]["videos"])]
    return [i for i, sh in enumerate(shots) if sh["approved"] and not sh["videos"]]


FREE_WHY = ("Free: the approved still is moved like a camera, so the product can't change; nothing in the picture "
            "moves by itself.")


FILM_CUT = 0.0          # storyboard films are joined with straight cuts


def _shot_route(f: dict, sh: dict) -> dict:
    """The model for one shot, chosen from what it needs (app/router.py). Falls back to the default model."""
    secs = int(f.get("shot_seconds") or 5)
    ratio, _ = SHOT_RATIOS.get(f.get("ratio") or "Vertical 9:16", SHOT_RATIOS["Vertical 9:16"])
    if f.get("video_priority") == "free":       # the approved still, moved like a camera here: no credits
        o = {"provider": "still", "name": "Camera move on the still (free, made here)", "model": "still-move",
             "seconds": secs, "ratio": ratio, "audio": False, "credits": 0}
        return {"pick": o, "runner_up": None, "why": FREE_WHY, "why_parts": [FREE_WHY]}
    if "route" in ACT:
        return ACT["route"](sh["text"], sh["camera"], secs, ratio, f.get("video_priority") or "balanced")
    per = ACT["video_credits"](secs) if "video_credits" in ACT else secs * 12
    model = ACT["video_model"]() if "video_model" in ACT else ""
    o = {"provider": "auto", "name": model, "model": model, "seconds": secs, "ratio": ratio, "audio": None, "credits": per}
    return {"pick": o, "runner_up": None, "why": "", "why_parts": []}


QUOTE_NONE_APPROVED = "Approve stills to animate them."
QUOTE_ALL_DONE = "Every approved shot has a clip. For another, use Another clip on that shot."


def animate_quote(rid: str, takes: int = 1, only: list[int] | None = None, compare: bool = False,
                  priority: str | None = None) -> dict:
    """What animating costs, shot by shot: the model each shot gets and why. With compare, each shot also gets
    one clip on the runner-up model, to see side by side which does the shot better."""
    run = get_run(rid)
    f = {**run["fields"], **({"video_priority": priority} if priority else {})}
    todo = _animate_plan(run, only)
    secs = int(f.get("shot_seconds") or 5)
    table = motion_stats.stats()
    shots = f.get("_shots") or []
    plan, warnings, total = [], [], 0.0
    for i in todo:
        r = _shot_route(f, shots[i])
        o, alt = r["pick"], r.get("runner_up") if compare else None
        cost = o["credits"] * takes + (alt["credits"] if alt else 0)
        total += cost
        plan.append({"shot": i + 1, "model": o["name"], "provider": o["provider"], "seconds": o["seconds"],
                     "credits": round(cost, 1), "why": r["why"], "why_parts": r.get("why_parts") or [],
                     "compare": alt["name"] if alt else None})
        if a := motion_stats.advice(o["model"], shots[i]["camera"], table):
            warnings.append({"shot": i + 1, **a})
        warnings += [{"shot": i + 1, "text": w} for w in shot_warnings(shots[i]["text"])]   # spent credits on these once
    models = sorted({p["model"] for p in plan})
    # why there is nothing to animate: "approve a still" is wrong advice once every approved shot has its clip
    note = "" if todo else (QUOTE_ALL_DONE if any(sh["approved"] for sh in shots) else QUOTE_NONE_APPROVED)
    return {"shots": [i + 1 for i in todo], "note": note, "takes": takes, "seconds": secs, "credits": round(total, 1),
            "model": ", ".join(models), "plan": plan, "compare": compare, "warnings": warnings,
            "priority": f.get("video_priority") or "balanced"}


@_once("animate")
async def animate(rid: str, takes: int = 1, only: list[int] | None = None, compare: bool = False,
                  priority: str | None = None) -> dict:
    """Turn every approved keyframe without a clip into motion (video credits), each shot on the model that suits
    it. Each clip gets the motion check."""
    run = get_run(rid)
    f = run["fields"]
    if only is not None:
        only = sorted({int(x) for x in only})          # [0, 0, 0] bought shot 1 three times
    todo = _animate_plan(run, only)
    if not todo:
        raise ValueError("Approve at least one keyframe first." if only is None else "That shot isn't approved, or its clips are still being made.")
    takes = max(1, min(3, int(takes)))
    if priority:
        with _run_lock(rid):
            run = get_run(rid)
            run["fields"]["video_priority"] = priority if priority in ("balanced", "cheapest", "best", "free") else "balanced"
            _save(run)
        f = run["fields"]
    q = animate_quote(rid, takes, only, compare)
    _check_credits(q["credits"])
    made = {}
    for i in todo:
        sh = f["_shots"][i]
        prompt = _video_prompt(sh, f)
        r = _shot_route(f, sh)
        runs = [r["pick"]] * takes + ([r["runner_up"]] if compare and r.get("runner_up") else [])
        made[i] = []
        lens, fades = f.get("shot_lengths") or [], _shot_fades(f) or []
        free = {}
        if i < len(lens) and lens[i]:
            free["used"] = float(lens[i])                 # the free move fits the length the film uses
        if i < len(fades) and fades[i]:
            free["sweep"] = True                          # the ad revealed this shot with light out of black
        for o in runs:
            j = await ACT["generate"](prompt, image=sh["key"], duration=o["seconds"], ratio=o["ratio"],
                                      project_code=f.get("project_code", ""), board=f.get("board") or None, camera=sh["camera"],
                                      provider=o["provider"], audio=o["audio"], **(free if o["provider"] == "still" else {}))
            made[i].append(j["id"])
    with _run_lock(rid):
        run = get_run(rid)
        for i, ids in made.items():
            run["fields"]["_shots"][i]["videos"] += [{"job": jid, "status": "running"} for jid in ids]
        run["error"] = None
        _save(run)
    return get_run(rid)


def _refresh_videos(d: dict) -> None:
    """Fill in each shot's clips from their jobs: status, url, motion check."""
    for sh in (d["fields"] or {}).get("_shots") or []:
        for v in sh["videos"]:
            j = store.get_job(v["job"])
            if not j:
                continue
            v["status"] = {"succeeded": "done", "failed": "failed", "cancelled": "failed"}.get(j["status"], "running")
            v["model"] = j.get("model")
            if v["status"] == "done":
                v["url"] = f"/files/outputs/{j['output_path']}"
                v["thumb"] = f"/files/outputs/{j['inputs']['thumb']}" if j["inputs"].get("thumb") else None
                v["vcheck"] = j["inputs"].get("vcheck")
                v["person_verdict"] = j["inputs"].get("person_verdict")
                v["note"] = j["inputs"].get("note")
                v["sheet"] = f"/files/outputs/{j['inputs']['vcheck_sheet']}" if j["inputs"].get("vcheck_sheet") else None
        done = [v for v in sh["videos"] if v["status"] == "done"]
        if not sh.get("video") and len(done) == 1 and (done[0].get("vcheck") or {}).get("verdict") != "warn" \
                and (done[0].get("person_verdict") or {}).get("ok") is not False:
            sh["auto_video"] = done[0]["job"]        # one clean take: offered as the pick, never chosen silently


async def assemble(rid: str) -> dict:
    """Join the picked clips in order into one film (local)."""
    run = get_run(rid)
    f = run["fields"]
    shots = f.get("_shots") or []
    missing = [i + 1 for i, sh in enumerate(shots) if not sh.get("video")]
    if missing:
        raise ValueError("Pick a clip for shot " + ", ".join(map(str, missing)) + " first.")
    fmt = {"Vertical 9:16": "9:16", "Square 1:1": "1:1", "Wide 16:9": "16:9"}.get(f.get("ratio") or "Vertical 9:16", "9:16")
    # cuts, not dissolves: a dissolve between two similar frames reads as a mistake (2026-12-08)
    lengths = f.get("shot_lengths")           # copied from an ad's structure: each shot as long as there
    lengths = [float(x) for x in lengths][:len(shots)] if isinstance(lengths, list) and lengths else None
    card = await asyncio.to_thread(_end_card, f, fmt)
    ids, lens, fades = _with_card(f, [sh["video"] for sh in shots], lengths, card)
    j = await ACT["sequence"](ids, fmt, FILM_CUT, f.get("project_code", ""), lengths=lens, fades=fades)
    with _run_lock(rid):
        run = get_run(rid)
        run["fields"]["_film"] = j["id"]
        run["fields"]["_end_card"] = card
        _save(run)
    return get_run(rid)


def _end_card(f: dict, fmt: str) -> str | None:
    """A closing logo clip (a local job) when the brand kit has a logo and the run doesn't turn it off. Storyboard
    films ended on the last product shot with no brand at all (2026-12-09)."""
    if f.get("end_card") is False:
        return None
    brand, logo = ACT["brand"](f.get("brand_kit"))
    if not logo:
        return None
    w, h = finishing.FORMATS.get(fmt, (1080, 1920))
    job = store.create_job(task_type="end_card", provider="local", model="studio", params={"prompt": "Closing logo"},
                           inputs={}, project_code=f.get("project_code") or None)
    out = OUTPUTS / f"{job['id']}.mp4"
    try:
        finishing.reveal_card(Path(logo), w, h, finishing.CARD_SECONDS, out)
    except Exception as e:  # noqa: BLE001 - a film without its card is still a film
        store.update_job(job["id"], status="failed", error=str(e)[:300])
        return None
    store.update_job(job["id"], status="succeeded", progress=1, output_path=out.name, est_seconds=finishing.CARD_SECONDS)
    return job["id"]


def _with_card(f: dict, ids: list, lengths: list | None, card: str | None) -> tuple[list, list | None, list | None]:
    """The clips to join with the closing logo last: it rises out of black, and gets its own length."""
    fades = _shot_fades(f)
    if not card:
        return ids, lengths, fades
    n = len(ids)
    lens = (list(lengths) + [0.0] * n)[:n] if lengths else [0.0] * n
    lens = [x if x else 99.0 for x in lens] + [finishing.CARD_SECONDS]
    return ids + [card], lens, (list(fades or [""] * n) + [""] * n)[:n] + ["in"]


# ---------------------------------------------------------------- voiceover, music, captions, level

FINISH_MUSIC = ("Calm, refined instrumental for a premium product film: soft felt piano, warm pads, flowing and "
                "legato. No staccato, no repeated pulsing notes, no kick drum or thumping bass, no vocals.")
# no pulse at all: a thudding low pulse, then staccato notes on every beat, sounded cheap and dated to the user; they
# chose sustained ambient texture (2026-12-09)
DARK_MUSIC = ("Sustained, evolving ambient textures for a luxury product film: long airy pads, soft shimmering highlights "
              "like light passing over polished metal, a slow deep warmth underneath. Legato and continuous: no "
              "staccato, no repeated pulsing notes, no drums, no vocals.")
# "minimal, restrained, a deep low pulse" for 12 s came back as a quiet drone with one hit, no top end, fading to
# silence 2.5 s before the film ended (2026-12-09): every brief now asks for a full, bright track throughout
STEADY = (" It sounds full from the first second and stays full to the very end: no intro, no build from silence, no "
          "long pauses, no fade-out. A polished modern mix with a clear, bright top end.")
MUSIC_EXTRA = 10        # seconds of music made beyond the film: room to pick its steadiest stretch (4 s was not enough)
DARK_LOOK = re.compile(r"\b(dark|moody|low-key|low key|black background|noir|shadowy)\b", re.I)


def _music_brief(f: dict) -> str:
    """The film's music follows its look: a dark black-studio film got the calm felt-piano brief every film got
    (2026-12-09). The copied ad's tempo is not asked for: with one the model wrote a pulse on every beat, which the
    user found cheap; cuts still move onto the music's own beat when it has one."""
    return (DARK_MUSIC if DARK_LOOK.search(f.get("look") or "") else FINISH_MUSIC) + STEADY


def _film_job(run: dict) -> dict:
    fid = (run["fields"] or {}).get("_film")
    j = store.get_job(fid) if fid else None
    if not j or j["status"] != "succeeded":
        raise ValueError("Join the clips into a film first.")
    return j


def _brand_text_font() -> Path:
    brand, _ = ACT["brand"]()
    if brand.get("font_text"):
        try:
            return Path(assets.get(brand["font_text"])["path"])
        except Exception:  # noqa: BLE001
            pass
    return Path(__file__).parent / "fonts" / "Jost-Regular.ttf"


def _versions(script: str, versions: list[dict] | None) -> list[dict]:
    """The main voiceover first, then each language version: [{key, lang, script}]."""
    items = []
    if (script or "").strip():
        items.append({"key": "main", "lang": voice.lang_of(script), "script": script.strip()})
    seen = {i["lang"] for i in items}
    for v in (versions or [])[:5]:
        lang, text = (v.get("lang") or "").strip(), (v.get("script") or "").strip()
        if lang not in voice.LANGS:
            raise ValueError(f"Unsupported language: {lang}.")
        if text and lang not in seen:
            items.append({"key": lang, "lang": lang, "script": text})
            seen.add(lang)
    return items


SHAPES = {"9:16": (1080, 1920), "4:5": (1080, 1350), "1:1": (1080, 1080), "16:9": (1920, 1080)}
_job_lock = threading.Lock()


def _film_path(run: dict, lengths: list[float] | None = None) -> list | None:
    """The product's path through the joined film, from each picked clip's motion check. With lengths (shots
    trimmed to land on the beat), each clip's path stops where its shot does."""
    lengths = lengths or _shot_lengths(run)
    clips = []
    for n, sh in enumerate(run["fields"].get("_shots") or []):
        j = store.get_job(sh.get("video")) if sh.get("video") else None
        if not j:
            return None
        secs = media.probe(OUTPUTS / j["output_path"]).get("seconds") or 0
        if lengths and n < len(lengths):
            secs = min(secs, lengths[n])
        tr = [x for x in (_clip_track(j) or []) if x.get("t", 0) < secs]
        clips.append({"seconds": secs, "track": tr})
    if run["fields"].get("_end_card"):
        clips.append({"seconds": finishing.CARD_SECONDS, "track": []})
    return reframe.film_path(clips, FILM_CUT)


def _clip_track(j: dict) -> list | None:
    """A clip's product path: exact for a camera move made here, else the motion check's tracking."""
    if j.get("provider") == "still":
        from .providers import still
        try:
            return still.job_track(j) or None
        except Exception:  # noqa: BLE001
            pass
    return (j["inputs"].get("vcheck") or {}).get("track")


def _shot_fades(f: dict) -> list[str] | None:
    """Each shot's rise out of / fall into black, copied from an ad's structure, if any."""
    fd = f.get("shot_fades")
    n = len(f.get("_shots") or [])
    return [str(x or "") for x in fd][:n] if isinstance(fd, list) and any(fd) else None


def _shot_lengths(run: dict) -> list[float] | None:
    """Shot lengths copied from an ad's structure, if any."""
    ls = (run.get("fields") or {}).get("shot_lengths")
    return [float(x) for x in ls] if isinstance(ls, list) and ls else None


def _film_segments(run: dict, lengths: list[float] | None = None) -> list[tuple[float, float, str]] | None:
    """Each shot's time in the joined film and its size (wide, close, detail...), so each shape version can treat
    shots one by one: one macro shot used to send the whole film to a blurred fill (2026-12-08)."""
    lengths = lengths or _shot_lengths(run)
    out, t = [], 0.0
    for sh in run["fields"].get("_shots") or []:
        j = store.get_job(sh.get("video")) if sh.get("video") else None
        if not j:
            return None
        secs = media.probe(OUTPUTS / j["output_path"]).get("seconds") or 0
        if lengths and len(out) < len(lengths):
            secs = min(secs, lengths[len(out)])
        out.append((t, t + secs, direction.shot_size(sh["text"]) or "medium"))
        t += max(0.0, secs - FILM_CUT)
    if run["fields"].get("_end_card"):       # the closing logo: shown whole in every shape
        out.append((t, t + finishing.CARD_SECONDS, "detail"))
    return out


def _job_path(j: dict, depth: int = 0) -> list | None:
    """The product's path through any video: a clip's own track, an edit's clips joined, or a mix's picture."""
    if not j or depth > 4:
        return None
    if j["task_type"] in ("image_to_video", "text_to_video"):
        tr = _clip_track(j) or []
        return [(x["t"], x["box"], x.get("prev")) for x in tr if x.get("box")] or None
    if j["task_type"] == "sequence":
        clips = []
        for cid in j["params"].get("clips") or []:
            c = store.get_job(cid)
            if not c:
                return None
            clips.append({"seconds": media.probe(OUTPUTS / c["output_path"]).get("seconds") or 0,
                          "track": _clip_track(c)})
        return reframe.film_path(clips, float(j["params"].get("crossfade") or 0))
    if j["task_type"] == "mix":
        return _job_path(store.get_job(j["params"].get("base")), depth + 1)
    return None


def _has_voice(j: dict, depth: int = 0) -> bool:
    """Does this video already carry a voiceover (a mix with a voice layer, or a talking-head dub)?"""
    if not j or depth > 4:
        return False
    if j["task_type"] == "mix":
        return any(l.get("kind") == "voice" for l in j["params"].get("layers") or []) or _has_voice(store.get_job(j["params"].get("base")), depth + 1)
    return j["task_type"] in ("dub", "performance")


# A finishing target is a storyboard run ("run", id) or any finished video ("job", id).
def _target_film(kind: str, tid: str) -> dict:
    if kind == "run":
        return _film_job(get_run(tid))
    j = store.get_job(tid)
    if not j or j["status"] != "succeeded" or not j.get("output_path") or not str(j["output_path"]).endswith(".mp4"):
        raise ValueError("Pick a finished video.")
    return j


def _target_state(kind: str, tid: str) -> dict | None:
    if kind == "run":
        return (get_run(tid)["fields"] or {}).get("_finish")
    return (store.get_job(tid)["inputs"] or {}).get("finish")


def _set_target_state(kind: str, tid: str, fn) -> None:
    if kind == "run":
        with _run_lock(tid):
            run = get_run(tid)
            fn(run["fields"])
            _save(run)
        return
    with _job_lock:
        j = store.get_job(tid)
        inp = dict(j["inputs"] or {})
        fn(inp)
        store.update_job(tid, inputs=json.dumps(inp))


def _sfx_cues(rid: str, kind: str, lengths: list[float] | None = None) -> list[dict]:
    """Sound cues for a storyboard film (cuts and actions); none for other videos."""
    if kind != "run":
        return []
    run = get_run(rid)
    if run["recipe"] != "storyboard_film":
        return []
    shots = run["fields"].get("_shots") or []
    if lengths is None:
        js = [store.get_job(sh.get("video")) if sh.get("video") else None for sh in shots]
        if any(j is None for j in js):
            return []
        lengths = [media.probe(OUTPUTS / j["output_path"]).get("seconds") or 0 for j in js]
    return sfx.plan(shots, lengths)


def finish_quote(rid: str, script: str, music: bool, versions: list[dict] | None = None, kind: str = "run",
                 effects: bool = False) -> dict:
    film = _target_film(kind, rid)
    secs = media.probe(OUTPUTS / film["output_path"]).get("seconds") or 0
    brand, _ = ACT["brand"](get_run(rid)["fields"].get("brand_kit") if kind == "run" else None)
    items = _versions(script, versions)
    out, credits = [], 0.0
    for it in items:
        spoken = voice.pronounce(it["script"], brand.get("pronunciations"))
        out.append({**it, "spoken": spoken, "fit": voice.fit(it["script"], secs, it["lang"])})
        credits += (ACT["audio_credits"]("tts", {"text": spoken}) if "audio_credits" in ACT else 0) or 0
    if music:
        credits += (ACT["audio_credits"]("music", {"duration": max(5, round(secs) + MUSIC_EXTRA)}) if "audio_credits" in ACT else 0) or 0
    cues = _sfx_cues(rid, kind) if effects else []
    if cues:
        credits += sfx.credits(cues)
    main = next((x for x in out if x["key"] == "main"), None)
    has_voice = _has_voice(film)
    has_sound = bool(media.probe(OUTPUTS / film["output_path"]).get("has_audio"))
    return {"seconds": round(secs, 1), "fit": main["fit"] if main else None, "spoken": main["spoken"] if main else "",
            "versions": [x for x in out if x["key"] != "main"], "credits": round(credits, 1),
            "effects": [{"t": c["t"], "sound": c["prompt"]} for c in cues],
            "has_sound": has_sound, "has_voice": has_voice,
            "sound_note": ("This video already has a voiceover: remove its sound so two voices don't talk at once." if has_voice
                           else "")}


@_once("finish")
async def finish_film(rid: str, script: str, voice_name: str, music: bool, captions: bool,
                      versions: list[dict] | None = None, shapes: list[str] | None = None, kind: str = "run",
                      original: float | None = None, tone: dict | None = None, delivery: dict | None = None,
                      effects: bool = False) -> dict:
    """Voiceover (brand words said right, speed fitted), music under it, level to -14 LUFS, captions, the same
    film in other languages and other shapes. Credits: the voices and music only; the rest is local."""
    script = (script or "").strip()
    q = finish_quote(rid, script, music, versions, kind, effects)
    items = [{"key": "main", "lang": voice.lang_of(script), "script": script, "fit": q["fit"]}] if script else []
    items += [{k: v[k] for k in ("key", "lang", "script", "fit")} for v in q["versions"]]
    if not items and not music:
        raise ValueError("Write a voiceover script or add music.")
    bad = [it for it in items if it["fit"]["level"] == "warn"]
    if bad:
        raise ValueError((f"{voice.LANG_NAMES[bad[0]['lang']]}: " if bad[0]["key"] != "main" else "") + bad[0]["fit"]["text"])
    now_state = (get_run(rid)["fields"].get("_finish") if kind == "run" else (store.get_job(rid) or {}).get("inputs", {}).get("finish")) or {}
    if now_state.get("status") == "running":
        raise ValueError("The voice and music are already being made for this film: wait for them to finish.")
    if original is None:
        original = 0.0 if kind == "run" or q["has_voice"] else 0.3
    if items and q["has_voice"] and original > 0:
        raise ValueError(q["sound_note"])
    _check_credits(q["credits"])
    film = _target_film(kind, rid)
    code = film.get("project_code") or ""
    jobs = {}
    for it in items:      # make_audio says brand words right
        d = {k: v for k, v in (delivery or {}).items() if k in ("stability", "style") and v is not None}
        jobs["voice:" + it["key"]] = (await ACT["audio"]("tts", text=it["script"], voice=voice_name or "Serene", speed=it["fit"]["speed"],
                                                          language=it["lang"], project_code=code,
                                                          brand_kit=get_run(rid)["fields"].get("brand_kit") if kind == "run" else None,
                                                          **d))["id"]
    if music:
        brief = _music_brief(get_run(rid)["fields"]) if kind == "run" else FINISH_MUSIC + STEADY
        jobs["music"] = (await ACT["audio"]("music", prompt=brief, duration=max(5, round(q["seconds"]) + MUSIC_EXTRA), instrumental=True,
                                             project_code=code))["id"]
    sounds = {}
    for n, p in enumerate(dict.fromkeys(c["prompt"] for c in _sfx_cues(rid, kind)) if effects else []):
        secs_ = max(c["seconds"] for c in _sfx_cues(rid, kind) if c["prompt"] == p)
        jobs[f"sfx:{n}"] = (await ACT["audio"]("sfx", prompt=p, duration=secs_, project_code=code))["id"]
        sounds[p] = f"sfx:{n}"
    if not items:
        items = [{"key": "main", "lang": "en", "script": ""}]
    state = {"effects": sounds,"status": "running", "jobs": jobs, "script": script, "captions": captions, "original": original,
             "tone": voice.tune_settings(tone) if tone else None,
             "shapes": [x for x in (shapes or []) if x in SHAPES],
             "items": [{k: it[k] for k in ("key", "lang", "script")} for it in items], "out": {}}
    key = "_finish" if kind == "run" else "finish"
    _set_target_state(kind, rid, lambda d: d.__setitem__(key, state))
    t = asyncio.create_task(_finish_film(rid, kind))
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)
    return get_run(rid) if kind == "run" else store.get_job(rid)


async def _finish_one(film: dict, it: dict, vjob: dict | None, mjob: dict | None, captions: bool,
                      shapes: list[str] | None = None, path: list | None = None, original: float = 0.0,
                      segments: list | None = None, tone: dict | None = None, extra: list | None = None,
                      music_from: float = 0.0) -> dict:
    lead = 0.4
    layers = []
    if vjob:
        vid = vjob["inputs"]["result_asset"]["id"]
        if tone:                     # the same voice, shaped here: warmth, breath, closeness, speed (free)
            tuned = OUTPUTS / f"{vjob['id']}_tuned_{uuid.uuid4().hex[:6]}.mp3"
            await asyncio.to_thread(voice.tune, Path(assets.get(vid)["path"]), tuned, tone)
            vid = assets.register(tuned, origin=vjob["id"])["id"]
        layers.append({"asset": vid, "kind": "voice", "volume": 1.0, "start": lead})
    if mjob:
        under = (tone or {}).get("music", 0.35)
        layers.append({"asset": mjob["inputs"]["result_asset"]["id"], "kind": "music", "volume": under if vjob else 0.8,
                       "offset": music_from})
    layers += extra or []
    mix = await ACT["mix"](film["id"], layers, original)
    level_out = OUTPUTS / f"{mix['id']}_level.mp4"
    level = await asyncio.to_thread(voice.normalise, OUTPUTS / mix["output_path"], level_out)
    final, srt_name, checks = level_out, None, [voice.loudness_check(level)]
    vsecs = media.probe(Path(assets.get(layers[0]["asset"])["path"])).get("seconds") or 0 if vjob else 0
    cs, font = None, None
    if it["script"] and captions and vjob:
        meta = media.probe(level_out)
        cs = voice.cues(it["script"], lead, max(1.0, vsecs), lang=it["lang"])
        srt_name = f"{mix['id']}.srt"
        (OUTPUTS / srt_name).write_text(voice.srt(cs), encoding="utf-8")
        font, note = voice.caption_font(it["script"], _brand_text_font(), it["lang"])
        if note:
            checks.append({"level": "info", "text": note})
        capped = OUTPUTS / f"{mix['id']}_captions.mp4"
        if font and await asyncio.to_thread(voice.burn, level_out, cs, capped, (meta.get("width") or 720, meta.get("height") or 1280), font):
            final = capped
            checks.append({"level": "ok", "text": f"Captions burned in ({len(cs)} lines), kept above the bottom bar; SRT file too."})
        elif font:
            checks.append({"level": "info", "text": "This computer's ffmpeg can't draw captions; the SRT file is ready to upload instead."})
    made = {}
    for shp in shapes or []:            # other shapes: reframed from the film without captions, then captioned for that shape
        size = SHAPES[shp]
        tag = shp.replace(":", "x")
        shaped = OUTPUTS / f"{mix['id']}_{tag}.mp4"
        p = await asyncio.to_thread(reframe.render, level_out, shaped, size, path, segments)
        if p["mode"] == "same":
            made[shp] = {"file": final.name, "mode": "same", "why": p["why"]}
            continue
        out = shaped
        if cs and font:
            capped = OUTPUTS / f"{mix['id']}_{tag}_captions.mp4"
            if await asyncio.to_thread(voice.burn, shaped, cs, capped, size, font):
                out = capped
        made[shp] = {"file": out.name, "mode": p["mode"], "why": p["why"]}
    if it["script"] and vjob:
        over = lead + vsecs - (media.probe(final).get("seconds") or 0)
        checks.append({"level": "ok" if over <= 0 else "warn",
                       "text": f"The voice ends {abs(over):.1f} s before the film does." if over <= 0
                       else f"The voice runs {over:.1f} s past the end of the film and is cut off: shorten the script."})
    return {"lang": it["lang"], "mix": mix["id"], "file": final.name, "srt": srt_name, "level": level, "checks": checks,
            "shapes": made}


async def _finish_film(rid: str, kind: str = "run") -> None:
    key = "_finish" if kind == "run" else "finish"

    def fail(msg):
        _set_target_state(kind, rid, lambda d: d[key].update(status="failed", error=msg[:300]))
    try:
        fin = _target_state(kind, rid)
        waited = 0
        while waited < 1800:
            js = {k: store.get_job(v) for k, v in fin["jobs"].items()}
            if all(j and j["status"] in ("succeeded", "failed", "cancelled") for j in js.values()):
                break
            await asyncio.sleep(POLL)
            waited += POLL
        bad = [k for k, j in js.items() if not j or j["status"] != "succeeded"]
        if bad:
            return fail("The " + " and ".join(k.replace("voice:main", "voice").replace("voice:", "voice in ") for k in bad)
                        + " didn't come through; nothing was changed.")
        film = _target_film(kind, rid)
        lengths, beat_note, music_from = None, None, 0.0
        if js.get("music"):             # the steadiest stretch of the track, not its rise and fade
            mp = Path(assets.get(js["music"]["inputs"]["result_asset"]["id"])["path"])
            music_from = await asyncio.to_thread(finishing.music_window, mp,
                                                 media.probe(OUTPUTS / film["output_path"]).get("seconds") or 0)
        if kind == "run" and get_run(rid)["recipe"] == "storyboard_film" and js.get("music") and fin.get("beat_cuts", True):
            film, lengths, beat_note = await _cut_on_beat(get_run(rid), film, js["music"], music_from)
        extra = []
        for c in _sfx_cues(rid, kind, lengths) if fin.get("effects") else []:
            sj = js.get(fin["effects"].get(c["prompt"], ""))
            if sj:                      # each sound made once, placed where every cut and action needs it
                extra.append({"asset": sj["inputs"]["result_asset"]["id"], "kind": "sfx", "volume": c["volume"], "start": c["t"]})
        path, segments = None, None
        if fin.get("shapes"):
            path = await asyncio.to_thread(_film_path, get_run(rid), lengths) if kind == "run" else await asyncio.to_thread(_job_path, film)
            if kind == "run" and get_run(rid)["recipe"] == "storyboard_film":
                segments = await asyncio.to_thread(_film_segments, get_run(rid), lengths)
        outs = {}
        for it in fin["items"]:
            outs[it["key"]] = await _finish_one(film, it, js.get("voice:" + it["key"]), js.get("music"), fin["captions"],
                                                fin.get("shapes"), path, fin.get("original", 0.0), segments, fin.get("tone"),
                                                extra, music_from)
        main = outs.get("main") or next(iter(outs.values()))
        if beat_note:
            for o in outs.values():
                o["checks"].insert(0, {"level": "ok", "text": beat_note})
        if js.get("music"):             # the film is listened to before it is called done: its own sound, after the
            done_path = OUTPUTS / main["file"]        # evening out (the raw track's rise read as a hole, 2026-12-09)
            secs = media.probe(done_path).get("seconds") or 0
            for why in await asyncio.to_thread(finishing.music_problems, done_path, secs, 0.0, (0.6, 1.6)):
                for o in outs.values():
                    o["checks"].insert(0, {"level": "warn", "text": "Music: " + why})
        _set_target_state(kind, rid, lambda d: d[key].update(status="done", out=outs, mix=main["mix"], file=main["file"],
                                                             srt=main["srt"], level=main["level"], checks=main["checks"]))
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        fail(str(e))


async def retune(rid: str, tone: dict, kind: str = "run") -> dict:
    """Shape the finished film's voice again (warmth, breath, closeness, speed, pitch, music level) and remix,
    using the voice and music already made: no credits."""
    fin = _target_state(kind, rid)
    if not fin or fin.get("status") != "done":
        raise ValueError("Finish the film first; tuning reuses its voice and music.")
    if not any(k.startswith("voice:") or k == "music" for k in fin.get("jobs") or {}):
        raise ValueError("This film has no voiceover or music to tune.")       # a music-only film remixes too
    key = "_finish" if kind == "run" else "finish"
    _set_target_state(kind, rid, lambda d: d[key].update(status="running", tone=voice.tune_settings(tone), error=None))
    t = asyncio.create_task(_finish_film(rid, kind))
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)
    return get_run(rid) if kind == "run" else store.get_job(rid)


def tune_preview(rid: str, tone: dict, kind: str = "run", seconds: float = 6.0) -> str:
    """The first seconds of the finished film's voice with these settings, to listen to (free)."""
    fin = _target_state(kind, rid) or {}
    vj = store.get_job((fin.get("jobs") or {}).get("voice:main") or "")
    if not vj or vj["status"] != "succeeded":
        raise ValueError("Finish the film with a voiceover first.")
    out = OUTPUTS / f"preview_{vj['id']}_{uuid.uuid4().hex[:6]}.mp3"
    voice.tune(Path(assets.get(vj["inputs"]["result_asset"]["id"])["path"]), out, tone, seconds)
    return f"/files/outputs/{out.name}"


async def _cut_on_beat(run: dict, film: dict, music_job: dict, music_from: float = 0.0) -> tuple[dict, list | None, str | None]:
    """Join the shots again with each cut moved back onto the music's nearest beat (free). Returns the film to
    finish, the shot lengths used and a note; the joined film unchanged when the music has no steady pulse."""
    shots = run["fields"].get("_shots") or []
    jobs = [store.get_job(sh.get("video")) for sh in shots]
    if not jobs or any(j is None for j in jobs):
        return film, None, None
    mpath = Path(assets.get(music_job["inputs"]["result_asset"]["id"])["path"])
    bt, bpm = await asyncio.to_thread(beats.beats, mpath)
    bt = [t - music_from for t in bt if t >= music_from]        # the film's music starts this far into the track
    lens = [media.probe(OUTPUTS / j["output_path"]).get("seconds") or 0 for j in jobs]
    if _shot_lengths(run):
        lens = [min(a, b) for a, b in zip(lens, _shot_lengths(run) + [99.0] * len(lens))]
    new = beats.snap_cuts(lens, bt)
    if not bpm or all(abs(a - b) < 0.05 for a, b in zip(lens, new)):
        return film, None, ("The music has no steady beat, so the cuts stay where they were." if not bpm else None)
    fmt = {"Vertical 9:16": "9:16", "Square 1:1": "1:1", "Wide 16:9": "16:9"}.get(run["fields"].get("ratio") or "Vertical 9:16", "9:16")
    ids, lens2, fades = _with_card(run["fields"], [sh["video"] for sh in shots], new, run["fields"].get("_end_card"))
    j = await ACT["sequence"](ids, fmt, FILM_CUT, run["fields"].get("project_code", ""), lengths=lens2, fades=fades)
    cut = sum(a - b for a, b in zip(lens, new))
    return j, new, f"Cuts moved onto the music's beat ({bpm:.0f} BPM): the shots are {cut:.1f} s shorter in all."


def finished_view(fin: dict | None) -> dict | None:
    """What a person sees of a finish: the film, its captions, shapes and language versions."""
    if not fin:
        return None
    u = lambda f: f"/files/outputs/{f}" if f else None
    return {**{k: fin.get(k) for k in ("status", "error", "checks", "level", "script", "tone")},
            "url": u(fin.get("file")), "srt": u(fin.get("srt")),
            "shapes": {k: {**v, "url": u(v["file"])} for k, v in ((fin.get("out") or {}).get("main") or {}).get("shapes", {}).items()},
            "versions": [{"lang": v["lang"], "url": u(v["file"]), "srt": u(v.get("srt")), "checks": v["checks"],
                          "shapes": {k: {**x, "url": u(x["file"])} for k, x in v.get("shapes", {}).items()}}
                         for k, v in (fin.get("out") or {}).items() if k != "main"]}


# ---------------------------------------------------------------- ad batch

BATCH_MAX = 60
BATCH_FORMATS = {"All three": ["feed_1x1", "feed_4x5", "story_9x16"], "Feed 1:1 + Story 9:16": ["feed_1x1", "story_9x16"],
                 "Feed 1:1 only": ["feed_1x1"], "Story 9:16 only": ["story_9x16"]}


def _batch_scenes(f: dict) -> tuple[list[str], list[dict]]:
    """The scenes to use: never one that failed its check, never two near-identical ones."""
    keep, dropped = [], []
    for aid in [a for a in (f.get("scenes") or []) if a][:8]:
        if (review.get(aid) or {}).get("verdict") == "fail":
            dropped.append({"asset": aid, "why": "failed its picture check"})
            continue
        try:
            path = assets.get(aid)["path"]
        except Exception:  # noqa: BLE001
            dropped.append({"asset": aid, "why": "missing"})
            continue
        twin = next((k for k in keep if regions.near_copy(path, assets.get(k)["path"])), None)
        if twin:
            dropped.append({"asset": aid, "why": "almost the same as another scene"})
            continue
        keep.append(aid)
    return keep, dropped


def batch_hooks(f: dict) -> list[str]:
    return [h.strip() for h in _lines(f.get("hooks")) if h.strip()][:10]


def batch_size(f: dict) -> int:
    n_sc = len([a for a in (f.get("scenes") or []) if a][:8]) + (1 if f.get("include_plain") else 0)
    return min(BATCH_MAX, n_sc * len(batch_hooks(f)) * len(BATCH_FORMATS.get(f.get("formats") or "All three", [])))


def build_ad_batch(run: dict) -> dict:
    """Every scene x headline x format; only ads that pass every check go out, the rest are held with reasons. Local."""
    f = run["fields"]
    brand, logo = ACT["brand"](f.get("brand_kit"))
    st = _style(brand, logo)
    product = Path(assets.get(f["product_photo"])["path"])
    hooks = batch_hooks(f)
    if not hooks:
        raise ValueError("Write at least one headline.")
    scenes, dropped = _batch_scenes(f)
    plan = [(aid, i) for i, aid in enumerate(scenes)] + ([(None, len(scenes))] if f.get("include_plain") else [])
    if not plan:
        raise ValueError("Pick at least one scene, or turn on the product on your brand colour.")
    fmts = BATCH_FORMATS.get(f.get("formats") or "All three", BATCH_FORMATS["All three"])
    boxes = f.get("_boxes") or {}
    sub, offer = (f.get("ad_sub") or "").strip(), (f.get("ad_offer") or "").strip()
    cta = _batch_cta(f, " ".join(hooks) + " " + sub)
    base_words = _checks([sub, offer], f)
    guide = social.guide(brand)
    run["outputs"] = [o for o in run["outputs"] if not (o.get("slot") or "").startswith("ad_")]
    held, n, tight = [], 0, []
    for aid, si in plan:
        scene = Path(assets.get(aid)["path"]) if aid else None
        box = tuple(boxes[aid]) if aid and boxes.get(aid) else None
        for hi, hook in enumerate(hooks):
            words = _checks([hook], f) + [c for c in base_words]
            if len(hook.split()) > 9:
                words.append({"level": "warn", "text": "The headline is long for an ad; 3 to 7 words read at a glance."})
            for fmt in fmts:
                if n >= BATCH_MAX:
                    break
                n += 1
                slot = f"ad_{n:02d}"
                info = {}
                img, checks = social.compose(fmt, scene, product, st, hook, sub, cta, offer, box,
                                             adj=(f.get("_layout_batch") or {}).get(slot), info=info)
                checks = checks + social.guide_checks(guide, [hook, sub, cta, offer], st, info)
                if box and any(c["text"].startswith("Layout: the whole photo") for c in checks) and si + 1 not in tight:
                    tight.append(si + 1)
                allc = checks + [c for c in words if c.get("level") != "ok"]
                reasons = [c["text"] for c in allc if c.get("level") in ("warn", "block")]
                label = f"{'Scene ' + str(si + 1) if aid else 'Brand colour'} · Hook {hi + 1} · {social.FORMATS[fmt]['label']}"
                meta = {"scene": aid, "scene_n": si + 1, "hook_n": hi + 1, "hook": hook, "format": fmt,
                        "ad_name": perf.ad_name(f.get("project_code", ""), run["id"], si + 1, hi + 1, fmt),
                        "guide_in": _guide_in([hook, sub, cta, offer], info)}
                if reasons:
                    fd, tmp = tempfile.mkstemp(suffix=".jpg")
                    os.close(fd)
                    img.save(tmp, quality=90)
                    a = assets.register(Path(tmp), origin=f"run:{run['id']}")
                    held.append({"slot": slot, "label": label, "asset": a["id"], "url": a["url"], "reasons": reasons, **meta})
                else:
                    e = _store_social(run, slot, label, img, allc)
                    e.update(meta)
    f["_held"] = held
    f["_dropped_scenes"] = dropped
    f["_tight"] = tight
    run["outputs"] = sorted(run["outputs"], key=lambda o: o.get("slot") or "")
    _save(run)
    return {"made": n, "passed": n - len(held), "held": len(held), "dropped": dropped, "tight": tight}


async def run_ad_batch(ctx: Ctx, f: dict) -> None:
    s = ctx.step("Check the scenes")
    scenes, dropped = _batch_scenes(f)
    ctx.done(s, f"{len(scenes)} scene(s)" + (": " + "; ".join(f"one {d['why']}" for d in dropped) + " (left out)" if dropped else ""))
    for a in scenes:            # free local match first; never over a person's mark
        if not review.marked_box(a):
            await asyncio.to_thread(auto_mark, a, f["product_photo"], f["product_name"].strip(), False)
    f["_boxes"] = {a: list(b) for a in scenes if (b := review.marked_box(a))}
    todo = [a for a in scenes if a not in f["_boxes"]]
    if todo and review.available():
        s = ctx.step(f"Find the product in {len(todo)} scene(s) (Claude, about ${len(todo) * review.USD_PER_LOCATE:.2f})")
        product = Path(assets.get(f["product_photo"])["path"])
        for aid in todo:
            b = await asyncio.to_thread(review.locate, Path(assets.get(aid)["path"]), product, f["product_name"].strip())
            if b:
                f["_boxes"][aid] = b
        ctx.done(s, f"Found it in {len(f['_boxes'])} of {len(scenes)}.")
    unknown = [i + 1 for i, a in enumerate(scenes) if a not in f["_boxes"]]
    if unknown:
        s = ctx.step("Product position")
        ctx.done(s, "Scene " + ", ".join(map(str, unknown)) + ": product not marked, so the whole photo is shown above the words. "
                 "Mark the product on a scene to let its photo fill the frame.")
    ctx.save()
    s = ctx.step("Lay out and check every ad")
    r = await asyncio.to_thread(build_ad_batch, ctx.run)
    ctx.done(s, f"{r['passed']} of {r['made']} passed every check" + (f"; {r['held']} held back with reasons" if r["held"] else ""))
    if r["tight"]:
        s = ctx.step("Full-frame ads")
        ctx.done(s, "Scene " + ", ".join(map(str, r["tight"])) + ": the product fills too much of the photo to fill the frame "
                 "without cutting it or covering it with words, so the whole photo is shown above the words. For full-frame "
                 "ads use a wider or taller shot with calm space above or below the product.")


def _batch_ad(run: dict, slot: str) -> dict:
    o = next((x for x in run["outputs"] if x.get("slot") == slot), None) or \
        next((x for x in run["fields"].get("_held") or [] if x["slot"] == slot), None)
    if not o or not o.get("format"):
        raise ValueError("No such ad.")
    return o


def _batch_cta(f: dict, text: str) -> str:
    """The button text: as written, else "Shop now" in the ad's language (a Korean ad had an English button)."""
    return f.get("ad_cta") or translate.DEFAULT_CTA.get(voice.lang_of(text), "Shop now")


def _batch_render(run: dict, meta: dict, adj: dict | None):
    """One batch ad again, from its scene, headline and size, with a hand layout. Returns (image, checks, reasons)."""
    f = run["fields"]
    brand, logo = ACT["brand"](f.get("brand_kit"))
    st = _style(brand, logo)
    product = Path(assets.get(f["product_photo"])["path"])
    aid = meta.get("scene")
    scene = Path(assets.get(aid)["path"]) if aid else None
    box = tuple((f.get("_boxes") or {}).get(aid) or ()) or None if aid else None
    sub, offer = (f.get("ad_sub") or "").strip(), (f.get("ad_offer") or "").strip()
    cta = _batch_cta(f, meta["hook"] + " " + sub)
    img, checks = social.compose(meta["format"], scene, product, st, meta["hook"], sub, cta, offer, box, adj=adj, info=meta.setdefault("_info", {}))
    checks = checks + social.guide_checks(social.guide(brand), [meta["hook"], sub, cta, offer], st, meta["_info"])
    meta["guide_in"] = _guide_in([meta["hook"], sub, cta, offer], meta["_info"])
    words = _checks([meta["hook"]], f) + _checks([sub, offer], f)
    allc = checks + [c for c in words if c.get("level") != "ok"]
    return img, allc, [c["text"] for c in allc if c.get("level") in ("warn", "block")]


def batch_preview(rid: str, slot: str, adj: dict | None) -> dict:
    """One batch ad with these hand changes, not saved. Local, free."""
    import base64, io
    run = get_run(rid)
    meta = dict(_batch_ad(run, slot))
    img, checks, _ = _batch_render(run, meta, adj)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return {"image": "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode(), "info": meta["_info"],
            "checks": checks, "adj": social.clean_adj(adj)}


def batch_layout(rid: str, slot: str, adj: dict | None, all_sizes: bool = False) -> dict:
    """Keep a hand layout for one batch ad (or the same scene and headline in every size) and make it again. An ad that
    now passes every check goes into the set; one that doesn't waits under Held back with its reasons. Free."""
    with _run_lock(rid):
        run = get_run(rid)
        f = run["fields"]
        me = _batch_ad(run, slot)
        hand = f.setdefault("_layout_batch", {})
        adj = social.clean_adj(adj) if adj else {}
        sib = [x for x in run["outputs"] + (f.get("_held") or []) if x.get("scene") == me.get("scene") and x.get("hook_n") == me.get("hook_n")] \
            if all_sizes else [me]
        keys = ("scene", "scene_n", "hook_n", "hook", "format", "ad_name")
        for o in sib:
            a = social.map_adj(adj, me["format"], o["format"]) if adj else {}
            if a:
                hand[o["slot"]] = a
            else:
                hand.pop(o["slot"], None)
            meta = {k: o.get(k) for k in keys}
            m = dict(meta)
            img, allc, reasons = _batch_render(run, m, a or None)
            meta["guide_in"] = m.get("guide_in")
            run["outputs"] = [x for x in run["outputs"] if x.get("slot") != o["slot"]]
            f["_held"] = [x for x in f.get("_held") or [] if x["slot"] != o["slot"]]
            if reasons:
                fd, tmp = tempfile.mkstemp(suffix=".jpg")
                os.close(fd)
                img.save(tmp, quality=90)
                ra = assets.register(Path(tmp), origin=f"run:{run['id']}")
                f["_held"].append({"slot": o["slot"], "label": o["label"], "asset": ra["id"], "url": ra["url"], "reasons": reasons, **meta})
            else:
                e = _store_social(run, o["slot"], o["label"], img, allc)
                e.update(meta)
        run["outputs"] = sorted(run["outputs"], key=lambda o: o.get("slot") or "")
        _save(run)
        return get_run(rid)


def ad_batch_use(rid: str, slot: str) -> dict:
    """Put a held-back ad into the set anyway (the person decided). Free."""
    with _run_lock(rid):
        run = get_run(rid)
        held = run["fields"].get("_held") or []
        h = next((x for x in held if x["slot"] == slot), None)
        if not h:
            raise ValueError("That ad isn't held back.")
        run["fields"]["_held"] = [x for x in held if x["slot"] != slot]
        run["outputs"].append({"label": h["label"], "url": h["url"], "job": None, "slot": slot, "asset": h["asset"],
                               "checks": [{"level": "warn", "text": "Used although: " + r} for r in h["reasons"]],
                               **{k: h.get(k) for k in ("scene", "scene_n", "hook_n", "hook", "format", "ad_name")}})
        run["outputs"] = sorted(run["outputs"], key=lambda o: o.get("slot") or "")
        _save(run)
    return get_run(rid)


def ad_batch_hold(rid: str, slot: str, why: str = "") -> dict:
    """Take an ad out of the set; it waits under Held back. Free."""
    with _run_lock(rid):
        run = get_run(rid)
        o = next((x for x in run["outputs"] if x.get("slot") == slot), None)
        if not o:
            raise ValueError("No such ad.")
        run["outputs"] = [x for x in run["outputs"] if x.get("slot") != slot]
        run["fields"].setdefault("_held", []).append({"slot": slot, "label": o["label"], "asset": o["asset"], "url": o["url"],
                                                      "reasons": [why or "Taken out by hand"],
                                                      **{k: o.get(k) for k in ("scene", "scene_n", "hook_n", "hook", "format", "ad_name")}})
        _save(run)
    return get_run(rid)


def batch_file(o: dict) -> str:
    """The file name of a batch ad in the ZIP: its ad name, so the platform report can be matched back."""
    return f"{o.get('ad_name') or o['slot']}.jpg"


def import_results(rid: str, text: str) -> dict:
    """Read an ad report (CSV from Meta, Google or TikTok), match it to this batch's ads and compare. Free."""
    rows, notes = perf.parse(text)
    with _run_lock(rid):
        run = get_run(rid)
        if run["recipe"] != "ad_batch":
            raise ValueError("Results go on an ad batch.")
        ads = [o for o in run["outputs"] if (o.get("slot") or "").startswith("ad_")]
        got, unmatched = perf.match(rows, rid, ads)
        if not got:
            raise ValueError("None of the rows match this batch. Name each ad (or its image) with the ad name from "
                             "ads.csv, e.g. " + (ads[0].get("ad_name") or "") + ".")
        run["fields"]["_perf"] = {"results": got, "rows": len(rows), "matched": len(got), "unmatched": unmatched[:20],
                                  "notes": notes}
        _save(run)
    return get_run(rid)


def perf_view(run: dict) -> dict | None:
    p = (run.get("fields") or {}).get("_perf")
    if not p:
        return None
    ads = [o for o in run["outputs"] if (o.get("slot") or "").startswith("ad_")]
    a = perf.analyse(p["results"], ads)
    return {**{k: p[k] for k in ("rows", "matched", "unmatched", "notes")}, **a, "next": perf.next_batch(a, run["fields"])}


def cell(v):
    """A spreadsheet cell that can't run as a formula: text starting = + - @ (or a tab) is opened by Excel as one, so a
    project code like =HYPERLINK(...) ran when someone opened the export (2026-12-11)."""
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + v
    return v


def ad_batch_manifest(run: dict) -> str:
    """CSV naming every ad in the ZIP: file, scene, headline, format. For ad-manager uploads and reports."""
    import csv
    import io as _io
    buf = _io.StringIO()
    w = csv.writer(buf)
    w.writerow(["file", "ad_name", "scene", "hook", "headline", "format"])
    for o in run["outputs"]:
        if (o.get("slot") or "").startswith("ad_") and o.get("asset"):
            w.writerow([cell(x) for x in (batch_file(o), o.get("ad_name"), o.get("scene_n"), o.get("hook_n"), o.get("hook"),
                                         o.get("format"))])
    return buf.getvalue()


APLUS_ORDER = ["header", "tile1", "tile2", "tile3", "highlight", "copy"]


def build_aplus(run: dict) -> None:
    """(Re)build every A+ image and the copy sheet from the run's fields. Local, free."""
    f = run["fields"]
    brand, logo = ACT["brand"](f.get("brand_kit"))
    st = _style(brand, logo)
    product = Path(assets.get(f["product_photo"])["path"])
    pic = lambda k: Path(assets.get(f[k])["path"]) if f.get(k) else None
    header_src = pic("aplus_header_photo")
    sources = {
        "header": header_src,
        "tile1": pic("aplus_tile1_photo"),
        "tile2": pic("aplus_tile2_photo"),
        "tile3": pic("aplus_tile3_photo"),
        "highlight": pic("aplus_highlight_photo"),
    }
    labels = {"header": "A+ header 970x600", "tile1": "A+ feature 1 (300x300)", "tile2": "A+ feature 2 (300x300)",
              "tile3": "A+ feature 3 (300x300)", "highlight": "A+ highlights image (300x300)"}
    files, all_checks, made = {}, [], {}
    for n, slot in enumerate(APLUS_ORDER[:-1], 1):
        w, h = aplus.SIZES["header" if slot == "header" else "highlight" if slot == "highlight" else "tile"]
        w, h = w * aplus.SCALE, h * aplus.SCALE
        src = sources[slot]
        if src is None and slot == "header":
            raise ValueError("Add a header photo (a wide scene works best).")
        img = aplus.fit(src, w, h) if src else aplus.product_tile(st, product, w, h)
        made[slot] = img
        fd, tmp = tempfile.mkstemp(suffix=".jpg")
        os.close(fd)
        size = aplus.save_jpeg(img, Path(tmp))
        checks = aplus.image_checks(img, size, labels[slot])
        a = assets.register(Path(tmp), origin=f"run:{run['id']}")
        files[slot] = f"{n:02d}_{slot}.jpg"
        run["outputs"] = [o for o in run["outputs"] if o.get("slot") != slot] + [
            {"label": labels[slot], "url": a["url"], "job": None, "slot": slot, "asset": a["id"], "checks": checks}]
        all_checks += [c for c in checks if c["level"] != "ok"]
    # every picture the page will show, with the product photo standing in for empty ones
    shown = {k: f.get(k) or f["product_photo"] for k in ("aplus_header_photo", "aplus_tile1_photo", "aplus_tile2_photo",
                                                          "aplus_tile3_photo", "aplus_highlight_photo")}
    names = {"aplus_header_photo": "header", "aplus_tile1_photo": "feature 1", "aplus_tile2_photo": "feature 2",
             "aplus_tile3_photo": "feature 3", "aplus_highlight_photo": "highlights"}
    by = {}
    for k, aid in shown.items():
        by.setdefault(aid, []).append(names[k])
    for aid, where in by.items():
        if len(where) > 1:
            all_checks.append({"level": "warn", "text": f"The same picture appears in {', '.join(where)}; shoppers see it twice. Use a different photo."})
    bullets = _lines(f.get("aplus_bullets"))
    copy_checks = aplus.copy_checks(f, bullets, lambda texts: products.fact_checks(texts, products.get(f.get("product_card"))))
    fd, tmp = tempfile.mkstemp(suffix=".txt")
    os.close(fd)
    Path(tmp).write_text(aplus.copy_sheet(f, bullets, files))
    a = assets.register(Path(tmp), origin=f"run:{run['id']}")
    run["outputs"] = [o for o in run["outputs"] if o.get("slot") != "copy"] + [
        {"label": "A+ copy sheet (paste into A+ Content Manager)", "url": a["url"], "job": None, "slot": "copy",
         "asset": a["id"], "checks": copy_checks + all_checks}]
    pv = aplus.preview(st, made, f, bullets)
    fd, tmp = tempfile.mkstemp(suffix=".jpg")
    os.close(fd)
    pv.save(tmp, quality=88)
    a = assets.register(Path(tmp), origin=f"run:{run['id']}")
    run["outputs"] = [o for o in run["outputs"] if not o.get("preview")] + [
        {"label": "A+ page preview (how it reads on Amazon; not for upload)", "url": a["url"], "job": None, "preview": True, "asset": a["id"]}]
    rank = {k: i for i, k in enumerate(APLUS_ORDER)}
    run["outputs"] = sorted(run["outputs"], key=lambda o: -1 if o.get("preview") else rank.get(o.get("slot"), 99))
    _save(run)


async def run_amazon_aplus(ctx: Ctx, f: dict) -> None:
    s = ctx.step("Module images (no text in them) and the copy sheet")
    await asyncio.to_thread(build_aplus, ctx.run)
    copy = next(o for o in ctx.run["outputs"] if o.get("slot") == "copy")
    imgs = [c for o in ctx.run["outputs"] if o.get("slot") not in (None, "copy") for c in o["checks"] if c["level"] != "ok"]
    ctx.done(s, _report(copy["checks"] + imgs))
    if any(c["level"] == "block" for c in copy["checks"]):
        ctx.run["error"] = "Amazon would reject some of the copy: see the notes, fix the fields and run again."
        ctx.save()


async def run_lookbook(ctx: Ctx, f: dict) -> None:
    scenes = [x for x in (f.get("scene1"), f.get("scene2"), f.get("scene3"), f.get("scene4")) if x and x.strip()]
    refs = [{"asset": f["subject_photo"], "tag": "subject", "person": f.get("subject_kind") == "person"}]
    s = ctx.step(f"{len(scenes)} scenes with the same subject")
    jobs = []
    for sc in scenes:
        j = await ctx.act["images"](sc, refs=refs, aspect=f.get("aspect") or "4:5", project_code=f.get("project_code", ""), brand=True,
                                    board=f.get("board") or None)
        jobs.append(ctx.add_job(s, j))
    imgs = await ctx.wait([j["id"] for j in jobs])
    ctx.done(s)
    for n, j in enumerate(imgs, 1):
        ctx.output(f"Scene {n}", _url(j), j["id"])
    if f.get("upscale"):
        s = ctx.step("Upscale every scene 2×")
        ups = [ctx.add_job(s, await ctx.act["upscale"](j["id"])) for j in imgs]
        ups = await ctx.wait([u["id"] for u in ups])
        ctx.done(s)
        for n, u in enumerate(ups, 1):
            ctx.output(f"Scene {n} (upscaled)", _url(u), u["id"])


async def run_localise_talk(ctx: Ctx, f: dict) -> None:
    s = ctx.step("Bring in the video")
    clip = await ctx.act["import_video"](f["video"], f.get("project_code", ""))
    ctx.add_job(s, clip)
    ctx.done(s)
    for lang in f.get("langs") or []:
        s = ctx.step(f"Dub into {DUB_LANGS.get(lang, lang)}")
        d = ctx.add_job(s, await ctx.act["dub"](clip["id"], lang))
        (d,) = await ctx.wait([d["id"]])
        ctx.output(f"{DUB_LANGS.get(lang, lang)} dub", _url(d), d["id"])
        ctx.done(s)



def _lines(text: str) -> list[str]:
    return [x.strip(" -•\t") for x in (text or "").splitlines() if x.strip(" -•\t")]


def _features(text: str) -> list[dict]:
    out = []
    for ln in _lines(text):
        t, _, b = ln.partition(":")
        cap = lambda x: x[:1].upper() + x[1:]
        out.append({"title": cap(t.strip()), "body": cap(b.strip())})
    return out


def _size(text: str) -> list[str]:
    """'19 x 12 x 7 cm' -> ['19 cm', '12 cm', '7 cm'] (width, depth, height as written)."""
    unit = (re.search(r"[a-zA-Z\"]+\s*$", text or "") or [""])[0].strip()
    nums = re.findall(r"\d+(?:[.,]\d+)?", text or "")
    return [f"{n} {unit}".strip() for n in nums[:3]]


def _report(lines: list[dict]) -> str:
    mark = {"ok": "OK", "warn": "Check", "block": "Fix", "info": "Note"}
    return " | ".join(f"{mark.get(c['level'], c['level'])}: {c['text']}" for c in lines)


LISTING_LOOK = listing.DEFAULT_LOOK

# One listing = up to five slots. Each slot can be recomposed on its own (text changes, free) and the
# generated scenes behind it can be redone one at a time.
SLOTS = {"main": "Main image", "benefits": "Benefits", "layers": "Inside view", "lifestyle": "Lifestyle",
         "steps": "How to use", "size": "Size"}
SLOT_FIELDS = {
    "main": [],
    "benefits": ["features", "feat_headline", "feat_sub", "feat_footer"],
    "layers": ["layers", "layers_headline", "layers_footer"],
    "lifestyle": ["life_headline", "life_line"],
    "steps": ["steps_headline", "steps_sub", "steps", "steps_closing", "steps_footnote"],
    "size": ["size", "size_headline", "size_note"],
}
SCENE_SLOT = {"life": "lifestyle", "step0": "steps", "step1": "steps", "step2": "steps"}


def _style(brand: dict, logo) -> listing.Style:
    fonts = {}
    for k in ("display", "text"):
        aid = brand.get(f"font_{k}")
        if aid:
            try:
                fonts[k] = assets.get(aid)["path"]
            except Exception:  # noqa: BLE001 - a deleted font falls back to the bundled one
                pass
    return listing.Style(brand, logo, fonts)


def _person_for(key: str | None, f: dict) -> str | None:
    """The person reference to send for this picture. Never the picture being remade itself: given its own
    picture as a reference, the model hands back a near copy (2026-12-08)."""
    pr = f.get("person_ref")
    if not pr or (key and (f.get("_scenes") or {}).get(key) == pr):
        return None
    return pr


def _scene_prompt(key: str, f: dict, brand: dict) -> str:
    name = direction.bare(f["product_name"])         # "It shows the a teal mug" (2026-12-09)
    people = listing.people_prompt(brand) if not f.get("people") else f["people"].strip().rstrip(".") + "."
    card = products.get(f.get("product_card"))
    look = (f.get("look") or brand.get("scene_look") or LISTING_LOOK).strip().rstrip(".") + "."
    exact = "The product exactly as in the reference image: same shape, colour, materials and hardware. No text, no logos, no watermarks."
    person = ("Any hands or arms belong to the same person as in the person reference photo: same skin tone, build, "
              "wristwatch on the same wrist, and the same sleeves or bare arms (no other clothes). Unless the step happens "
              "elsewhere (outdoors, at a car), it is the same room, table and light as in that photo." if _person_for(key, f) else "")
    facts = products.prompt(card, products.refs(card)) if card else ""
    if key == "life":
        head = f"{name} in a calm, well-styled home setting where it would really be used, seen whole."
    else:
        c = _lines(f.get("steps"))[int(key[-1])]
        head = (f"One single photograph, not a collage or split screen, with no captions, labels or any text. It shows "
                f"this step, with only hands in view: {c} If the step is about the {direction.bare(name)}, it is exactly the product in "
                f"the reference. If the step is about something else (a car door, a phone), show that thing and leave the "
                f"product out. Natural light.")
    # (priority, text): 0 never dropped; higher numbers go first when the prompt is too long
    return _fit_prompt([(0, head), (3, look), (2, people), (0, exact), (1, lessons.guards(f.get("product_card"), text=_about(f))),
                        (0, person), (0, facts)])


PROMPT_MAX = 2900     # Runway's limit is 3000 characters; keep a margin


def _fit_prompt(parts: list[tuple[int, str]]) -> str:
    """Join prompt parts in order; when too long, drop the lowest-priority parts first (higher number = drop
    sooner) so the step, the product facts and the person never get cut."""
    keep = [p for p in parts if p[1]]
    while len(" ".join(t for _, t in keep)) > PROMPT_MAX and any(pr > 0 for pr, _ in keep):
        worst = max(range(len(keep)), key=lambda i: keep[i][0])
        pr, text = keep[worst]
        cut = text.rstrip().rfind(". ", 0, len(text.rstrip()) - 1)
        if cut > 0 and ": " in text[:cut]:
            # a list of sentences (the lessons) loses its last one first, not all at once: a full card dropped every
            # lesson, the hard-won product ones included (2026-12-09)
            keep[worst] = (pr, text[:cut + 1])
        else:
            keep.pop(worst)
    return " ".join(t for _, t in keep)[:PROMPT_MAX]


def _scene_refs(f: dict, key: str | None = None) -> list[dict]:
    """The product photo plus the product card's part close-ups."""
    card = products.get(f.get("product_card"))
    refs = [{"asset": f["product_photo"], "tag": "product", "person": False}] + \
        [{"asset": r["asset"], "tag": r["tag"], "person": False} for r in products.refs(card)]
    pr = _person_for(key, f)
    if pr:     # the same person in every scene of a set: hands, skin, watch, sleeves
        refs.append({"asset": pr, "tag": "person", "person": True})
    return refs


def _checks(texts: list[str], f: dict) -> list[dict]:
    return listing.text_checks(texts) + products.fact_checks(texts, products.get(f.get("product_card")))


def _slot_texts(slot: str, f: dict) -> list[str]:
    if slot == "benefits":
        return [f.get("feat_headline", ""), f.get("feat_sub", ""), f.get("feat_footer", "")] + \
               [x["title"] + " " + x["body"] for x in _features(f.get("features"))]
    if slot == "layers":
        return [f.get("layers_headline", ""), f.get("layers_footer", "")] + \
               [x["title"] + " " + x["body"] for x in _features(f.get("layers"))]
    if slot == "lifestyle":
        return [f.get("life_headline", ""), f.get("life_line", "")]
    if slot == "steps":
        return [f.get("steps_headline", ""), f.get("steps_sub", ""), f.get("steps_closing", "")] + _lines(f.get("steps"))
    return []


def compose(slot: str, f: dict, scenes: dict, st: listing.Style):
    """Build one slot's image. Returns (PIL image, checks). Raises ValueError when it can't."""
    name = f["product_name"].strip()
    photo = assets.get(f["product_photo"])
    checks = _checks(_slot_texts(slot, f), f)
    if slot == "main":
        img, notes = listing.main_image(Path(photo["path"]))
        return img, listing.main_checks(img, notes, bool((photo.get("origin") or "").startswith("job_")))
    if slot == "benefits":
        feats = _features(f.get("features"))
        if not feats:
            raise ValueError("Add at least one benefit.")
        img = listing.features(Path(photo["path"]), st, f.get("feat_headline") or name, f.get("feat_sub", ""),
                               feats, f.get("feat_footer", ""))
        if len(feats) > 3:
            checks.append({"level": "warn", "text": f"{len(feats)} benefits: three read better on a phone; move the rest to the bullet points."})
        return img, checks + listing.phone_check(st)
    if slot == "layers":
        items = _features(f.get("layers"))
        if len(items) < 2:
            raise ValueError("List at least two layers, outside first.")
        img = listing.layers(st, f.get("layers_headline") or "What's inside", "", items, f.get("layers_footer", ""))
        chk = [] if any(listing.layer_kind(x["title"]) == "mesh" for x in items) else \
            [{"level": "info", "text": "No layer reads as shielding (shield, signal, Faraday, lining...), so no signal is drawn."}]
        return img, checks + chk + listing.phone_check(st)
    if slot == "lifestyle":
        if not scenes.get("life"):
            raise ValueError("No lifestyle picture yet: add one or generate a scene.")
        img = listing.lifestyle(Path(assets.get(scenes["life"])["path"]), st, f.get("life_headline") or name,
                                f.get("life_line", ""))
        return img, checks + listing.phone_check(st)
    if slot == "steps":
        caps = _lines(f.get("steps"))[:3]
        pics = [scenes.get(f"step{i}") for i in range(len(caps))]
        if not caps or not all(pics):
            raise ValueError("Each step needs a picture: add photos or generate the scenes.")
        img = listing.steps([Path(assets.get(a)["path"]) for a in pics], st, f.get("steps_headline") or "How it works",
                            f.get("steps_sub", ""), caps, f.get("steps_closing", ""), f.get("steps_footnote", ""))
        return img, checks + listing.phone_check(st)
    if slot == "size":
        size = _size(f.get("size", ""))
        if len(size) < 2:
            raise ValueError("Write the size as W x D x H, e.g. 19 x 12 x 7 cm.")
        src = assets.get(f.get("size_photo") or f["product_photo"])
        img = listing.dimensions(Path(src["path"]), st, size[0], size[2] if len(size) > 2 else size[1],
                                 size[1] if len(size) > 2 else "", f.get("size_headline", ""), f.get("size_note", ""))
        return img, checks + [{"level": "info", "text": "Width, height and depth are read in the order written: W x D x H."}]
    raise ValueError("Unknown slot.")


def _store_slot(run: dict, slot: str, img, checks: list[dict], save: bool = True) -> dict:
    """Save the image as an asset and put it in the run's outputs, replacing that slot's previous image."""
    fd, tmp = tempfile.mkstemp(suffix=".jpg")
    os.close(fd)
    img.save(tmp, quality=93, subsampling=0)
    a = assets.register(Path(tmp), origin=f"run:{run['id']}")
    entry = {"label": SLOTS[slot], "url": a["url"], "job": None, "slot": slot, "asset": a["id"], "checks": checks}
    outs = [o for o in run["outputs"] if o.get("slot") != slot]
    outs.append(entry)
    order = run["fields"].setdefault("_order", [])
    if slot not in order:
        order.append(slot)
    run["outputs"] = sorted(outs, key=lambda o: order.index(o["slot"]) if o.get("slot") in order else 99)
    for n, o in enumerate(run["outputs"], 1):
        if o.get("slot"):
            o["label"] = f"{n} {SLOTS[o['slot']]}"
    if save:
        _save(run)
    return entry


async def run_amazon_listing(ctx: Ctx, f: dict) -> None:
    project = f.get("project_code", "")
    brand, logo = ctx.act["brand"](f.get("brand_kit"))
    st = _style(brand, logo)
    on = lambda k: f.get(k, True) is not False
    want = ["main"] + [k for k, t in (("benefits", "make_benefits"), ("layers", "make_layers"), ("lifestyle", "make_lifestyle"),
                                      ("steps", "make_steps"), ("size", "make_size")) if on(t)]
    caps = _lines(f.get("steps"))[:3] if "steps" in want else []

    s = ctx.step("Check the wording")
    words = _checks(sum((_slot_texts(k, f) for k in want), []), f)
    ctx.done(s, _report(words) if words else "No risky claims found.")

    scenes = {"life": f.get("lifestyle_photo") if "lifestyle" in want else None}
    for i in range(3):
        scenes[f"step{i}"] = f.get(f"step{i + 1}_photo")
    f["_scenes"] = scenes
    if f.get("generate_scenes"):
        keys = (["life"] if "lifestyle" in want and not scenes["life"] else []) + \
               [f"step{i}" for i in range(len(caps)) if not scenes[f"step{i}"]]
        if keys:
            s = ctx.step(f"{len(keys)} scene(s) with the product as reference")
            jobs = [ctx.add_job(s, await ctx.act["images"](_scene_prompt(k, f, brand), refs=_scene_refs(f, k), aspect="1:1",
                                                            project_code=project, board=f.get("board") or None))
                    for k in keys]
            done = await ctx.wait([j["id"] for j in jobs])
            for k, j in zip(keys, done):
                scenes[k] = j["inputs"]["result_asset"]["id"]
                metrics.log("made", rid=ctx.run["id"], key=k, asset=scenes[k], credits=metrics.job_credits(j["id"]),
                            source="run", used=True)
            ctx.save()
            ctx.done(s)

    titles = {"main": "Main image: product on pure white", "benefits": "Benefits image", "layers": "Inside view (layers)", "lifestyle": "Lifestyle image",
              "steps": "How-to steps image", "size": "Size image"}
    # a section that is switched on but has nothing written is not made; one line says which, instead of the
    # benefits image alone reporting "Fix: add at least one benefit" while the others were skipped silently
    empty = {"benefits": not _features(f.get("features")), "lifestyle": not scenes["life"],
             "steps": not (caps and all(scenes[f"step{i}"] for i in range(len(caps)))),
             "size": not f.get("size"), "layers": not f.get("layers")}
    skipped = [titles[k] for k in want if empty.get(k)]
    for slot in want:
        if empty.get(slot):
            continue
        s = ctx.step(titles[slot])
        try:
            img, checks = await asyncio.to_thread(compose, slot, f, scenes, st)
            _store_slot(ctx.run, slot, img, checks, save=False)
            ctx.save()
            ctx.done(s, _report(checks) if checks else "")
        except ValueError as e:
            ctx.done(s, f"Fix: {e}")
    if skipped:
        ctx.done(ctx.step("Not made: nothing written for them"), ", ".join(skipped))


# ---------------------------------------------------------------- YouTube edit (local, free)

YT_CUTS_MAX = 600
YT_CAPTION_STYLES = {"Clean: white with an outline": "clean", "Word by word: the word being said lights up": "words",
                     "Brand box: text on your brand colour": "box"}
YT_LANGS = {"Detect it": None, "Korean": "ko", "English": "en", "Japanese": "ja", "Chinese": "zh", "Spanish": "es",
            "French": "fr", "German": "de"}


def _clock(text) -> float | None:
    """'1:05', '65' or '1:02:03' as seconds; None when empty or unreadable."""
    t = str(text or "").strip()
    if not t:
        return None
    try:
        n = [float(x) for x in t.split(":")]
    except ValueError:
        return None
    return sum(v * 60 ** i for i, v in enumerate(reversed(n)))


YT_FACES = {"Don't hide faces": None, "Hide everyone except the main speaker": "others", "Hide every face": "all"}
YT_FACE_STRENGTH = {"Strong (recommended)": "strong", "Medium": "normal", "Light (outline may stay recognisable)": "light"}


async def run_youtube_edit(ctx: Ctx, f: dict) -> None:
    on = lambda k, d=True: bool(f.get(k, d))
    src = Path(assets.get(f["video"])["path"])
    rid = ctx.run["id"]
    d = OUTPUTS / "yt" / rid
    d.mkdir(parents=True, exist_ok=True)
    url = lambda p: f"/files/outputs/yt/{rid}/{p.name}"
    total = youtube.seconds(src)
    if total <= 0:
        raise ValueError("Couldn't read the video's length: is it a video file?")
    cur, parts = src, [(0.0, total)]
    lang = YT_LANGS.get(f.get("cap_lang") or "Detect it")
    listen = youtube.can_transcribe()

    # the speech is recognised once, on the recording as it came: filler words are found in it, and the captions
    # are the same words moved onto the cut video (recognising the cut video again took as long a second time)
    said, hot = None, []
    if (on("captions") or on("fillers")) and listen:
        s = ctx.step("Recognise the speech (on this computer)")
        brand0, _ = ctx.act["brand"](f.get("brand_kit"))
        hot = [config.BRAND.get("name"), config.BRAND.get("name_ko"), brand0.get("name")]
        hot += [ln.split("=")[0] for ln in (brand0.get("pronunciations") or "").splitlines() if ln.strip()]
        hot += brand0.get("words") or []                 # learned from corrected captions
        hot += re.split(r"[,\n]", f.get("hotwords") or "")
        said = await asyncio.to_thread(youtube.transcribe, src, lang, None, hot)
        ctx.done(s, f"{sum(len(x.get('words') or []) for x in said)} words." if said else "No speech found.")

    cuts, notes = [], []
    if on("cut_silence"):
        gap = youtube.GAPS.get(f.get("gap") or "", 0.7)
        quiet = await asyncio.to_thread(youtube.silences, src, gap)
        cuts += quiet
        notes.append(f"{len(quiet)} silence(s) of {gap} s or longer" if quiet else f"no silences of {gap} s or longer")
    if on("fillers"):
        if not listen:
            notes.append("filler words not found: speech recognition isn't installed")
        else:
            fl = youtube.fillers(said or [])
            cuts += fl
            notes.append(f"{len(fl)} filler word(s)" if fl else "no filler words")
    if on("cut_silence") or on("fillers"):
        s = ctx.step("Cut the silences and filler words")
        kept = youtube.keep(total, cuts)
        if kept == [(0.0, round(total, 3))]:
            ctx.done(s, "Nothing to cut: " + "; ".join(notes) + ".")
        else:
            out = d / "cut.mp4"
            await asyncio.to_thread(youtube.cut, src, kept, out, on("zoom_cuts", False))
            cur, parts = out, kept
            new = youtube.seconds(out)
            ctx.done(s, f"{total - new:.1f} s cut ({'; '.join(notes)}): {youtube.stamp(total)} → {youtube.stamp(new)}."
                     + (" Every other stretch is framed closer, so the jump cuts read as edits." if on("zoom_cuts", False) else ""))

    if on("level"):
        s = ctx.step("Level the sound for YouTube")
        out = d / "level.mp4"
        try:
            lv = await asyncio.to_thread(voice.normalise, cur, out)
            cur = out
            ctx.done(s, voice.loudness_check(lv)["text"])
        except (RuntimeError, subprocess.CalledProcessError) as e:
            ctx.done(s, f"Not levelled: {e}")

    hide = YT_FACES.get(f.get("faces") or "")
    if hide:
        s = ctx.step("Hide faces (on this computer)")
        out = d / "faces.mp4"
        style = "mosaic" if (f.get("face_style") or "").startswith("Mosaic") else "blur"
        strength = YT_FACE_STRENGTH.get(f.get("face_strength") or "", "strong")
        try:
            info = await asyncio.to_thread(mosaic.hide, cur, out, hide, style, strength)
            cur = out
            ctx.done(s, f"{info['hidden']} of {info['people']} face(s) hidden"
                     + (" (the main person kept)" if info["kept_main"] else "") + ". " + info["note"])
        except ValueError as e:
            ctx.done(s, str(e))

    final = d / "edited.mp4"
    shutil.copyfile(cur, final)
    ctx.output("Edited video", url(final))
    length = youtube.seconds(final)

    segs = youtube.remap(said, parts) if said else None
    if on("captions"):
        s = ctx.step("Captions")
        if not listen:
            ctx.done(s, "Speech recognition isn't installed on this computer. Run: pip install -r requirements-youtube.txt, "
                        "then run the template again (free; the model downloads once).")
        else:
            lines = youtube.caption_lines(segs or [])
            srt = d / "captions.srt"
            srt.write_text(voice.srt(lines), encoding="utf-8")
            ctx.output("Captions (SRT: upload in YouTube Studio > Subtitles)", url(srt))
            note = f"{len(lines)} captions."
            if lines and on("burn", False):
                text = " ".join(t for _, _, t in lines)
                font, why = voice.caption_font(text, Path(finishing.font_path()), lang)
                meta = media.probe(final)
                burned = d / "edited_captions.mp4"
                if font and await asyncio.to_thread(voice.burn, final, lines, burned, (meta["width"], meta["height"]), font):
                    ctx.output("Edited video with captions burned in", url(burned))
                else:
                    note += " " + (why or "This computer's ffmpeg can't draw captions; upload the SRT instead.")
            ctx.done(s, note if lines else "No speech found.")

    if on("chapters"):
        s = ctx.step("Chapters for the description")
        cuts = []
        if length <= YT_CUTS_MAX:      # picture cuts read every frame: kept for shorter videos
            try:
                a = await asyncio.to_thread(structure_analyse, final)
                cuts = [sh["start"] for sh in a.get("shots", [])[1:]]
            except Exception:  # noqa: BLE001 - chapters still come from speech or evenly
                cuts = []
        ch = youtube.chapters(length, cuts, segs)
        if not ch:
            ctx.done(s, "Too short for chapters: YouTube needs at least three of 10 s or more.")
        else:
            txt = d / "chapters.txt"
            txt.write_text(youtube.chapter_text(ch) + "\n", encoding="utf-8")
            ctx.output("Chapters (paste into the description)", url(txt))
            ctx.done(s, youtube.chapter_text(ch).replace("\n", " | ")
                     + ("" if segs else " (titles are placeholders: rename them; with captions on they come from the speech)"))

    if on("thumbnails"):
        s = ctx.step("Thumbnail candidates")
        title = (f.get("thumb_title") or "").strip()
        font = voice.caption_font(title, Path(finishing.font_path()))[0] if title else None
        brand, _ = ctx.act["brand"](f.get("brand_kit"))
        frames = await asyncio.to_thread(youtube.thumb_frames, final, 3, True)
        for i, (t, fr, face) in enumerate(frames, 1):
            out = d / f"thumbnail_{i}.jpg"
            await asyncio.to_thread(youtube.thumbnail, fr, title, out, str(font) if font else None,
                                    brand.get("accent") or "#ffd400", face)
            ctx.output(f"Thumbnail {i} (frame at {youtube.stamp(t)})", url(out))
        ctx.done(s, f"{len(frames)} frames picked for sharpness, light and colour" + (f", titled \"{title}\"." if title else "."))

    fit = "fill" if (f.get("short_fit") or "").startswith("Whole") else "crop"
    secs = float(f.get("short_length") or 30)
    brand, _ = ctx.act["brand"](f.get("brand_kit"))
    clips = []                                  # every vertical clip made, for the post text
    # what the captions can be corrected and the clips made again from, without recognising or cutting again
    f["_yt"] = {"segs": segs or [], "lang": lang, "fit": fit, "style": YT_CAPTION_STYLES.get(f.get("caption_style") or "", "clean"),
                "social": on("social_captions"), "insta": on("insta"), "burn": on("burn", False), "clips": [], "faces": {}}
    yc = YtClips(f, d, brand)

    async def framed(at: float, length: float, out: Path, size: tuple[int, int], name: str) -> float:
        return await yc.frame(segs, at, length, out, size, name)

    async def make_short(at: float, length: float, name: str, label: str, first: str = "", sentence: str = "") -> float:
        out = d / f"{name}.mp4"
        got = await framed(at, length, out, youtube.SHORT, name)
        ctx.output(f"{label} · Shorts, TikTok, Reels 9:16", url(out))
        if on("insta"):
            feed = d / f"{name}_feed.mp4"
            await framed(at, got, feed, youtube.FEED, f"{name}_feed")
            ctx.output(f"{label} · Instagram feed 4:5", url(feed))
            fr = await asyncio.to_thread(youtube.best_frame, final, at, at + got)
            cover_face = (await asyncio.to_thread(faces.detect, fr) or [None])[0] if fr is not None else None
            if fr is not None:
                cv = d / f"{name}_cover.jpg"
                title = (f.get("thumb_title") or "").strip() or first
                font = voice.caption_font(title, Path(finishing.font_path()), lang)[0] if title else None
                await asyncio.to_thread(youtube.cover, fr, title, cv, str(font) if font else None,
                                        brand.get("accent") or "#ffd400", cover_face[:4] if cover_face else None)
                ctx.output(f"{label} · Reels cover", url(cv))
        clips.append({"start": at, "end": at + got, "first": first, "sentence": sentence or first})
        f["_yt"]["clips"].append({"name": name, "at": at, "length": got})
        ctx.save()
        return got

    start = _clock(f.get("short_start"))
    if start is not None:
        s = ctx.step("Short (9:16)")
        at = youtube.map_time(start, parts)               # the time in the original, found in the edited video
        first = next((t for a, b, t in youtube.caption_lines(segs or []) if a >= at - 0.05), "").replace("\n", " ")
        got = await make_short(at, secs, "short", "Your clip", first)
        ctx.done(s, f"{got:.0f} s from {youtube.stamp(start)} of the original.")

    if on("suggest_shorts"):
        s = ctx.step("Shorts from the best moments")
        picks = await asyncio.to_thread(youtube.highlights, final, segs, secs)
        if not picks:
            ctx.done(s, f"The video is too short to pick {secs:.0f} s moments from.")
        else:
            for k, h in enumerate(picks, 1):
                got = await make_short(h["start"], h["end"] - h["start"], f"short_best_{k}",
                                       f"Best moment {k} ({youtube.stamp(h['start'])}–{youtube.stamp(h['start'] + h['end'] - h['start'])})",
                                       h["first"], h.get("sentence", ""))
            ctx.done(s, " | ".join(f"{youtube.stamp(h['start'])}: {', '.join(h['why'])}" + (f" · “{h['first']}”" if h["first"] else "")
                                   for h in picks))

    if clips and on("post_text"):
        s = ctx.step("Post text for TikTok and Instagram")
        tags = youtube.keywords(said, names=[t for t in (hot if said else []) if t])
        txt = d / "post_text.txt"
        txt.write_text(youtube.post_text(clips, tags), encoding="utf-8")
        ctx.output("Post text (caption and hashtags for each clip)", url(txt))
        ctx.done(s, (" ".join("#" + t for t in tags) + " — edit before posting.") if tags else
                 "A caption for each clip; no word came up often enough for hashtags.")


class YtClips:
    """Vertical clips of a YouTube edit: cut, framed on the face and captioned in the brand's look, in one encode.
    Used when the edit is made and again when its captions are corrected."""

    def __init__(self, f: dict, d: Path, brand: dict):
        self.y, self.d, self.brand = f["_yt"], d, brand
        self.final = d / "edited.mp4"
        meta = media.probe(self.final)
        self.src = (meta.get("width") or 1920, meta.get("height") or 1080)
        self.length = youtube.seconds(self.final)
        self.font = Path(finishing.font_path())          # the brand kit's text font when it has one
        if brand.get("font_text"):
            try:
                self.font = Path(assets.get(brand["font_text"])["path"])
            except Exception:  # noqa: BLE001 - a deleted font falls back to the studio's
                pass

    async def face(self, at: float, length: float):
        key = f"{at:.2f}"
        if key not in self.y["faces"]:
            self.y["faces"][key] = await asyncio.to_thread(faces.in_video, self.final, at, at + length)
        return self.y["faces"][key]

    def captions(self, segs, at: float, length: float, size: tuple[int, int], name: str, avoid=None) -> str | None:
        """The filter drawing this clip's captions in the brand's font and colours, kept clear of TikTok's and
        Reels' own buttons and of the face; word by word when the style asks and the words have times."""
        if not (segs and self.y["social"]):
            return None
        style = self.y["style"]
        groups = youtube.word_groups(segs, at, length) if style == "words" else []
        if groups:
            cs, text = groups, " ".join(w for _, _, ws in groups for _, _, w in ws)
        else:
            cs = [(max(0.0, a - at), b - at, t) for a, b, t in youtube.caption_lines(segs, width=22) if b > at and a < at + length]
            text = " ".join(t for _, _, t in cs)
        font = voice.caption_font(text, self.font, self.y["lang"])[0]
        if not (cs and font):
            return None
        return voice.caption_filter(cs, self.d / f"{name}.ass", size, font, box=self.brand.get("primary") or "#000000",
                                    safe=youtube.SAFE_VERTICAL, style=style if (style != "words" or groups) else "clean",
                                    accent=self.brand.get("accent") or "#ffd400", avoid=avoid)

    async def frame(self, segs, at: float, length: float, out: Path, size: tuple[int, int], name: str) -> float:
        """Cut, framed and captioned in one encode; without captions if this ffmpeg can't draw them."""
        fit = self.y["fit"]
        length = min(length, youtube.SHORT_MAX, max(1.0, self.length - at))
        face = await self.face(at, length)
        centre = faces.crop_centre(face, self.src, size) if fit == "crop" else (0.5, 0.5)
        box = faces.through_crop(face, self.src, size, *centre) if fit == "crop" else None
        vf = self.captions(segs, at, length, size, name, (box[1], box[1] + box[3]) if box else None)
        try:
            return await asyncio.to_thread(youtube.short, self.final, at, length, out, fit, size, vf, centre)
        except RuntimeError:
            if not vf:
                raise
            return await asyncio.to_thread(youtube.short, self.final, at, length, out, fit, size, None, centre)


def yt_captions(rid: str) -> list[dict]:
    """A YouTube edit's captions as they are now, for correcting: [{start, end, text}]."""
    run = get_run(rid)
    y = (run["fields"] or {}).get("_yt")
    if not y or not y.get("segs"):
        raise ValueError("This run has no captions to correct.")
    return [{"start": a, "end": b, "text": t} for a, b, t in youtube.caption_lines(y["segs"])]


async def yt_fix_captions(rid: str, lines: list[dict]) -> dict:
    """Corrected caption lines: the words in each line's time are replaced, then the SRT, the video with captions
    burned in and every vertical clip are made again from them. Recognition and cutting are not repeated. Words the
    correction brought in are added to the brand kit's words to hear, so the next recording gets them right."""
    run = get_run(rid)
    f = run["fields"]
    y = f.get("_yt")
    if not y or not y.get("segs"):
        raise ValueError("This run has no captions to correct.")
    before = {(round(a, 2), round(b, 2)): t for a, b, t in youtube.caption_lines(y["segs"])}
    segs, learned, changed = y["segs"], [], 0
    for ln in lines:
        key = (round(float(ln["start"]), 2), round(float(ln["end"]), 2))
        old, new = before.get(key), " ".join(str(ln.get("text") or "").split())
        if old is None or " ".join(old.split()) == new:
            continue
        segs = youtube.edit_segs(segs, key[0], key[1], new)
        learned += youtube.new_words(old, new)
        changed += 1
    if segs is y["segs"]:
        return {"changed": 0, "learned": []}
    y["segs"] = segs
    d = OUTPUTS / "yt" / rid
    (d / "captions.srt").write_text(voice.srt(youtube.caption_lines(segs)), encoding="utf-8")
    brand, _ = ACT["brand"](f.get("brand_kit"))
    yc = YtClips(f, d, brand)
    if y.get("burn") and (d / "edited_captions.mp4").exists():
        lines_ = youtube.caption_lines(segs)
        font = voice.caption_font(" ".join(t for _, _, t in lines_), Path(finishing.font_path()), y["lang"])[0]
        if font:
            await asyncio.to_thread(voice.burn, yc.final, lines_, d / "edited_captions.mp4", yc.src, font)
    for c in y["clips"]:
        size = youtube.FEED if c["name"].endswith("_feed") else youtube.SHORT
        await yc.frame(segs, c["at"], c["length"], d / f"{c['name']}.mp4", size, c["name"])
        if y.get("insta") and not c["name"].endswith("_feed"):
            await yc.frame(segs, c["at"], c["length"], d / f"{c['name']}_feed.mp4", youtube.FEED, f"{c['name']}_feed")
    if learned and "learn_words" in ACT:
        ACT["learn_words"](f.get("brand_kit"), learned)
    run["updated_at"] = now()
    _save(run)
    return {"changed": changed, "learned": learned}


def structure_analyse(video: Path) -> dict:
    from . import structure
    return structure.analyse(video)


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
        steps = _lines(fl.get("steps")) or [sh["text"] for sh in fl.get("_shots") or []]
        d["card_gaps"] = products.gaps(products.get(fl.get("product_card")), steps)
    except Exception:  # noqa: BLE001
        d["card_gaps"] = []
    d["set_review"] = _set_review_view(d["fields"] or {})
    if d.get("recipe") == "storyboard_film":
        _refresh_videos(d)
        fj = store.get_job((d["fields"] or {}).get("_film")) if (d["fields"] or {}).get("_film") else None
        d["film"] = ({"status": fj["status"], "url": f"/files/outputs/{fj['output_path']}" if fj["status"] == "succeeded" else None}
                     if fj else None)
        fin = (d["fields"] or {}).get("_finish")
        if fin:
            d["finished"] = finished_view(fin)
        try:
            model = ACT["video_model"]() if "video_model" in ACT else ""
            table = motion_stats.stats()
            d["camera_advice"] = {c: a for c in CAMERA if (a := motion_stats.advice(model, c, table))}
        except Exception:  # noqa: BLE001
            d["camera_advice"] = {}
        for sh in (d["fields"] or {}).get("_shots") or []:
            sh["key_url"] = assets.get(sh["key"])["url"] if sh.get("key") else None
            sh["take_urls"] = [{"asset": a_, "url": assets.get(a_)["url"], "review": review.get(a_)} for a_ in sh.get("takes", [])]
            sh["box"] = review.marked_box(sh.get("key"))
            sh["box_by"] = review.box_source(sh.get("key"))
        shots_ = (d["fields"] or {}).get("_shots") or []
        d["direction"] = direction.check(shots_, [sh.get("box") for sh in shots_], (d["fields"] or {}).get("look") or "",
                                         [_asset_path(sh.get("key")) for sh in shots_])
    if d.get("recipe") == "ad_batch":
        try:
            d["perf"] = perf_view(d)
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
                        d["set_checks"].insert(0, {"level": "warn", "text": f"{_scene_label(k)} doesn't match the rest of the set: "
                                                   + "; ".join(v["differences"][:3])})
        except Exception:  # noqa: BLE001 - a missing file shouldn't hide the run
            d["set_checks"] = []
    return d


def recompose(rid: str, slot: str, changes: dict) -> dict:
    """Apply text changes for one slot and rebuild only that image. Local, no credits."""
    with _run_lock(rid):   # each scene change reads and saves the run under its lock, so two at once can't undo each other
        run = get_run(rid)
        if run["recipe"] != "amazon_listing" or slot not in SLOTS:
            raise ValueError("This run has no such image.")
        f = run["fields"]
        mine = {k: str(v)[:2000] for k, v in (changes or {}).items() if k in SLOT_FIELDS[slot]}
        if mine:
            f.update(mine)
            _save(run)
    brand, logo = ACT["brand"](f.get("brand_kit"))
    img, checks = compose(slot, f, f.get("_scenes") or {}, _style(brand, logo))   # slow: built outside the lock
    with _run_lock(rid):
        run = get_run(rid)
        _store_slot(run, slot, img, checks)
    return run


async def _regen(rid: str, key: str, job_id: str, source: str = "new") -> None:
    waited = 0
    while waited < 1800:
        j = store.get_job(job_id)
        if j["status"] in ("succeeded", "failed", "cancelled"):
            break
        await asyncio.sleep(POLL)
        waited += POLL
    run = get_run(rid)
    if j["status"] == "succeeded":
        new = j["inputs"]["result_asset"]["id"]
        r = await asyncio.to_thread(_auto_review, run, key, new)
        if r and r.get("verdict") == "fail":   # never swap a picture that failed its checks in on its own
            metrics.log("fixed" if source == "fix" else "made", rid=rid, key=key, asset=None if source == "fix" else new,
                        credits=metrics.job_credits(job_id), source=source, used=False)
            with _run_lock(rid):
                run = get_run(rid)
                run["fields"].setdefault("_busy", {}).pop(key, None)
                t = run["fields"].setdefault("_takes", {}).setdefault(key, {"jobs": [], "assets": []})
                t["assets"] = [new] + [a for a in t.get("assets", []) if a != new]
                run["error"] = f"The new picture failed its check ({r.get('summary', '')[:160]}). Kept the current one; it is under Pick."
                _save(run)
            return
        with _run_lock(rid):
            run = get_run(rid)
            run["fields"].setdefault("_busy", {}).pop(key, None)    # re-read after the check: clear the flag again
            scenes = run["fields"].setdefault("_scenes", {})
            if scenes.get(key):   # keep the earlier picture so the change can be undone
                hist = run["fields"].setdefault("_history", {}).setdefault(key, [])
                hist.append(scenes[key])
                del hist[:-10]
            scenes[key] = j["inputs"]["result_asset"]["id"]
            _save(run)
        metrics.log("fixed" if source == "fix" else "made", rid=rid, key=key, asset=scenes[key],
                    credits=metrics.job_credits(job_id), source=source, used=True)
        try:
            await asyncio.to_thread(recompose, rid, SCENE_SLOT[key], {})
        except ValueError as e:
            with _run_lock(rid):
                run = get_run(rid)
                run["error"] = str(e)
                _save(run)
    else:
        metrics.log("failed", rid=rid, key=key, source=source, credits=metrics.job_credits(job_id) if j["status"] == "failed" and source == "fix" else 0)
        with _run_lock(rid):
            run = get_run(rid)
            run["fields"].setdefault("_busy", {}).pop(key, None)
            run["error"] = f"Picture change failed: {j.get('error') or j['status']}"
            _save(run)


def track_scene_job(rid: str, key: str, job_id: str, source: str = "fix") -> dict:
    """Wait for a job that changes one picture (e.g. a partial fix), then rebuild its image."""
    with _run_lock(rid):
        run = get_run(rid)
        if run["recipe"] != "amazon_listing" or key not in SCENE_SLOT:
            raise ValueError("This run has no such picture.")
        run["fields"].setdefault("_busy", {})[key] = job_id
        run["error"] = None
        _save(run)
    t = asyncio.create_task(_regen(rid, key, job_id, source))
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)
    return run


def _scene_label(key: str) -> str:
    return "Scene" if key == "life" else f"Step {int(key[-1]) + 1}"


def check_set(rid: str) -> dict:
    """Compare every picture of the listing with the others and the person reference (Claude, about $0.12)."""
    run = get_run(rid)
    f = run["fields"]
    scenes = {k: a for k, a in (f.get("_scenes") or {}).items() if a}
    if len(scenes) < 2:
        raise ValueError("There must be at least two pictures to compare.")
    items = [(_scene_label(k), a, _scene_what(k, f)) for k, a in scenes.items()]
    res = review.compare_set(items, f.get("person_ref"), products.get(f.get("product_card")))
    by_label = {_scene_label(k): k for k in scenes}
    res["by_key"] = {by_label[p["label"]]: {"same": p["same"], "differences": p["differences"]}
                     for p in res["pictures"] if p["label"] in by_label}
    res["assets"] = scenes
    res["person_ref"] = f.get("person_ref")
    with _run_lock(rid):
        run = get_run(rid)
        run["fields"]["_set_review"] = res
        _save(run)
    return get_run(rid)


def _set_review_view(f: dict) -> dict | None:
    """The last set check, with pictures changed since then marked."""
    r = f.get("_set_review")
    if not r:
        return None
    now = {k: a for k, a in (f.get("_scenes") or {}).items() if a}
    changed = [k for k in now if r.get("assets", {}).get(k) != now[k]]
    return {"summary": r.get("summary", ""), "by_key": r.get("by_key", {}), "changed": changed,
            "stale": bool(changed) or r.get("person_ref") != f.get("person_ref")}


def set_person_ref(rid: str, key: str | None) -> dict:
    """Make one scene the person reference for the set (or clear it). Free."""
    with _run_lock(rid):
        run = get_run(rid)
        if key and not (run["fields"].get("_scenes") or {}).get(key):
            raise ValueError("That picture is empty.")
        run["fields"]["person_ref"] = run["fields"]["_scenes"][key] if key else None
        _save(run)
    return get_run(rid)


def undo_scene(rid: str, key: str) -> dict:
    """Put the previous picture back and rebuild its image. Local, no credits."""
    with _run_lock(rid):
        run = get_run(rid)
        hist = (run["fields"].get("_history") or {}).get(key) or []
        if run["recipe"] != "amazon_listing" or key not in SCENE_SLOT or not hist:
            raise ValueError("There is no earlier picture to go back to.")
        if (run["fields"].get("_busy") or {}).get(key):
            raise ValueError("This picture is being changed; wait for it to finish.")
        run["fields"]["_scenes"][key] = hist.pop()
        _save(run)
    metrics.log("undone", rid=rid, key=key, asset=run["fields"]["_scenes"][key])
    return recompose(rid, SCENE_SLOT[key], {})


@_once(lambda rid, key, *a, **k: f"scene:{key}")
async def regenerate_scene(rid: str, key: str, count: int = 1) -> dict:
    """Make new scene pictures (about 7 credits each). One goes straight into the image; with several,
    they wait side by side until the user picks one."""
    run = get_run(rid)
    f = run["fields"]
    if run["recipe"] != "amazon_listing" or key not in SCENE_SLOT:
        raise ValueError("This run has no such scene.")
    if key.startswith("step") and int(key[-1]) >= len(_lines(f.get("steps"))):
        raise ValueError("There is no such step.")
    if (f.get("_busy") or {}).get(key):
        raise ValueError("This picture is already being made.")
    count = max(1, min(4, int(count)))
    _check_credits(count * SCENE_CREDITS)
    brand, _ = ACT["brand"](f.get("brand_kit"))
    refs = _scene_refs(f, key)
    jobs = [await ACT["images"](_scene_prompt(key, f, brand), refs=refs, aspect="1:1",
                                project_code=f.get("project_code", ""), board=f.get("board") or None)
            for _ in range(count)]
    if count > 1:
        with _run_lock(rid):
            run = get_run(rid)
            run["fields"].setdefault("_busy", {})[key] = jobs[0]["id"]
            run["fields"].setdefault("_takes", {})[key] = {"jobs": [j["id"] for j in jobs], "assets": []}
            run["error"] = None
            _save(run)
        t = asyncio.create_task(_collect_takes(rid, key, [j["id"] for j in jobs]))
        _tasks.add(t)
        t.add_done_callback(_tasks.discard)
        return run
    j = jobs[0]
    with _run_lock(rid):
        run = get_run(rid)
        run["fields"].setdefault("_busy", {})[key] = j["id"]
        run["error"] = None
        _save(run)
    t = asyncio.create_task(_regen(rid, key, j["id"], "new"))
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)
    return run


async def _collect_takes(rid: str, key: str, job_ids: list[str]) -> None:
    waited, done = 0, []
    while waited < 1800:
        done = [store.get_job(j) for j in job_ids]
        if all(j and j["status"] in ("succeeded", "failed", "cancelled") for j in done):
            break
        await asyncio.sleep(POLL)
        waited += POLL
    run = get_run(rid)
    got = [j["inputs"]["result_asset"]["id"] for j in done if j and j["status"] == "succeeded"]
    for j in done:
        if j and j["status"] == "succeeded":
            metrics.log("made", rid=rid, key=key, asset=j["inputs"]["result_asset"]["id"], credits=metrics.job_credits(j["id"]),
                        source="takes", used=False)
        else:
            metrics.log("failed", rid=rid, key=key, source="takes")
    verdicts = {}
    for a in got:
        r = await asyncio.to_thread(_auto_review, run, key, a)
        verdicts[a] = (r or {}).get("verdict")
    got.sort(key=lambda a: {"pass": 0, None: 1, "fail": 2}.get(verdicts[a], 1))   # passing pictures first
    with _run_lock(rid):   # re-read: the reviews take minutes, and the user may have changed other pictures meanwhile
        run = get_run(rid)
        f = run["fields"]
        f.setdefault("_busy", {}).pop(key, None)
        f.setdefault("_takes", {})[key] = {"jobs": job_ids, "assets": got}
        if not got:
            run["error"] = "None of the new pictures came through."
        elif len(got) < len(job_ids):
            run["error"] = f"{len(job_ids) - len(got)} of {len(job_ids)} new pictures failed; pick from the rest."
        _save(run)


SCENE_CREDITS = 7


def _copy_of(asset_id: str, rid: str, key: str) -> str | None:
    """Which existing picture a new one nearly copies (the one in use, the person reference), if any."""
    try:
        f = get_run(rid)["fields"]
        new = assets.get(asset_id)["path"]
        for what, other in (("the picture in use", (f.get("_scenes") or {}).get(key)), ("the person reference", f.get("person_ref"))):
            if other and other != asset_id and regions.near_copy(new, assets.get(other)["path"]):
                return what
    except Exception:  # noqa: BLE001
        return None
    return None


def _check_credits(needed: float) -> None:
    """Refuse a batch the account can't pay for, before anything is sent (a half-made batch wastes credits)."""
    have = ACT["credits"]() if "credits" in ACT else None
    if have is not None and have < needed:
        raise ValueError(f"This needs about {needed:.0f} credits but the Runway account has {have}. Add credits first; nothing was sent.")


def _ad_scene_prompt(key: str, f: dict, brand: dict) -> str:
    """A tall version of a checked listing scene, composed to carry ad words below the product."""
    name = f["product_name"].strip()
    what = _scene_what(key, f)
    head = (f"One vertical 9:16 photograph for a social ad, the same moment as the scene reference photo ({what}): the same "
            f"person, hands, watch and sleeves, the same room, table and light. Composed for words: the whole {name} sits in "
            "the upper half of the frame with space around it, and the lower third is a calm, empty stretch of the same table "
            "or floor with no objects, hands or text. A new photograph from a slightly higher, wider camera, not a stretched copy.")
    exact = "The product exactly as in the product reference image: same shape, colour, materials and hardware. No text, no logos."
    card = products.get(f.get("product_card"))
    facts = products.prompt(card, products.refs(card)) if card else ""
    return _fit_prompt([(0, head), (0, exact), (1, lessons.guards(f.get("product_card"), text=_about(f))), (0, facts)])


@_once(lambda rid, key, *a, **k: f"adscene:{key}")
async def make_ad_scene(rid: str, key: str, count: int = 1) -> dict:
    """Make tall ad versions of one listing scene (about 7 credits each). They join the scenes an ad batch can use."""
    run = get_run(rid)
    f = run["fields"]
    src = (f.get("_scenes") or {}).get(key)
    if run["recipe"] != "amazon_listing" or not src:
        raise ValueError("This picture is empty.")
    if (f.get("_ad_busy") or {}).get(key):
        raise ValueError("Ad versions of this picture are already being made.")
    count = max(1, min(4, int(count)))
    _check_credits(count * SCENE_CREDITS)
    brand, _ = ACT["brand"](f.get("brand_kit"))
    refs = [{"asset": f["product_photo"], "tag": "product", "person": False}] + \
        [{"asset": r["asset"], "tag": r["tag"], "person": False} for r in products.refs(products.get(f.get("product_card")))] + \
        [{"asset": src, "tag": "scene", "person": True}]
    jobs = [await ACT["images"](_ad_scene_prompt(key, f, brand), refs=refs, aspect="9:16",
                                project_code=f.get("project_code", ""), board=f.get("board") or None) for _ in range(count)]
    with _run_lock(rid):
        run = get_run(rid)
        run["fields"].setdefault("_ad_busy", {})[key] = [j["id"] for j in jobs]
        run["error"] = None
        _save(run)
    t = asyncio.create_task(_collect_ad_scenes(rid, key, src, [j["id"] for j in jobs]))
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)
    return get_run(rid)


async def _collect_ad_scenes(rid: str, key: str, src: str, job_ids: list[str]) -> None:
    waited, done = 0, []
    while waited < 1800:
        done = [store.get_job(j) for j in job_ids]
        if all(j and j["status"] in ("succeeded", "failed", "cancelled") for j in done):
            break
        await asyncio.sleep(POLL)
        waited += POLL
    new = []
    for j in done:
        if not (j and j["status"] == "succeeded"):
            metrics.log("failed", rid=rid, key=key, source="adscene")
            continue
        aid = j["inputs"]["result_asset"]["id"]
        copy = await asyncio.to_thread(regions.near_copy, assets.get(aid)["path"], assets.get(src)["path"])
        r = None if copy else await asyncio.to_thread(_auto_review, get_run(rid), key, aid)
        new.append({"asset": aid, "from": key, "copy": copy, "verdict": (r or {}).get("verdict")})
        metrics.log("made", rid=rid, key=key, asset=aid, credits=metrics.job_credits(j["id"]), source="adscene")
    with _run_lock(rid):
        run = get_run(rid)
        f = run["fields"]
        f.setdefault("_ad_busy", {}).pop(key, None)
        f.setdefault("_ad_scenes", []).extend(new)
        bad = [x for x in new if x["copy"]]
        if not new:
            run["error"] = "None of the ad versions came through."
        elif bad:
            run["error"] = f"{len(bad)} ad version(s) came back as a stretched copy of the original and won't be offered."
        _save(run)


def _plain_prompt(key: str, f: dict, brand: dict) -> str:
    """What a general tool would be asked: the step, the look and the product photo, nothing the studio learned."""
    name = f["product_name"].strip()
    look = (f.get("look") or brand.get("scene_look") or LISTING_LOOK).strip().rstrip(".") + "."
    if key == "life":
        head = f"{name} in a calm, well-styled home setting where it would really be used, seen whole."
    else:
        head = f"A photograph of this step, hands only, no text: {_lines(f.get('steps'))[int(key[-1])]}"
    return _fit_prompt([(0, head), (0, look), (0, "The product as in the reference image.")])


async def start_experiment(rid: str, keys: list[str], per_arm: int) -> dict:
    """Make each scene the studio way and the plain way, per_arm pictures each. They never replace pictures in use."""
    run = get_run(rid)
    f = run["fields"]
    steps = _lines(f.get("steps"))
    if run["recipe"] != "amazon_listing":
        raise ValueError("Experiments run on a listing.")
    keys = [k for k in keys if k in SCENE_SLOT and (k == "life" or int(k[-1]) < len(steps))]
    if not keys:
        raise ValueError("Pick at least one picture to test.")
    per_arm = max(1, min(4, int(per_arm)))
    _check_credits(len(keys) * 2 * per_arm * SCENE_CREDITS)
    brand, _ = ACT["brand"](f.get("brand_kit"))
    jobs = []
    for k in keys:
        for arm in ("studio", "plain"):
            prompt = _scene_prompt(k, f, brand) if arm == "studio" else _plain_prompt(k, f, brand)
            refs = _scene_refs(f, k) if arm == "studio" else [{"asset": f["product_photo"], "tag": "product", "person": False}]
            for _ in range(per_arm):
                j = await ACT["images"](prompt, refs=refs, aspect="1:1", project_code=f.get("project_code", ""),
                                        board=f.get("board") or None)
                jobs.append({"job": j["id"], "key": k, "arm": arm})
    exp = metrics.new_experiment(rid, keys, per_arm, jobs)
    t = asyncio.create_task(_collect_experiment(exp["id"]))
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)
    return metrics.view(exp)


async def _collect_experiment(eid: str) -> None:
    waited = 0
    while waited < 1800:
        exp = metrics.get_experiment(eid)
        pending = [i for i in exp["items"] if i["status"] == "making"]
        if not pending:
            return
        changed = {}
        for i in pending:
            j = store.get_job(i["job"])
            if j and j["status"] in ("succeeded", "failed", "cancelled"):
                changed[i["n"]] = j
        if changed:
            def fn(e):
                for i in e["items"]:
                    j = changed.get(i["n"])
                    if j:
                        i["status"] = "ready" if j["status"] == "succeeded" else "failed"
                        i["asset"] = j["inputs"]["result_asset"]["id"] if j["status"] == "succeeded" else None
                        if i["asset"]:
                            i["copy_of"] = _copy_of(i["asset"], e["rid"], i["key"])
                        metrics.log("made" if i["asset"] else "failed", rid=e["rid"], key=i["key"], asset=i["asset"],
                                    credits=metrics.job_credits(i["job"]) if i["asset"] else 0, source="experiment", arm=i["arm"])
            metrics.update_experiment(eid, fn)
            continue
        await asyncio.sleep(POLL)
        waited += POLL


def _scene_what(key: str, f: dict) -> str:
    if key == "life":
        return f"{f.get('product_name', 'the product')} in a home setting"
    steps = _lines(f.get("steps"))
    i = int(key[-1])
    return f"how-to step {i + 1}: {steps[i]}" if i < len(steps) else "a how-to step"


def _auto_review(run: dict, key: str, asset_id: str) -> dict | None:
    """Review a new picture when the brand kit turns automatic review on and Claude is set up."""
    brand, _ = ACT["brand"](run["fields"].get("brand_kit"))
    if not (brand.get("auto_review") and review.available()):
        return None
    try:
        return review_scene(run["id"], key, asset_id)
    except (RuntimeError, ValueError) as e:
        return {"verdict": None, "summary": str(e)}


def review_scene(rid: str, key: str, asset_id: str) -> dict:
    run = get_run(rid)
    f = run["fields"]
    pid = f.get("product_card")
    r = review.review(asset_id, f.get("product_photo"), products.get(pid), pid, _scene_what(key, f), f.get("person_ref"))
    metrics.review_event(asset_id, r)
    return r


def pick_take(rid: str, key: str, asset_id: str) -> dict:
    """Use one of the new pictures; the one it replaces can be brought back with Undo. Local, no credits."""
    with _run_lock(rid):
        run = get_run(rid)
        f = run["fields"]
        takes = ((f.get("_takes") or {}).get(key) or {}).get("assets") or []
        if asset_id not in takes:
            raise ValueError("That picture is not one of the new ones.")
        scenes = f.setdefault("_scenes", {})
        if scenes.get(key) and scenes[key] != asset_id:
            hist = f.setdefault("_history", {}).setdefault(key, [])
            hist.append(scenes[key])
            del hist[:-10]
        scenes[key] = asset_id
        f["_takes"][key]["picked"] = asset_id
        _save(run)
    metrics.log("used", rid=rid, key=key, asset=asset_id)
    return recompose(rid, SCENE_SLOT[key], {})


LISTING_MUSIC = ("Calm, refined instrumental for a premium home product: soft felt piano, warm analog pads, "
                 "gentle pulse, 85 BPM, understated and hopeful, no vocals")


async def _make_video(rid: str, formats: list[str], music_job: str | None) -> None:
    run = get_run(rid)
    f = run["fields"]
    try:
        music = None
        if music_job:
            waited = 0
            while waited < 900:
                j = store.get_job(music_job)
                if j["status"] in ("succeeded", "failed", "cancelled"):
                    break
                await asyncio.sleep(POLL)
                waited += POLL
            if j["status"] == "succeeded":
                music = Path(assets.get(j["inputs"]["result_asset"]["id"])["path"])
        brand, logo = ACT["brand"](run["fields"].get("brand_kit"))
        st = _style(brand, logo)
        by = {o["slot"]: Path(assets.get(o["asset"])["path"]) for o in run["outputs"] if o.get("slot") and o.get("asset")}
        order = listing.video_order(list(by))
        imgs = [by[k] for k in order]
        scene = (f.get("_scenes") or {}).get("life")
        opener = Path(assets.get(scene)["path"]) if scene and order and order[0] == "lifestyle" else None
        if opener:   # the opening shot replaces the lifestyle slide (same scene, with its headline faded in)
            order = order[1:]
            imgs = [by[k] for k in order]
        durs = _video_durations(f, order)
        vids = []
        for fmt in formats:
            fd, tmp = tempfile.mkstemp(suffix=".mp4")
            os.close(fd)
            work = Path(tempfile.mkdtemp())
            secs = await asyncio.to_thread(listing.slideshow, imgs, st, fmt, Path(tmp), music, work,
                                           durs, 0.6, f.get("video_end_line", ""), opener,
                                           (f.get("life_headline", ""), f.get("life_line", "")),
                                           Path(assets.get(f["video_end_photo"])["path"]) if f.get("video_end_photo") else None)
            shutil.rmtree(work, ignore_errors=True)
            a = assets.register(Path(tmp), origin=f"run:{rid}")
            vids.append({"format": fmt, "url": a["url"], "asset": a["id"], "seconds": round(secs, 1)})
        with _run_lock(rid):
            run = get_run(rid)
            run["fields"]["_videos"] = vids
            run["fields"].pop("_video_busy", None)
            if music_job and not music:
                run["error"] = "The music didn't come through, so the video is silent."
            _save(run)
    except Exception as e:  # noqa: BLE001 - report on the run instead of losing it
        with _run_lock(rid):
            run = get_run(rid)
            run["fields"].pop("_video_busy", None)
            run["error"] = f"Video failed: {e}"[:400]
            _save(run)
        traceback.print_exc()


def _video_durations(f: dict, order: list[str]) -> list[float]:
    """Each slide stays up long enough to read its words; the main image (no text) is short."""
    return [2.4 if k == "main" else listing.read_seconds(_slot_texts(k, f)) for k in order]


def video_plan(run: dict) -> tuple[list[str], list[float], bool]:
    f = run["fields"]
    slots = [o["slot"] for o in run["outputs"] if o.get("slot") and o.get("asset")]
    order = listing.video_order(slots)
    opener = bool((f.get("_scenes") or {}).get("life")) and order[:1] == ["lifestyle"]
    if opener:
        order = order[1:]
    return order, _video_durations(f, order), opener


@_once("video")
async def make_video(rid: str, formats: list[str], with_music: bool = True) -> dict:
    """Turn the listing's images into a short video (local), with a generated music bed (~6 credits)."""
    run = get_run(rid)
    if run["recipe"] != "amazon_listing" or not any(o.get("slot") for o in run["outputs"]):
        raise ValueError("This run has no listing images yet.")
    if run["fields"].get("_video_busy"):
        raise ValueError("The video is already being made: wait for it to finish.")
    formats = [x for x in formats if x in listing.VIDEO_FORMATS] or ["16:9"]
    order, durs, opener = video_plan(run)
    music_job = None
    if with_music:
        j = await ACT["audio"]("music", prompt=LISTING_MUSIC, duration=round(listing.video_seconds(durs, opener) + 1),
                               instrumental=True, project_code=run["fields"].get("project_code", ""))
        music_job = j["id"]
    with _run_lock(rid):   # the music request took a while: save on top of the run as it is now
        run = get_run(rid)
        run["fields"]["_video_busy"] = True
        run["error"] = None
        _save(run)
    t = asyncio.create_task(_make_video(rid, formats, music_job))
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)
    return run


def reorder(rid: str, order: list[str]) -> dict:
    with _run_lock(rid):
        run = get_run(rid)
        have = [o["slot"] for o in run["outputs"] if o.get("slot")]
        if sorted(order) != sorted(have):
            raise ValueError("The order must list every image once.")
        run["fields"]["_order"] = order
        run["outputs"] = sorted(run["outputs"], key=lambda o: order.index(o["slot"]) if o.get("slot") in order else 99)
        for n, o in enumerate(run["outputs"], 1):
            if o.get("slot"):
                o["label"] = f"{n} {SLOTS[o['slot']]}"
        _save(run)
    return run


RECIPES = {
    "amazon_listing": {
        "title": "Amazon listing kit", "length": "up to 5 images, 2000 x 2000",
        "what": "From one real product photo: main image on pure white, benefits, lifestyle, how-to steps and size images in your brand fonts and logo, with a rules and wording check.",
        "fields": [
            {"id": "product_photo", "type": "image", "label": "Product photo (real photo, plain background)", "required": True},
            {"id": "product_name", "type": "text", "label": "What the product is", "placeholder": "a matte ceramic coffee mug with a gold rim", "required": True},
            {"id": "product_card", "type": "product", "label": "Product card (real parts, facts, what never to show)"},
            {"id": "features", "type": "textarea", "label": "Benefits, one per line (Title: what it does)", "placeholder": "Hand-glazed stoneware: no two are quite alike\nGold rim: fired on, not painted"},
            {"id": "feat_headline", "type": "text", "label": "Benefits headline", "placeholder": "Glazed inside and out."},
            {"id": "feat_footer", "type": "text", "label": "Benefits footer line (optional)", "placeholder": "Every mug is checked by hand before it is packed."},
            {"id": "layers", "type": "textarea", "label": "Layers, outside first, one per line (Name: what it does)", "placeholder": "Stoneware: Fired twice for strength\nGlaze: Food-safe, inside and out\nGold rim: Fired on, not painted\nBase: Unglazed, so it never slides"},
            {"id": "layers_headline", "type": "text", "label": "Inside view headline", "placeholder": "Glazed inside and out."},
            {"id": "layers_footer", "type": "text", "label": "Inside view footer line (optional)", "placeholder": "Every mug is checked by hand before it is packed."},
            {"id": "life_headline", "type": "text", "label": "Lifestyle headline", "placeholder": "A slower morning, in your hands."},
            {"id": "life_line", "type": "text", "label": "Lifestyle line (optional)", "placeholder": "Hand-glazed stoneware · 350 ml"},
            {"id": "lifestyle_photo", "type": "image", "label": "Lifestyle photo (optional: generated if empty)"},
            {"id": "steps_headline", "type": "text", "label": "How-to headline", "placeholder": "Ready for your first cup."},
            {"id": "steps_sub", "type": "text", "label": "How-to line under the headline (optional)", "placeholder": "No fuss. Just good coffee and a good mug."},
            {"id": "steps", "type": "textarea", "label": "How-to steps, one per line (3)", "placeholder": "Pour in your coffee.\nHold it by the handle; it stays cool.\nPut it in the dishwasher after."},
            {"id": "steps_closing", "type": "text", "label": "How-to closing line (optional)", "placeholder": "Microwave safe, dishwasher safe."},
            {"id": "steps_footnote", "type": "text", "label": "Small print under the steps (optional)", "placeholder": "Colours can vary slightly from mug to mug."},
            {"id": "size", "type": "text", "label": "Size, W x D x H", "placeholder": "9 x 12 x 9 cm"},
            {"id": "size_photo", "type": "image", "label": "Photo for the size image (closed, front-on; optional)"},
            {"id": "size_headline", "type": "text", "label": "Size headline (optional)", "placeholder": "Sized for a proper cup of coffee."},
            {"id": "generate_scenes", "type": "checkbox", "label": "Generate the lifestyle and step scenes (about 7 credits each)"},
            {"id": "people", "type": "people", "label": "People in the scenes"},
            {"id": "video_end_photo", "type": "image", "label": "Product photo for the video's last frame (optional; plain background, e.g. with a key inside)"},
            {"id": "look", "type": "textarea", "label": "Look for generated scenes (optional; a moodboard's look notes are added too)", "placeholder": "Premium and clean: spotless surfaces, tidy room, soft natural light"},
        ],
        "sections": [
            {"id": "product", "title": "Product", "hint": "The real photo becomes the main image on pure white.",
             "fields": ["product_photo", "product_name", "product_card"]},
            {"id": "benefits", "title": "Benefits image", "hint": "Your photo with up to four numbered benefits.",
             "toggle": "make_benefits", "fields": ["features", "feat_headline", "feat_footer"]},
            {"id": "layers", "title": "Inside view", "hint": "A drawn cross-section of the materials, outside first (a shielding layer also shows the signal stopping).",
             "toggle": "make_layers", "fields": ["layers", "layers_headline", "layers_footer"]},
            {"id": "lifestyle", "title": "Lifestyle image", "hint": "A scene with a headline. Add a photo or let the studio make one.",
             "toggle": "make_lifestyle", "fields": ["life_headline", "life_line", "lifestyle_photo"]},
            {"id": "steps", "title": "How-to image", "hint": "Three numbered steps with pictures.",
             "toggle": "make_steps", "fields": ["steps_headline", "steps_sub", "steps", "steps_closing", "steps_footnote"]},
            {"id": "size", "title": "Size image", "hint": "The product cut out with its measurements.",
             "toggle": "make_size", "fields": ["size", "size_headline", "size_photo"]},
            {"id": "scenes", "title": "Scenes and people", "hint": "Only used when the studio generates pictures.",
             "fields": ["generate_scenes", "people", "look", "video_end_photo"]},
        ],
        "run": run_amazon_listing,
    },
    "product_launch": {
        "title": "Product launch film", "length": "about 14 s, 9:16 + 1:1 + 16:9",
        "what": "Three moving shots from one product photo, edited together with music and a voiceover line, delivered in three formats. Optional language versions.",
        "fields": [
            {"id": "product_photo", "type": "image", "label": "Product photo", "required": True},
            {"id": "product_name", "type": "text", "label": "What the product is", "placeholder": "a frosted glass perfume bottle", "required": True},
            {"id": "tagline", "type": "textarea", "label": "Voiceover line", "placeholder": "Pure. Calm. Yours.", "required": True},
            {"id": "voice", "type": "voice", "label": "Voice"},
            {"id": "mood", "type": "select", "label": "Music", "options": list(MOODS)},
            {"id": "languages", "type": "languages", "label": "Language versions (optional): adapted line per language"},
        ],
        "run": run_product_launch,
    },
    "social_3cut": {
        "title": "Social 3-cut", "length": "about 12 s, 9:16 + 4:5",
        "what": "Three quick shots from three prompts, cut on the beat to a music bed.",
        "fields": [
            {"id": "shot1", "type": "textarea", "label": "Shot 1", "placeholder": "Close-up of hands pouring iced coffee, morning light", "required": True},
            {"id": "shot2", "type": "textarea", "label": "Shot 2", "placeholder": "A friend laughs across the café table, handheld"},
            {"id": "shot3", "type": "textarea", "label": "Shot 3", "placeholder": "The cup on the table, logo-free, slow push-in"},
            {"id": "mood", "type": "select", "label": "Music", "options": list(MOODS)},
        ],
        "run": run_social_3cut,
    },
    "dance": {
        "title": "Dance challenge", "length": "the dance segment, 9:16",
        "what": "A person from one photo performs a dance from a reference video, with the song. Runs a 3-second test first so a rejected clip costs little.",
        "fields": [
            {"id": "person_photo", "type": "image", "label": "Person (full body, face clear, hands empty)", "required": True},
            {"id": "dance_video", "type": "video", "label": "Dance video with sound (one dancer)", "required": True},
            {"id": "start", "type": "number", "label": "Start (s)"},
            {"id": "end", "type": "number", "label": "End (s)"},
        ],
        "run": run_dance,
    },
    "amazon_aplus": {
        "title": "Amazon A+ content", "length": "4 Basic modules: header, 3 features, highlights, description",
        "what": "Clean A+ module images at Amazon's sizes (no text in the pictures, as Amazon asks) and a copy sheet for every text field, checked for character limits, claims Amazon rejects and facts that contradict your product card.",
        "fields": [
            {"id": "product_photo", "type": "image", "label": "Product photo (real photo, plain background)", "required": True},
            {"id": "product_name", "type": "text", "label": "What the product is", "placeholder": "a matte ceramic coffee mug with a gold rim", "required": True},
            {"id": "product_card", "type": "product", "label": "Product card (real parts, facts, what never to show)"},
            {"id": "aplus_header_photo", "type": "image", "label": "Header photo (wide scene)", "required": True},
            {"id": "aplus_header_headline", "type": "text", "label": "Header headline (max 150)", "placeholder": "A slower morning, in your hands."},
            {"id": "aplus_header_sub", "type": "text", "label": "Header subheadline (max 150)", "placeholder": "Hand-glazed stoneware with a fired-on gold rim."},
            {"id": "aplus_header_body", "type": "textarea", "label": "Header text (optional)"},
            {"id": "aplus_tile1_photo", "type": "image", "label": "Feature 1 photo (optional: the product)"},
            {"id": "aplus_tile1_title", "type": "text", "label": "Feature 1 title (max 160)", "placeholder": "Glazed inside and out"},
            {"id": "aplus_tile1_body", "type": "textarea", "label": "Feature 1 text (max 1000)"},
            {"id": "aplus_tile2_photo", "type": "image", "label": "Feature 2 photo (optional: the product)"},
            {"id": "aplus_tile2_title", "type": "text", "label": "Feature 2 title (max 160)", "placeholder": "Hand-glazed stoneware"},
            {"id": "aplus_tile2_body", "type": "textarea", "label": "Feature 2 text (max 1000)"},
            {"id": "aplus_tile3_photo", "type": "image", "label": "Feature 3 photo (optional: the product)"},
            {"id": "aplus_tile3_title", "type": "text", "label": "Feature 3 title (max 160)", "placeholder": "A handle that stays cool"},
            {"id": "aplus_tile3_body", "type": "textarea", "label": "Feature 3 text (max 1000)"},
            {"id": "aplus_highlight_photo", "type": "image", "label": "Highlights photo (optional: the product)"},
            {"id": "aplus_hl_headline", "type": "text", "label": "Highlights headline (max 160)", "placeholder": "Made for slow mornings"},
            {"id": "aplus_hl_body", "type": "textarea", "label": "Highlights text (max 1000)"},
            {"id": "aplus_bullets", "type": "textarea", "label": "Highlights, one per line (up to 8, max 100 each)", "placeholder": "Holds 350 ml\nDishwasher and microwave safe"},
            {"id": "aplus_description", "type": "textarea", "label": "Product description text (max 6000)"},
        ],
        "sections": [
            {"id": "product", "title": "Product", "hint": "Used for the feature and highlight pictures when you don't add photos.",
             "fields": ["product_photo", "product_name", "product_card"]},
            {"id": "header", "title": "Module 1: header", "hint": "970 x 600 picture; the words go in the fields, not on the picture.",
             "fields": ["aplus_header_photo", "aplus_header_headline", "aplus_header_sub", "aplus_header_body"]},
            {"id": "features", "title": "Module 2: three features", "hint": "Three 300 x 300 pictures, each with a title and text.",
             "fields": ["aplus_tile1_photo", "aplus_tile1_title", "aplus_tile1_body", "aplus_tile2_photo", "aplus_tile2_title",
                        "aplus_tile2_body", "aplus_tile3_photo", "aplus_tile3_title", "aplus_tile3_body"]},
            {"id": "highlights", "title": "Module 3: highlights", "hint": "One picture with a headline and up to 8 short highlights.",
             "fields": ["aplus_highlight_photo", "aplus_hl_headline", "aplus_hl_body", "aplus_bullets"]},
            {"id": "description", "title": "Module 4: description", "hint": "Plain text, no picture.", "fields": ["aplus_description"]},
        ],
        "run": run_amazon_aplus,
    },
    "social_ads": {
        "title": "Social ad set", "length": "3 images (1:1, 4:5, 9:16) + optional 9:16 reel",
        "what": "One product photo becomes a feed square, a feed portrait and a story ad in your brand fonts, with a call to action, safe areas for Stories, and claim, contrast and size checks. Optional short reel.",
        "fields": [
            {"id": "product_photo", "type": "image", "label": "Product photo (real photo, plain background)", "required": True},
            {"id": "product_name", "type": "text", "label": "What the product is", "placeholder": "a matte ceramic coffee mug with a gold rim", "required": True},
            {"id": "product_card", "type": "product", "label": "Product card (real parts, facts, what never to show)"},
            {"id": "ad_headline", "type": "text", "label": "Headline (short: 3 to 7 words)", "placeholder": "Coffee tastes better slow.", "required": True},
            {"id": "ad_sub", "type": "text", "label": "Line under the headline (optional)", "placeholder": "Glazed inside and out. Checked by hand."},
            {"id": "ad_cta", "type": "select", "label": "Button", "options": ["Shop now", "Learn more", "Get yours", "See how it works", "Order now"]},
            {"id": "ad_offer", "type": "text", "label": "Offer badge (optional)", "placeholder": "Free delivery"},
            {"id": "scene_photo", "type": "image", "label": "Scene photo (optional; otherwise generated, or the product on your brand colour)"},
            {"id": "scene_brief", "type": "text", "label": "Scene to generate (optional)", "placeholder": "on a sunlit kitchen counter, morning light"},
            {"id": "generate_scene", "type": "checkbox", "label": "Generate the scene when there is no scene photo (about 7 credits)"},
            {"id": "people", "type": "people", "label": "People in the scene"},
            {"id": "look", "type": "textarea", "label": "Look for the generated scene (optional)", "placeholder": "Premium and clean: spotless surfaces, soft natural light"},
            {"id": "make_reel", "type": "checkbox", "label": "Also make a short 9:16 reel (local, free)"},
            {"id": "reel_music", "type": "checkbox", "label": "Add a music bed to the reel (about 6 credits)"},
        ],
        "sections": [
            {"id": "product", "title": "Product", "hint": "The real photo is the reference for everything generated.",
             "fields": ["product_photo", "product_name", "product_card"]},
            {"id": "words", "title": "Words", "hint": "Short reads best: the headline is read in about a second.",
             "fields": ["ad_headline", "ad_sub", "ad_cta", "ad_offer"]},
            {"id": "scene", "title": "Picture", "hint": "Your own scene photo, a generated one, or the product on your brand colour.",
             "fields": ["scene_photo", "scene_brief", "generate_scene", "people", "look"]},
            {"id": "reel", "title": "Reel", "hint": "The story ad as a short vertical video ending on your logo.",
             "fields": ["make_reel", "reel_music"]},
        ],
        "run": run_social_ads,
    },
    "ad_batch": {
        "title": "Ad batch", "length": "up to 60 ads",
        "what": "Your checked scenes x several headlines x feed and story formats in one go. Every ad is checked (claims, product facts, words clear of the product, safe areas, contrast, size); only those that pass go into the set, the rest wait with the reasons. Uses pictures you already have: no credits.",
        "fields": [
            {"id": "product_photo", "type": "image", "label": "Product photo (real photo, plain background)", "required": True},
            {"id": "product_name", "type": "text", "label": "What the product is", "placeholder": "a matte ceramic coffee mug with a gold rim", "required": True},
            {"id": "product_card", "type": "product", "label": "Product card (real parts, facts, what never to show)"},
            {"id": "scenes", "type": "scenes", "label": "Scenes to use (pictures that failed a check are not offered)"},
            {"id": "include_plain", "type": "checkbox", "label": "Also the product on your brand colour"},
            {"id": "hooks", "type": "textarea", "label": "Headlines, one per line (up to 10, 3 to 7 words each)", "required": True,
             "placeholder": "Coffee tastes better slow.\nThe mug you reach for first.\nMade by hand, made to last."},
            {"id": "ad_sub", "type": "text", "label": "Line under the headline (optional, same on every ad)"},
            {"id": "ad_cta", "type": "select", "label": "Button", "options": ["Shop now", "Learn more", "Get yours", "See how it works", "Order now"]},
            {"id": "ad_offer", "type": "text", "label": "Offer badge (optional)"},
            {"id": "formats", "type": "select", "label": "Formats", "options": list(BATCH_FORMATS)},
        ],
        "sections": [
            {"id": "product", "title": "Product", "hint": "The card's facts are checked against every headline.",
             "fields": ["product_photo", "product_name", "product_card"]},
            {"id": "scenes", "title": "Pictures", "hint": "Scenes made and checked in the studio, newest first.",
             "fields": ["scenes", "include_plain"]},
            {"id": "words", "title": "Words", "hint": "Each headline is tried on every scene and format.",
             "fields": ["hooks", "ad_sub", "ad_cta", "ad_offer", "formats"]},
        ],
        "one_of": [["scenes", "include_plain"]],
        "run": run_ad_batch,
    },
    "youtube_edit": {
        "title": "YouTube edit", "length": "your video, cut and packaged",
        "what": "Your recording with the silences cut out and the sound levelled for YouTube, captions from the speech, chapters for the description, three thumbnail candidates and a vertical Short. All made on this computer: no credits.",
        "fields": [
            {"id": "video", "type": "video", "label": "Your video", "required": True},
            {"id": "cut_silence", "type": "checkbox", "label": "Cut out silences", "default": True},
            {"id": "gap", "type": "select", "label": "Silences to cut", "options": ["Natural (0.7 s)", "Tight (0.4 s)", "Only long pauses (1.2 s)"]},
            {"id": "fillers", "type": "checkbox", "label": "Cut filler words (um, uh, 음, 어)", "default": True},
            {"id": "zoom_cuts", "type": "checkbox", "label": "Zoom in on every other cut (jump-cut style)"},
            {"id": "level", "type": "checkbox", "label": "Level the sound for YouTube (-14 LUFS)", "default": True},
            {"id": "faces", "type": "select", "label": "Hide faces", "options": list(YT_FACES)},
            {"id": "face_style", "type": "select", "label": "How faces are hidden", "options": ["Blur", "Mosaic"]},
            {"id": "face_strength", "type": "select", "label": "How strongly", "options": list(YT_FACE_STRENGTH)},
            {"id": "captions", "type": "checkbox", "label": "Captions from the speech (on this computer)", "default": True},
            {"id": "cap_lang", "type": "select", "label": "Spoken language", "options": list(YT_LANGS)},
            {"id": "hotwords", "type": "text", "label": "Words to spell right (names, products; optional)", "placeholder": "Hollow Pine, 아우름, Reels"},
            {"id": "burn", "type": "checkbox", "label": "Also burn the captions into the video"},
            {"id": "chapters", "type": "checkbox", "label": "Chapters for the description", "default": True},
            {"id": "thumbnails", "type": "checkbox", "label": "Thumbnail candidates", "default": True},
            {"id": "thumb_title", "type": "text", "label": "Thumbnail title (optional)", "placeholder": "How I edit a video in 10 minutes"},
            {"id": "suggest_shorts", "type": "checkbox", "label": "Shorts from the best moments (3, picked for you)", "default": True},
            {"id": "short_start", "type": "text", "label": "Short: start time in your video (optional)", "placeholder": "1:05"},
            {"id": "social_captions", "type": "checkbox", "label": "Captions in the vertical clips (kept clear of TikTok's and Reels' buttons)", "default": True},
            {"id": "caption_style", "type": "select", "label": "Caption style (your brand kit's font and colours)", "options": list(YT_CAPTION_STYLES)},
            {"id": "insta", "type": "checkbox", "label": "Also Instagram: a feed version (4:5) and a Reels cover for each clip", "default": True},
            {"id": "post_text", "type": "checkbox", "label": "Post text: a caption and hashtags for each clip", "default": True},
            {"id": "short_length", "type": "select", "label": "Short length (seconds)", "options": ["30", "15", "45", "60"]},
            {"id": "short_fit", "type": "select", "label": "Short framing", "options": ["Crop to the middle (a person talking)", "Whole picture on a blurred fill"]},
        ],
        "sections": [
            {"id": "video", "title": "Video", "hint": "A recording up to about 30 minutes works best on a laptop.", "fields": ["video"]},
            {"id": "edit", "title": "Edit", "hint": "Silences are cut with a short breath kept on each side.", "fields": ["cut_silence", "gap", "fillers", "zoom_cuts", "level"]},
            {"id": "faces", "title": "Faces", "hint": "Faces are found and hidden on this computer: nothing is uploaded. A face turned sideways or very small can be missed, so watch the result before publishing.",
             "fields": ["faces", "face_style", "face_strength"]},
            {"id": "text", "title": "Captions and chapters", "hint": "Speech recognition runs on this computer (Whisper): free, nothing is uploaded.",
             "fields": ["captions", "cap_lang", "hotwords", "burn", "chapters"]},
            {"id": "pack", "title": "Thumbnails, Shorts, TikTok and Instagram", "hint": "Thumbnails: sharp, well-lit frames from the start, middle and end. Vertical clips: the liveliest moments, starting and ending on a sentence; one file works for Shorts, TikTok and Reels.",
             "fields": ["thumbnails", "thumb_title", "suggest_shorts", "short_start", "short_length", "short_fit",
                        "social_captions", "caption_style", "insta", "post_text"]},
        ],
        "batch": "video",          # several videos at once: one run each, the same settings
        "heavy": True,
        "run": run_youtube_edit,
    },
    "storyboard_film": {
        "title": "Storyboard film", "length": "2 to 8 shots, keyframes first",
        "what": "Write the shots and the camera moves. Each shot starts as a still you can check, remake and approve (about 7 credits each); only approved stills are turned into motion, so expensive video is never spent on a wrong picture. Every clip gets the motion check; you pick the takes and the studio joins them.",
        "fields": [
            {"id": "product_photo", "type": "image", "label": "Product photo (real photo, plain background)", "required": True},
            {"id": "product_name", "type": "text", "label": "What the product is", "placeholder": "a matte ceramic coffee mug with a gold rim", "required": True},
            {"id": "product_card", "type": "product", "label": "Product card (real parts, facts, what never to show)"},
            {"id": "direction", "type": "direction", "label": "Start from a direction preset"},
            {"id": "shots", "type": "textarea", "label": "Shots, one per line: what happens // camera move", "required": True,
             # the old example asked for a dropped key and a latch clicking shut: the two things video gets wrong
             "placeholder": "Wide shot: the mug on a kitchen counter, soft window light from the side // Push in\n"
                            "Macro detail: extreme close-up of the gold rim, crisp, shallow depth of field // Static\n"
                            "Hero shot: the mug centred and large, background in soft shadow // Pull back"},
            {"id": "ratio", "type": "select", "label": "Frame", "options": list(SHOT_RATIOS)},
            {"id": "shot_seconds", "type": "select", "label": "Seconds per shot", "options": ["5", "4", "8"]},
            {"id": "people", "type": "people", "label": "People in the shots"},
            {"id": "look", "type": "textarea", "label": "Look (optional)", "placeholder": "Premium and clean: spotless surfaces, soft natural light"},
        ],
        "sections": [
            {"id": "product", "title": "Product", "hint": "The real photo and card keep the product right in every still.",
             "fields": ["product_photo", "product_name", "product_card"]},
            {"id": "shots", "title": "Shots", "hint": "Camera moves: " + ", ".join(CAMERA) + ".",
             "fields": ["direction", "shots", "ratio", "shot_seconds"]},
            {"id": "look", "title": "Look and people", "fields": ["people", "look"]},
        ],
        "run": run_storyboard,
    },
    "lookbook": {
        "title": "Lookbook stills", "length": "4 images",
        "what": "The same product or person in up to four scenes, consistent across all of them. Optional 2× upscale.",
        "fields": [
            {"id": "subject_photo", "type": "image", "label": "Product or person", "required": True},
            {"id": "subject_kind", "type": "select", "label": "It is a", "options": ["product", "person"]},
            {"id": "scene1", "type": "textarea", "label": "Scene 1", "placeholder": "On a marble café table next to a flat white, morning window light", "required": True},
            {"id": "scene2", "type": "textarea", "label": "Scene 2", "placeholder": "In an airport lounge, warm late light"},
            {"id": "scene3", "type": "textarea", "label": "Scene 3", "placeholder": "Studio packshot on a soft grey backdrop"},
            {"id": "scene4", "type": "textarea", "label": "Scene 4", "placeholder": "Outdoors on a park bench, autumn leaves"},
            {"id": "aspect", "type": "select", "label": "Shape", "options": ["4:5", "1:1", "9:16", "16:9"]},
            {"id": "upscale", "type": "checkbox", "label": "Upscale every image 2×"},
        ],
        "run": run_lookbook,
    },
    "presenter": {
        "title": "Presenter video", "length": "the script's length, 9:16 + 1:1 + 16:9",
        "what": "A person in one photo says your script to camera, with captions, optional music and versions in other languages, the same person in each. The person is re-framed to the centre and the background redrawn, so use a photo of the person alone.",
        "fields": [
            {"id": "person_photo", "type": "image", "label": "Photo of the person (face clear, looking at the camera)", "required": True},
            {"id": "script", "type": "textarea", "label": "What they say", "placeholder": "Hi, I'm here to show you the mug we made for slow mornings.", "required": True},
            {"id": "avatar_voice", "type": "select", "label": "Voice", "options": [v.capitalize() for v in _AVATAR_VOICES],
             "names": True},          # people's names: the same in every language
            {"id": "mood", "type": "select", "label": "Music", "options": ["None"] + list(MOODS)},
            {"id": "captions", "type": "checkbox", "label": "Captions (SRT file)", "default": True},
            {"id": "languages", "type": "languages", "label": "Language versions (optional): the script in each language"},
        ],
        "run": run_presenter,
    },
    "localise_talk": {
        "title": "Talking-head localisation", "length": "one dub per language",
        "what": "Someone speaking to camera, dubbed into several languages in their own voice.",
        "fields": [
            {"id": "video", "type": "video", "label": "Video of someone speaking", "required": True},
            {"id": "langs", "type": "langs", "label": "Languages", "required": True},
        ],
        "run": run_localise_talk,
    },
}


def catalogue() -> list[dict]:
    return [{"id": k, **{x: v[x] for x in ("title", "length", "what", "fields")}, "sections": v.get("sections"),
             "one_of": v.get("one_of") or [], "batch": v.get("batch")} for k, v in RECIPES.items()]


def missing(rid: str, fields: dict) -> list[str]:
    """What a template still needs before it can run: required fields, and a group where any one will do (an ad batch
    needs a scene or the plain product). Without the group, an ad batch with neither started and then failed."""
    r = RECIPES[rid]
    labels = {f["id"]: f["label"] for f in r["fields"]}
    out = [f["label"] for f in r["fields"] if f.get("required") and not fields.get(f["id"])]
    out += [" or ".join(labels[i] for i in g) for g in r.get("one_of") or [] if not any(fields.get(i) for i in g)]
    return out
