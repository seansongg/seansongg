"""The simple templates: product launch, presenter, social 3-cut, dance, lookbook, localised talk."""
import asyncio
import os

import tempfile
from pathlib import Path

from .. import assets, media, voice, store
from ..config import OUTPUTS
from ..providers.audio import DUB_LANGS
from .core import Ctx, precheck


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
    precheck([prompt.format(name=name) for _, prompt in CAMERA_SHOTS], "clip")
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
    precheck(prompts, "clip")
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


async def run_lookbook(ctx: Ctx, f: dict) -> None:
    scenes = [x for x in (f.get("scene1"), f.get("scene2"), f.get("scene3"), f.get("scene4")) if x and x.strip()]
    refs = [{"asset": f["subject_photo"], "tag": "subject", "person": f.get("subject_kind") == "person"}]
    s = ctx.step(f"{len(scenes)} scenes with the same subject")
    precheck(scenes)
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
