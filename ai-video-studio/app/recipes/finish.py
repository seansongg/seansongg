"""Finishing a film: voiceover, music, captions, sound effects, level and the shapes."""
import asyncio
import re
import json
import threading
import traceback
import uuid
from pathlib import Path

from .. import assets, beats, finishing, direction, sfx, media, reframe, voice, store
from ..config import OUTPUTS
from .. import recipes  # the package: names other parts or tests may swap are read from it when used
from .core import ACT, _tasks, _save, _run_lock, _once, get_run
from .film import FILM_CUT, _with_card
from .amazon import _check_credits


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
    return Path(__file__).parent.parent / "fonts" / "Jost-Regular.ttf"     # app/fonts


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
        from ..providers import still
        try:
            return still.job_track(j) or None
        except Exception:  # noqa: BLE001
            pass
    return (j["inputs"].get("vcheck") or {}).get("track")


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
        avoid = voice.product_spans(cs, path)       # captions clear of the product while each one shows
        if font and await asyncio.to_thread(voice.burn, level_out, cs, capped, (meta.get("width") or 720, meta.get("height") or 1280),
                                            font, avoid=avoid):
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
            await asyncio.sleep(recipes.POLL)
            waited += recipes.POLL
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
