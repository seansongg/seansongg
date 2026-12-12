"""Timeline: edit by hand. Clips in order, each trimmed; music, voice lines at their times, and captions; one shape.
Everything is made on this computer (ffmpeg), so editing costs nothing. A timeline is one JSON file, like a canvas.
"""
import json
import subprocess
import tempfile
import threading
import time
import uuid
from pathlib import Path

from . import assets, finishing, media, store, voice
from .config import DATA, OUTPUTS

DIR = DATA / "timelines"
_lock = threading.Lock()
MAX_CLIPS = 40
STILL_MAX = 20.0                 # a picture on the video track holds for up to this long
STILL_EXT = (".png", ".jpg", ".jpeg", ".webp")
CUT_FX = finishing.TRANSITIONS + ("cut",)
MOVES = ("none", "push", "pull")
SUPER_PLACES = ("middle", "top", "lower")


def _path(tid: str) -> Path:
    if not tid.startswith("tl_") or not tid[3:].isalnum():
        raise KeyError(tid)
    return DIR / f"{tid}.json"


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def all_timelines() -> list[dict]:
    DIR.mkdir(parents=True, exist_ok=True)
    out = []
    for p in DIR.glob("tl_*.json"):
        t = json.loads(p.read_text())
        out.append({"id": t["id"], "name": t["name"], "updated": t["updated"], "clips": len(t["doc"].get("clips") or [])})
    return sorted(out, key=lambda t: t["updated"], reverse=True)


def create(name: str) -> dict:
    DIR.mkdir(parents=True, exist_ok=True)
    t = {"id": "tl_" + uuid.uuid4().hex[:10], "name": name.strip()[:60] or "Untitled edit", "rev": 1, "updated": _now(),
         "doc": {"format": "9:16", "crossfade": 0.3, "keep_sound": True, "clips": [], "music": None, "voices": [], "captions": [],
                 "supers": []}}
    _path(t["id"]).write_text(json.dumps(t))
    return t


def get(tid: str) -> dict:
    p = _path(tid)
    if not p.exists():
        raise KeyError(tid)
    return json.loads(p.read_text())


def delete(tid: str) -> None:
    _path(tid).unlink(missing_ok=True)


def _num(v, lo, hi, default=0.0) -> float:
    try:
        return min(hi, max(lo, float(v)))
    except (TypeError, ValueError):
        return default


def clean(doc: dict) -> dict:
    """The edit as sent by the page, kept to known fields and sane numbers."""
    clips = []
    for c in (doc.get("clips") or [])[:MAX_CLIPS]:
        src = str(c.get("source") or "")
        if not (src.startswith("job_") or src.startswith("as_")):
            continue
        a, b = _num(c.get("in"), 0, 3600), _num(c.get("out"), 0, 3600)
        if b - a < 0.2:
            continue
        clip = {"source": src, "in": round(a, 2), "out": round(b, 2), "label": str(c.get("label") or "")[:80]}
        # how this clip comes in from the one before ("" = the edit's own choice), and a picture's slow move
        if c.get("transition") in CUT_FX:
            clip["transition"] = c["transition"]
        if c.get("still"):
            clip.update(still=True, move=c.get("move") if c.get("move") in MOVES else "push", **{"in": 0.0, "out": round(min(b - a, STILL_MAX), 2)})
        clips.append(clip)
    m = doc.get("music") if isinstance(doc.get("music"), dict) and str(doc["music"].get("asset", "")).startswith("as_") else None
    music = {"asset": m["asset"], "volume": _num(m.get("volume"), 0, 2, 0.4), "label": str(m.get("label") or "")[:80],
             "start": round(_num(m.get("start"), 0, 3600), 2), "offset": round(_num(m.get("offset"), 0, 3600), 2),
             "duck": bool(m.get("duck", True))} if m else None
    voices = [{"asset": v["asset"], "start": _num(v.get("start"), 0, 3600), "volume": _num(v.get("volume"), 0, 2, 1.0),
               "label": str(v.get("label") or "")[:80], "seconds": _num(v.get("seconds"), 0, 600, 3.0)}
              for v in (doc.get("voices") or [])[:20] if isinstance(v, dict) and str(v.get("asset", "")).startswith("as_")]
    caps = []
    for c in (doc.get("captions") or [])[:400]:
        s, e = _num(c.get("start"), 0, 3600), _num(c.get("end"), 0, 3600)
        text = str(c.get("text") or "").strip()[:200]
        if text and e - s >= 0.2:
            caps.append({"start": round(s, 2), "end": round(e, 2), "text": text})
    sups = []
    for c in (doc.get("supers") or [])[:40]:
        s, e = _num(c.get("start"), 0, 3600), _num(c.get("end"), 0, 3600)
        text = str(c.get("text") or "").strip()[:120]
        if text and e - s >= 0.3:
            sups.append({"start": round(s, 2), "end": round(e, 2), "text": text,
                         "place": c.get("place") if c.get("place") in SUPER_PLACES else "middle"})
    return {"format": doc.get("format") if doc.get("format") in finishing.FORMATS else "9:16",
            "crossfade": _num(doc.get("crossfade"), 0, 1.5, 0.3), "keep_sound": bool(doc.get("keep_sound", True)),
            "transition": doc.get("transition") if doc.get("transition") in finishing.TRANSITIONS else "fade",
            "cap_style": doc.get("cap_style") if doc.get("cap_style") in ("clean", "box") else "clean",
            "cap_place": doc.get("cap_place") if doc.get("cap_place") in ("bottom", "middle", "top") else "bottom",
            "clips": clips, "music": music, "voices": voices, "captions": sorted(caps, key=lambda c: c["start"]),
            "supers": sorted(sups, key=lambda c: c["start"])}


def save(tid: str, name: str | None, doc: dict, rev: int) -> dict:
    with _lock:
        t = get(tid)
        if rev != t["rev"]:
            raise ValueError("This edit was changed in another window. Reload it to see the latest.")
        t.update(doc=clean(doc), rev=t["rev"] + 1, updated=_now(), name=(name or t["name"]).strip()[:60] or t["name"])
        _path(tid).write_text(json.dumps(t))
        return t


def add_clip(tid: str, source: str, label: str = "") -> dict:
    """Put a finished video at the end of an edit, whole (from 0 to its length), or a picture for 3 s."""
    p, secs = source_path(source)
    still = is_still(p)
    if still:
        secs = 3.0
    if secs < 0.2:
        raise ValueError("That video is too short to put on the timeline.")
    with _lock:
        t = get(tid)
        doc = clean(t["doc"])
        if len(doc["clips"]) >= MAX_CLIPS:
            raise ValueError(f"An edit holds at most {MAX_CLIPS} clips.")
        doc["clips"].append({"source": source, "in": 0, "out": round(secs, 2), "label": label[:80], **({"still": True} if still else {})})
        t.update(doc=clean(doc), rev=t["rev"] + 1, updated=_now())
        _path(tid).write_text(json.dumps(t))
        return t


_LENGTHS: dict = {}


def real_seconds(p: Path) -> float:
    """A video's measured length, kept per file and change time. The library's estimate (the length asked of the
    model) let a clip be trimmed past its real end: 5 s asked, 4.7 s made (2026-12-10)."""
    try:
        key = (str(p), p.stat().st_mtime)
    except OSError:
        return 0.0
    if key not in _LENGTHS:
        _LENGTHS[key] = media.probe(p).get("seconds") or 0.0
    return _LENGTHS[key]


def is_still(p: Path) -> bool:
    return p.suffix.lower() in STILL_EXT


def source_path(src: str) -> tuple[Path, float]:
    """A clip's file and length: a finished video job's output, an imported video, or a picture (a still holds for
    as long as it is set to, up to STILL_MAX)."""
    if src.startswith("job_"):
        j = store.get_job(src)
        if not j or j["status"] != "succeeded" or not j.get("output_path"):
            raise ValueError("A clip on the timeline isn't a finished video.")
        p = OUTPUTS / j["output_path"]
        ra = (j.get("inputs") or {}).get("result_asset") or {}
        if not p.suffix.lower() == ".mp4" and ra.get("id"):
            try:
                p = Path(assets.get(ra["id"])["path"])
            except Exception:  # noqa: BLE001
                pass
    else:
        a = assets.get(src)
        if a["kind"] not in ("video", "image"):
            raise ValueError("Only videos and pictures go on the video track.")
        p = Path(a["path"])
    if is_still(p):
        return p, STILL_MAX
    return p, real_seconds(p)


DEFAULT_XF = 0.3


def joins(doc: dict) -> list[tuple[str, float]]:
    """How each clip after the first comes in: (transition, seconds of overlap). A clip's own choice wins over the
    edit's; "cut" overlaps nothing. One length for every join, limited by the shortest clip, as before."""
    d = [c["out"] - c["in"] for c in doc["clips"]]
    if len(d) < 2:
        return []
    base = doc.get("crossfade") or 0
    xf = min(base or DEFAULT_XF, *(x / 3 for x in d))
    out = []
    for c in doc["clips"][1:]:
        fx = c.get("transition") or ""
        if not fx:
            fx = (doc.get("transition") or "fade") if base > 0 else "cut"
        out.append(("cut", 0.0) if fx == "cut" else (fx, round(xf, 3)))
    return out


def starts(doc: dict) -> list[float]:
    """Where each clip starts in the finished edit."""
    out, at = [], 0.0
    for i, c in enumerate(doc["clips"]):
        if i:
            at -= joins(doc)[i - 1][1]
        out.append(round(at, 3))
        at += c["out"] - c["in"]
    return out


def length(doc: dict) -> float:
    """How long the finished edit is: the trimmed clips, less the overlaps of the joins between them."""
    d = [c["out"] - c["in"] for c in doc["clips"]]
    if not d:
        return 0.0
    return round(sum(d) - sum(ov for _, ov in joins(doc)), 2)


def render(doc: dict, work: Path, brand_font: Path | None = None) -> tuple[Path, float, list[str]]:
    """Make the edit: trim each clip, join them in the shape with crossfades, then music and voice lines (music
    dips under voices), then captions. Returns (file, seconds, notes)."""
    doc = clean(doc)
    if not doc["clips"]:
        raise ValueError("Put at least one clip on the timeline.")
    size = finishing.FORMATS[doc["format"]]
    notes, parts = [], []
    for i, c in enumerate(doc["clips"]):
        src, secs = source_path(c["source"])
        a, b = min(c["in"], secs), min(c["out"], secs) if secs else c["out"]
        if b - a < 0.2:
            raise ValueError(f"Clip {i + 1} is trimmed to nothing.")
        if c["out"] > secs + 0.05 and secs:
            notes.append(f"Clip {i + 1} ends at {secs:.1f} s, earlier than its trim.")
        out = work / f"c{i:02d}.mp4"
        if is_still(src):
            still_clip(src, out, b - a, c.get("move") or "push", size)
            parts.append(out)
            continue
        subprocess.run(finishing.FF + ["-ss", f"{a:.3f}", "-to", f"{b:.3f}", "-i", str(src), "-c:v", "libx264", "-crf", "16",
                                       "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "48000", "-ac", "2", str(out)],
                       check=True, capture_output=True, timeout=600)
        if not media.probe(out).get("has_audio"):        # a silent clip gets silence, so clip sounds can join
            silent = work / f"c{i:02d}s.mp4"
            subprocess.run(finishing.FF + ["-i", str(out), "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-shortest",
                                           "-c:v", "copy", "-c:a", "aac", str(silent)], check=True, capture_output=True, timeout=300)
            out = silent
        parts.append(out)
    joined = work / "joined.mp4"
    js = joins(doc)
    total = finishing.sequence(parts, joined, size, doc["crossfade"], None, doc["keep_sound"],
                               transition=doc["transition"], joins=js)
    cur = joined
    layers = []
    if doc["music"]:
        a = assets.get(doc["music"]["asset"])
        m = doc["music"]
        layers.append({"path": a["path"], "kind": "music", "volume": m["volume"], "start": min(m["start"], max(0.0, total - 0.5)),
                       "offset": m["offset"]})
    for v in doc["voices"]:
        a = assets.get(v["asset"])
        layers.append({"path": a["path"], "kind": "voice", "volume": v["volume"], "start": v["start"], "offset": 0})
    if layers:
        mixed = work / "mixed.mp4"
        finishing.mix(cur, mixed, 1.0 if doc["keep_sound"] else 0.0, layers, not doc["music"] or doc["music"]["duck"])
        cur = mixed
    if doc["captions"]:
        cs = [(c["start"], min(c["end"], total), c["text"]) for c in doc["captions"] if c["start"] < total]
        text = " ".join(c[2] for c in cs)
        font, why = voice.caption_font(text, brand_font, voice.lang_of(text))
        if why:
            notes.append(why)
        burned = work / "captions.mp4"
        # clear of the product while each caption shows, as in a finished film: Timeline captions sat across it
        # (2026-12-12)
        avoid = voice.product_spans(cs, timeline_path(doc, size))
        if cs and voice.burn(cur, cs, burned, size, font, style=doc["cap_style"], place=doc["cap_place"], avoid=avoid):
            cur = burned
        elif cs:
            notes.append("Captions couldn't be drawn on this computer; the SRT file has them.")
        (work / "captions.srt").write_text(voice.srt(cs), encoding="utf-8")
    sups = [s for s in doc["supers"] if s["start"] < total]
    if sups:
        font, why = voice.caption_font(" ".join(s["text"] for s in sups), brand_font, voice.lang_of(sups[0]["text"]))
        if why and why not in notes:
            notes.append(why)
        titled = work / "supers.mp4"
        try:
            subprocess.run(finishing.FF + ["-i", str(cur), "-vf", supers_filter(sups, work / "supers.ass", size, font, total),
                                           "-c:a", "copy", "-movflags", "+faststart", str(titled)],
                           check=True, capture_output=True, timeout=900)
            cur = titled
        except (subprocess.CalledProcessError, FileNotFoundError):
            notes.append("Supers couldn't be drawn on this computer.")
    return cur, total, notes


def still_clip(img: Path, out: Path, secs: float, move: str, size: tuple[int, int]) -> None:
    """A picture as a clip of secs seconds, with silence, at the picture's own shape (the join fits it to the edit's
    shape like any clip). push: a slow move in; pull: a slow move out; none: it holds."""
    from PIL import Image
    with Image.open(img) as im:
        iw, ih = im.size
    k = min(1.0, 1920 / max(iw, ih))
    w, h = max(2, int(iw * k) // 2 * 2), max(2, int(ih * k) // 2 * 2)
    n = max(1, round(secs * 24))
    if move in ("push", "pull"):
        z = f"1+0.08*on/{n}" if move == "push" else f"1.08-0.08*on/{n}"
        vf = (f"scale={w * 2}:{h * 2},zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={n}:s={w}x{h}:fps=24,"
              "format=yuv420p")
        src = ["-i", str(img)]
    else:
        vf = f"scale={w}:{h},fps=24,format=yuv420p"
        src = ["-loop", "1", "-t", f"{secs:.3f}", "-i", str(img)]
    subprocess.run(finishing.FF + src + ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-vf", vf, "-t", f"{secs:.3f}",
                                         "-c:v", "libx264", "-crf", "16", "-c:a", "aac", "-ar", "48000", "-ac", "2", str(out)],
                   check=True, capture_output=True, timeout=600)


def supers_filter(sups: list, ass: Path, size: tuple[int, int], font: Path | None, total: float) -> str:
    """Supers: large titles over the picture (a name, an offer, a line of the story), fading in and out. Middle,
    under the top edge, or a lower third clear of the apps' bottom bar."""
    w, h = size
    fs = round(min(w, h) * 0.085)
    family = voice._family(font) if font else "Arial"
    al = {"middle": 5, "top": 8, "lower": 2}
    mg = {"middle": 0, "top": round(h * (0.14 if h > w else 0.08)), "lower": round(h * (0.24 if h > w else 0.12))}
    ts = lambda x: voice._ts(x, ".")[1:-1]
    clean = lambda t: voice.ass_text(t.replace("{", "(").replace("}", ")"))
    events = "\n".join(f"Dialogue: 0,{ts(s['start'])},{ts(min(s['end'], total))},Super,,0,0,{mg[s['place']]},,"
                        f"{{\\an{al[s['place']]}\\fad(250,250)}}{clean(s['text'])}" for s in sups)
    ass.write_text(f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, Alignment, MarginL, MarginR, MarginV, BorderStyle, Outline, Shadow
Style: Super,{family},{fs},&H00FFFFFF,&H64000000,&H64000000,-1,5,{round(w * 0.08)},{round(w * 0.08)},0,1,{max(2, fs // 16)},{max(2, fs // 18)}

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
{events}
""", encoding="utf-8")
    return f"subtitles={voice._esc(ass)}" + (f":fontsdir={voice._esc(font.parent)}" if font else "")


def timeline_path(doc: dict, size: tuple[int, int]) -> list | None:
    """The product's path through the edit, in the edit's frame: each clip's own track (camera moves made here or the
    motion check), trimmed, shifted to where the clip sits, and fitted the way the edit fits it (whole picture on a
    blurred fill). Clips without a track add nothing, so captions there go where the style puts them."""
    from .recipes.finish import _clip_track
    W, H = size
    out = []
    for c, start in zip(doc["clips"], starts(doc)):
        a, b = float(c["in"]), float(c["out"])
        if c["source"].startswith("job_"):
            j = store.get_job(c["source"])
            track = (_clip_track(j) or []) if j else []
            if track:
                pr = media.probe(OUTPUTS / j["output_path"])
                sw, sh = pr.get("width") or W, pr.get("height") or H
                s = min(W / sw, H / sh)
                fw, fh = sw * s, sh * s
                ox, oy = (W - fw) / 2 / W, (H - fh) / 2 / H
                kx, ky = fw / W, fh / H
                for x in track:
                    bx = x.get("box")
                    if bx and a <= x["t"] <= b:
                        out.append((start + x["t"] - a, [ox + bx[0] * kx, oy + bx[1] * ky, ox + bx[2] * kx, oy + bx[3] * ky]))
    return sorted(out, key=lambda p: p[0]) or None


def work_dir() -> Path:
    return Path(tempfile.mkdtemp(prefix="tl_"))


def peaks(path: Path, per_second: int = 20, most: int = 2400) -> dict:
    """How loud a sound is over time, for drawing its waveform on the track: `per_second` values a second (fewer for
    a long file), each the loudest sample in its slice, 0..1. Kept next to the file so it is measured once."""
    import numpy as np
    cache = Path(str(path) + ".peaks.json")
    if cache.exists() and cache.stat().st_mtime >= path.stat().st_mtime:
        return json.loads(cache.read_text())
    # 2,000 samples a second is plenty for a drawn waveform; at 8,000 an hour of sound took about 0.3 GB to measure
    # (2026-12-11)
    rate = 2000
    raw = subprocess.run(finishing.FF + ["-i", str(path), "-vn", "-ac", "1", "-ar", str(rate), "-f", "s16le", "-"],
                         check=True, capture_output=True, timeout=300).stdout
    x = np.abs(np.frombuffer(raw, dtype=np.int16).astype(np.float32)) / 32768.0
    del raw
    secs = len(x) / rate
    n = max(1, min(most, int(secs * per_second)))
    step = max(1, len(x) // n)
    v = [float(x[i * step:(i + 1) * step].max()) if len(x[i * step:(i + 1) * step]) else 0.0 for i in range(n)]
    top = max(v) if v and max(v) > 0 else 1.0
    out = {"seconds": round(secs, 2), "peaks": [round(p / top, 3) for p in v]}
    cache.write_text(json.dumps(out))
    return out
