"""Voiceover finishing: a script that fits the film, brand names said right, captions, and level loudness.

- fit: how long a script takes to say (words or Korean syllables per second, plus pauses) against the film's
  length, and the voice speed that would fit it (the voice model takes 0.7-1.2). Checked before paying.
- pronounce: the brand kit's pronunciation lines ("Thorne & Vale = Thorn and Vale") are applied to what the
  voice reads, never to the captions.
- captions: the script split into short two-line cues, timed across the voice's real length; SRT, and
  burned into the picture with the brand font, kept above the platform's bottom bar.
- loudness: the final mix is measured and set to -14 LUFS integrated, -1 dBTP (two passes, linear), the level
  social platforms play at, so nothing is turned down or sounds weak next to other ads.
"""
import json
import re
import subprocess
from pathlib import Path

HANGUL = re.compile(r"[가-힣]")
RATE = {"en": 2.6, "ko": 5.6}          # words per second (English), syllables per second (Korean), calm ad read
PAUSE = 0.28                           # seconds per sentence or comma break
TARGET_LUFS, TARGET_TP = -14.0, -1.0
FF = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]


def lang_of(text: str) -> str:
    return "ko" if len(HANGUL.findall(text)) > len(text) * 0.2 else "en"


def spoken_seconds(text: str, lang: str | None = None) -> float:
    lang = lang or lang_of(text)
    units = len(HANGUL.findall(text)) if lang == "ko" else len(re.findall(r"[A-Za-z0-9'’&]+", text))
    pauses = len(re.findall(r"[.!?,;:—…]+", text))
    return round(units / RATE[lang] + pauses * PAUSE, 1)


def fit(text: str, seconds: float, lang: str | None = None, lead: float = 0.4, tail: float = 0.8) -> dict:
    """Does the script fit the film? Leaves a little air before the first word and after the last."""
    lang = lang or lang_of(text)
    need = spoken_seconds(text, lang)
    room = max(0.5, seconds - lead - tail)
    speed = round(need / room, 2) if room else 9
    out = {"spoken": need, "room": round(room, 1), "lang": lang, "speed": None, "level": "ok"}
    if speed <= 1.0:
        out["text"] = f"About {need:.1f} s to say; fits the {seconds:.0f} s film at a natural pace."
    elif speed <= 1.15:
        out.update(speed=speed, level="check",
                   text=f"About {need:.1f} s to say for {room:.1f} s of room: read at {speed:.2f}x speed to fit, or trim a little.")
    else:
        unit = "syllables" if lang == "ko" else "words"
        n = len(HANGUL.findall(text)) if lang == "ko" else len(re.findall(r"[A-Za-z0-9'’&]+", text))
        cut = max(1, round(n - n * room / need))
        out.update(level="warn", text=f"About {need:.1f} s to say but only {room:.1f} s of room: cut about {cut} {unit}, "
                                      "or make the film longer. Faster than 1.15x sounds rushed.")
    return out


def parse_dict(lines: str | None) -> list[tuple[str, str]]:
    out = []
    for line in (lines or "").splitlines():
        if "=" in line:
            a, b = line.split("=", 1)
            if a.strip() and b.strip():
                out.append((a.strip(), b.strip()))
    return out


def pronounce(text: str, lines: str | None) -> str:
    """What the voice reads: brand words replaced by how they are said (whole words, any case)."""
    for a, b in sorted(parse_dict(lines), key=lambda x: -len(x[0])):
        text = re.sub(r"(?<![\w])" + re.escape(a) + r"(?![\w])", b, text, flags=re.I)
    return text


def cues(text: str, start: float, dur: float, max_chars: int = 34) -> list[tuple[float, float, str]]:
    """Two-line caption cues timed across [start, start + dur] by length."""
    words = text.split()
    chunks, cur = [], []
    for w in words:
        trial = " ".join(cur + [w])
        if cur and (len(trial) > max_chars * 2 or re.search(r"[.!?]$", cur[-1])):
            chunks.append(cur)
            cur = [w]
        else:
            cur.append(w)
    if cur:
        chunks.append(cur)
    lines = []
    for c in chunks:                    # break into two balanced lines
        s = " ".join(c)
        if len(s) > max_chars:
            best = min(range(1, len(c)), key=lambda k: abs(len(" ".join(c[:k])) - len(" ".join(c[k:]))))
            s = " ".join(c[:best]) + "\n" + " ".join(c[best:])
        lines.append(s)
    total = sum(len(x) for x in lines) or 1
    out, t = [], start
    for s in lines:
        d = dur * len(s) / total
        out.append((round(t, 2), round(t + d, 2), s))
        t += d
    return out


def _ts(t: float, sep: str = ",") -> str:
    h, r = divmod(t, 3600)
    m, s = divmod(r, 60)
    return f"{int(h):02d}:{int(m):02d}:{int(s):02d}{sep}{int(round((s - int(s)) * 1000)):03d}"


def srt(cs: list[tuple[float, float, str]]) -> str:
    return "\n".join(f"{i}\n{_ts(a)} --> {_ts(b)}\n{t}\n" for i, (a, b, t) in enumerate(cs, 1))


def _ass_colour(hex_: str) -> str:
    h = hex_.lstrip("#")
    return f"&H00{h[4:6]}{h[2:4]}{h[0:2]}".upper()


def burn(video: Path, cs: list, out: Path, size: tuple[int, int], font: Path | None, ink: str = "#ffffff",
         box: str = "#000000") -> bool:
    """Burn captions in with the brand font, above the bottom 20% where apps put their own bar. False when
    this ffmpeg can't draw subtitles (the SRT is still made)."""
    w, h = size
    fs = max(18, round(min(w, h) * 0.05))
    margin = round(h * (0.2 if h > w else 0.08))
    name = "Caption"
    ass = out.with_suffix(".ass")
    family = _family(font) if font else "Arial"
    events = "\n".join(f"Dialogue: 0,{_ts(a, '.')[1:-1]},{_ts(b, '.')[1:-1]},{name},,0,0,0,,{t.replace(chr(10), r'\\N')}" for a, b, t in cs)
    ass.write_text(f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, Alignment, MarginL, MarginR, MarginV, BorderStyle, Outline, Shadow
Style: {name},{family},{fs},{_ass_colour(ink)},{_ass_colour(box)},&H80000000,0,2,{round(w * 0.08)},{round(w * 0.08)},{margin},1,{max(2, fs // 12)},0

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
{events}
""", encoding="utf-8")
    vf = f"subtitles={_esc(ass)}" + (f":fontsdir={_esc(font.parent)}" if font else "")
    try:
        subprocess.run(FF + ["-i", str(video), "-vf", vf, "-c:a", "copy", "-movflags", "+faststart", str(out)],
                       check=True, capture_output=True, timeout=900)
        return True
    except (subprocess.CalledProcessError, FileNotFoundError):
        return False


def _esc(p: Path) -> str:
    return str(p).replace("\\", "/").replace(":", r"\:").replace("'", r"\'")


def _family(font: Path) -> str:
    try:
        from PIL import ImageFont
        return ImageFont.truetype(str(font), 20).getname()[0]
    except Exception:  # noqa: BLE001
        return "Arial"


def loudness(path: Path) -> dict | None:
    """Integrated loudness (LUFS) and true peak (dBTP) of a file's sound."""
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-af",
                        f"loudnorm=I={TARGET_LUFS}:TP={TARGET_TP}:LRA=11:print_format=json", "-f", "null", "-"],
                       capture_output=True, text=True, timeout=600)
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", r.stderr, re.S)
    if not m:
        return None
    d = json.loads(m.group(0))
    return {k: float(d[k]) for k in ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset")}


def normalise(video: Path, out: Path) -> dict:
    """Set the sound to -14 LUFS / -1 dBTP in two passes (linear gain, no pumping). Returns before/after."""
    before = loudness(video)
    if not before or before["input_i"] < -70:
        raise RuntimeError("The film has no sound to level.")
    af = (f"loudnorm=I={TARGET_LUFS}:TP={TARGET_TP}:LRA=11:measured_I={before['input_i']}:measured_TP={before['input_tp']}:"
          f"measured_LRA={before['input_lra']}:measured_thresh={before['input_thresh']}:offset={before['target_offset']}:linear=true")
    subprocess.run(FF + ["-i", str(video), "-af", af, "-ar", "48000", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                         "-movflags", "+faststart", str(out)], check=True, capture_output=True, timeout=900)
    after = loudness(out)
    return {"before": round(before["input_i"], 1), "after": round(after["input_i"], 1) if after else None,
            "peak": round(after["input_tp"], 1) if after else None}


def loudness_check(level: dict) -> dict:
    a = level.get("after")
    ok = a is not None and abs(a - TARGET_LUFS) <= 1.0 and (level.get("peak") or 0) <= TARGET_TP + 0.5
    return {"level": "ok" if ok else "warn",
            "text": f"Sound level {a} LUFS (target {TARGET_LUFS:.0f}), peak {level.get('peak')} dBTP." if ok
            else f"Sound level came out at {a} LUFS, peak {level.get('peak')} dBTP: platforms will turn it {'down' if (a or 0) > TARGET_LUFS else 'up'}."}
