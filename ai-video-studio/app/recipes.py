"""Templates: finished multi-step flows that run on their own.

Each template is data (title, what it makes, the fields to fill) plus a run() that chains the
studio's own actions: generate, edit, mix, deliver... Every step is an ordinary job, so all results
land in the library and can be reviewed or redone one by one. A run is stored with its step log.

The studio's actions are bound from main.py at start-up (bind()), so this module never imports
main and the API stays the single place where inputs are checked.
"""
import asyncio
import json
import traceback
import uuid
from datetime import datetime, timezone

from . import assets, store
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

    def step(self, title: str) -> dict:
        s = {"title": title, "status": "running", "jobs": [], "started": now()}
        self.run["steps"].append(s)
        _save(self.run)
        return s

    def done(self, s: dict, note: str = "") -> None:
        s["status"], s["note"], s["ended"] = "done", note, now()
        _save(self.run)

    def add_job(self, s: dict, job: dict) -> dict:
        s["jobs"].append(job["id"])
        _save(self.run)
        return job

    def output(self, label: str, url: str, job_id: str | None = None) -> None:
        self.run["outputs"].append({"label": label, "url": url, "job": job_id})
        _save(self.run)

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


async def _go(run: dict, recipe: dict) -> None:
    ctx = Ctx(run)
    try:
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
    _save(run)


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
        j = await ctx.act["generate"](prompt.format(name=name), image=f["product_photo"], duration=5,
                                      ratio="720:1280", project_code=project, board=board)
        jobs.append(ctx.add_job(s, j))
    shots = await ctx.wait([j["id"] for j in jobs])
    ctx.done(s, "3 × 5 s")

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


async def run_social_3cut(ctx: Ctx, f: dict) -> None:
    project, board = f.get("project_code", ""), f.get("board") or None
    prompts = [p for p in (f.get("shot1"), f.get("shot2"), f.get("shot3")) if p and p.strip()]
    s = ctx.step(f"{len(prompts)} shots from the prompts")
    jobs = [ctx.add_job(s, await ctx.act["generate"](p, duration=4, ratio="720:1280", project_code=project, board=board))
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


async def run_lookbook(ctx: Ctx, f: dict) -> None:
    scenes = [x for x in (f.get("scene1"), f.get("scene2"), f.get("scene3"), f.get("scene4")) if x and x.strip()]
    refs = [{"asset": f["subject_photo"], "tag": "subject", "person": f.get("subject_kind") == "person"}]
    s = ctx.step(f"{len(scenes)} scenes with the same subject")
    jobs = []
    for sc in scenes:
        j = await ctx.act["images"](sc, refs=refs, aspect=f.get("aspect") or "4:5", project_code=f.get("project_code", ""),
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


RECIPES = {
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
    return [{"id": k, **{x: v[x] for x in ("title", "length", "what", "fields")}} for k, v in RECIPES.items()]
