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

HANGUL = re.compile(r"[\uac00-\ud7a3]")
KANA = re.compile(r"[぀-ヿ]")
HAN = re.compile(r"[一-鿿]")
WORD = re.compile(r"[A-Za-zÀ-ÿ0-9'’&]+")
# what is counted, and how many per second in a calm ad read
LANGS = {"en": ("words", 2.6), "ko": ("syllables", 5.6), "ja": ("characters", 7.0), "zh": ("characters", 4.8),
         "es": ("words", 2.7), "fr": ("words", 2.7), "de": ("words", 2.3), "it": ("words", 2.7), "pt": ("words", 2.6)}
LANG_NAMES = {"en": "English", "ko": "Korean", "ja": "Japanese", "zh": "Chinese", "es": "Spanish", "fr": "French",
              "de": "German", "it": "Italian", "pt": "Portuguese"}
LINE_CHARS = {"ko": 18, "ja": 16, "zh": 16}       # caption line length; Latin scripts 34
KO_FONT = Path(__file__).parent / "fonts" / "Pretendard-Regular.otf"      # bundled (OFL): the same Korean everywhere
KO_FONT_BOLD = Path(__file__).parent / "fonts" / "Pretendard-Bold.otf"
CJK_FONTS = {   # fonts that carry the script: the bundled Korean face, then macOS, Windows and common Linux ones
    "ko": [str(KO_FONT), "/System/Library/Fonts/AppleSDGothicNeo.ttc", "C:/Windows/Fonts/malgun.ttf",
           "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", "/usr/share/fonts/truetype/nanum/NanumGothic.ttf"],
    "ja": ["/System/Library/Fonts/ヒラギノ角ゴシック W3.ttc", "/System/Library/Fonts/Hiragino Sans GB.ttc",
           "C:/Windows/Fonts/YuGothM.ttc", "C:/Windows/Fonts/meiryo.ttc",
           "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", "/usr/share/fonts/opentype/ipafont-gothic/ipag.ttf",
           "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"],
    "zh": ["/System/Library/Fonts/PingFang.ttc", "/System/Library/Fonts/STHeiti Light.ttc", "C:/Windows/Fonts/msyh.ttc",
           "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"],
}
PAUSE = 0.28                           # seconds per sentence or comma break
TARGET_LUFS, TARGET_TP = -14.0, -1.0
FF = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]


def script_of(text: str) -> str:
    """The script a font must carry for these words: any Hangul needs a Korean font, whatever share of the text it
    is. Deciding by the main language drew a Korean headline over an English sub line and button as empty boxes
    (2026-12-11)."""
    if HANGUL.search(text):
        return "ko"
    if KANA.search(text):
        return "ja"
    if HAN.search(text):
        return "zh"
    return "en"


def lang_of(text: str) -> str:
    if len(HANGUL.findall(text)) > len(text) * 0.2:
        return "ko"
    if KANA.search(text):
        return "ja"
    if len(HAN.findall(text)) > len(text) * 0.2:
        return "zh"
    return "en"


def _units(text: str, lang: str) -> int:
    kind = LANGS.get(lang, LANGS["en"])[0]
    if kind == "syllables":
        return len(HANGUL.findall(text)) + len(WORD.findall(HANGUL.sub(" ", text)))
    if kind == "characters":
        return len(KANA.findall(text)) + len(HAN.findall(text)) + len(WORD.findall(text))
    return len(WORD.findall(text))


def spoken_seconds(text: str, lang: str | None = None) -> float:
    lang = lang or lang_of(text)
    pauses = len(re.findall(r"[.!?,;:—…。、！？，]+", text))
    return round(_units(text, lang) / LANGS.get(lang, LANGS["en"])[1] + pauses * PAUSE, 1)


def fit(text: str, seconds: float, lang: str | None = None, lead: float = 0.4, tail: float = 0.8) -> dict:
    """Does the script fit the film? Leaves a little air before the first word and after the last."""
    lang = lang if lang in LANGS else lang_of(text)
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
        unit = LANGS[lang][0]
        n = _units(text, lang)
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


def script_cues(text: str, start: float, dur: float) -> list[tuple[float, float, str]]:
    """Captions from a pasted script over [start, start + dur]: every line break starts a new caption, and long lines
    are split by length and sentence ends (Korean ad copy without full stops became one caption for the whole video,
    2026-12-11). Time is shared by length."""
    paras = [p.strip() for p in re.split(r"\n+", text or "") if p.strip()]
    if not paras or dur <= 0:
        return []
    total = sum(len(p) + 4 for p in paras)
    out, at = [], start
    for p in paras:
        d = dur * (len(p) + 4) / total
        out += cues(p, at, d)
        at += d
    return out


def cues(text: str, start: float, dur: float, max_chars: int | None = None, lang: str | None = None) -> list[tuple[float, float, str]]:
    """Two-line caption cues timed across [start, start + dur] by length."""
    lang = lang or lang_of(text)
    max_chars = max_chars or LINE_CHARS.get(lang, 34)
    if lang in ("ja", "zh"):            # no spaces: break after punctuation, else by length
        parts = [w for w in re.split(r"(?<=[。、！？，,.!?])", text.replace(" ", "")) if w]
        words = [w[i:i + max_chars] for w in parts for i in range(0, len(w), max_chars)]
        sep = ""
    else:
        words = text.split()
        sep = " "
    chunks, cur = [], []
    for w in words:
        trial = sep.join(cur + [w])
        if cur and (len(trial) > max_chars * 2 or re.search(r"[.!?。！？]$", cur[-1])):
            chunks.append(cur)
            cur = [w]
        else:
            cur.append(w)
    if cur:
        chunks.append(cur)
    lines = []
    for c in chunks:                    # break into two balanced lines
        s = sep.join(c)
        if len(s) > max_chars and len(c) > 1:
            best = min(range(1, len(c)), key=lambda k: abs(len(sep.join(c[:k])) - len(sep.join(c[k:]))))
            s = sep.join(c[:best]) + "\n" + sep.join(c[best:])
        elif len(s) > max_chars:
            s = s[:len(s) // 2] + "\n" + s[len(s) // 2:]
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


def ass_text(t: str) -> str:
    """A caption line for the subtitle file: a line break is one backslash and N. A raw string doubled the
    backslash and burned "and\\" into the film (2026-12-08)."""
    return t.replace("\n", "\\N")


def burn(video: Path, cs: list, out: Path, size: tuple[int, int], font: Path | None, ink: str = "#ffffff",
         box: str = "#000000", safe: tuple[float, float, float] | None = None, style: str = "clean",
         place: str = "bottom", avoid=None) -> bool:
    """Burn captions in with the brand font, above the bottom 20% where apps put their own bar. safe: (bottom, left,
    right) shares of the frame the captions keep clear of (TikTok's buttons on the right, its caption at the bottom).
    False when this ffmpeg can't draw subtitles (the SRT is still made)."""
    vf = caption_filter(cs, out.with_suffix(".ass"), size, font, ink, box, safe, style=style, place=place, avoid=avoid)
    try:
        subprocess.run(FF + ["-i", str(video), "-vf", vf, "-c:a", "copy", "-movflags", "+faststart", str(out)],
                       check=True, capture_output=True, timeout=900)
        return True
    except (subprocess.CalledProcessError, FileNotFoundError):
        return False


CAPTION_STYLES = ("clean", "box", "words")


def caption_filter(cs: list, ass: Path, size: tuple[int, int], font: Path | None, ink: str = "#ffffff",
                   box: str = "#000000", safe: tuple[float, float, float] | None = None, style: str = "clean",
                   accent: str = "#ffd400", avoid: tuple[float, float] | None = None, place: str = "bottom") -> str:
    """The subtitle file for these captions and the ffmpeg filter that draws it, so a clip can be cut, framed and
    captioned in one encode (a vertical clip used to be encoded twice).

    style: "clean" white with a dark outline; "box" the text on a solid box (box colour, ink chosen to read on it);
    "words" a few words at a time, bold and capitalised, the word being said in the accent colour. For "words" each
    caption is (start, end, [(word start, word end, word), ...])."""
    w, h = size
    fs = max(18, round(min(w, h) * (0.06 if safe else 0.05)))
    margin = round(h * (safe[0] if safe else (0.2 if h > w else 0.08)))
    side_l, side_r = (round(w * safe[1]), round(w * safe[2])) if safe else (round(w * 0.08), round(w * 0.08))
    name = "Caption"
    family = _family(font) if font else "Arial"
    line = lambda a, b, t: f"Dialogue: 0,{_ts(a, '.')[1:-1]},{_ts(b, '.')[1:-1]},{name},,0,0,0,,{t}"
    clean = lambda t: ass_text(t.replace("{", "(").replace("}", ")"))
    bold, border, outline, shadow, back = 0, 1, max(2, fs // 12), 0, "&H80000000"
    if style == "box":
        ink = "#000000" if _light(box) else "#ffffff"
        border, outline, back = 3, max(6, fs // 4), _ass_colour(box)
    by_word = style == "words" and cs and isinstance(cs[0][2], list)
    if by_word:
        fs, bold, outline, shadow = round(fs * 1.3), -1, max(4, fs // 8), 2
    align = 2
    if place == "middle":                        # centred on the frame (ASS 5 ignores the vertical margin)
        align = 5
    elif place == "top":                         # under the top edge, clear of the apps' status bar
        align, margin = 8, round(h * (0.12 if h > w else 0.06))
    def placed(av):
        """(alignment, vertical margin) clear of av = (top, bottom) as shares of the frame: below it when there is
        room above the apps' bottom band, else above it. A face's box ends above the chin; captions sat on it."""
        al, mg = align, margin
        if not av or place != "bottom":
            return al, mg
        block, pad, floor = fs * 2.6 / h, 0.02, 1 - (safe[0] if safe else 0.08)
        top, bottom = av
        bottom += (bottom - top) * 0.15
        if not (floor - block > bottom + pad or floor < top - pad):        # the usual place overlaps it
            if bottom + pad + block <= floor:
                mg = round(h * (1 - (bottom + pad + block)))
            elif top - pad - block >= 0.1:
                al, mg = 8, round(h * (top - pad - block))
        return al, mg
    # avoid: one (top, bottom) for the whole clip (a speaker's face, 2026-12-10), or one per caption (where the
    # product is while that caption shows: captions sat across the mug in the finished film, 2026-12-11)
    per = avoid if isinstance(avoid, list) else None
    if avoid and not per:
        align, margin = placed(avoid)

    def event(a, b, t, i):
        """One caption line; with a place per caption, its own alignment and margin when they differ from the style's."""
        if not per or i >= len(per) or per[i] is None:
            return line(a, b, t)
        al, mg = placed(per[i])
        tag = "{\\an%d}" % al if al != align else ""
        return f"Dialogue: 0,{_ts(a, '.')[1:-1]},{_ts(b, '.')[1:-1]},{name},,0,0,{mg if mg != margin else 0},,{tag}{t}"
    if by_word:
        events = []
        for a, b, words in cs:
            for k, (ws, we, _) in enumerate(words):
                start = a if k == 0 else ws
                end = words[k + 1][0] if k + 1 < len(words) else b
                text = " ".join((f"{{\\1c{_ass_colour(accent)}&}}" + clean(x.strip().upper()) + "{\\1c&HFFFFFF&}") if i == k
                                else clean(x.strip().upper()) for i, (_, _, x) in enumerate(words))
                events.append(line(start, max(end, start + 0.05), text))
        events = "\n".join(events)
    else:
        events = "\n".join(event(a, b, clean(t if isinstance(t, str) else " ".join(x for _, _, x in t)), i)
                           for i, (a, b, t) in enumerate(cs))
    ass.write_text(f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, Alignment, MarginL, MarginR, MarginV, BorderStyle, Outline, Shadow
Style: {name},{family},{fs},{_ass_colour(ink)},{_ass_colour(box) if style != "box" else back},{back},{bold},{align},{side_l},{side_r},{margin},{border},{outline},{shadow}

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
{events}
""", encoding="utf-8")
    return f"subtitles={_esc(ass)}" + (f":fontsdir={_esc(font.parent)}" if font else "")


def _light(hex_: str) -> bool:
    h = (hex_ or "#000000").lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return 0.299 * r + 0.587 * g + 0.114 * b > 150


def covers(font: Path, text: str) -> bool:
    """Does the font have a glyph for every letter of the text? (A missing glyph draws as an empty box.)"""
    from PIL import Image, ImageDraw, ImageFont
    try:
        f = ImageFont.truetype(str(font), 40)
    except Exception:  # noqa: BLE001
        return False

    def glyph(ch):
        im = Image.new("L", (64, 64))
        ImageDraw.Draw(im).text((8, 4), ch, font=f, fill=255)
        return im.tobytes()
    blank = glyph("￿")
    for ch in {c for c in text if not c.isspace() and ord(c) > 0x2000}:
        g = glyph(ch)
        if g == blank or not any(g):
            return False
    return True


def caption_font(text: str, preferred: Path | None, lang: str | None = None) -> tuple[Path | None, str]:
    """The brand font when it has every letter; otherwise a system font for the script, and why."""
    if preferred and covers(preferred, text):
        return preferred, ""
    lang = lang or script_of(text)
    name = LANG_NAMES.get(lang, lang)
    for p in CJK_FONTS.get(lang, []):
        if Path(p).exists():
            return Path(p), f"The brand font has no {name} letters; captions use {Path(p).stem}."
    if lang in CJK_FONTS:
        import shutil
        if shutil.which("fc-match"):
            r = subprocess.run(["fc-match", "-f", "%{file}", f":lang={lang}"], capture_output=True, text=True)
            if r.returncode == 0 and Path(r.stdout).exists():
                return Path(r.stdout), f"The brand font has no {name} letters; captions use {Path(r.stdout).stem}."
        return None, f"No font with {name} letters on this computer: captions would show empty boxes, so only the SRT file is made."
    return preferred, ""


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
            else (f"Sound level came out at {a} LUFS, peak {level.get('peak')} dBTP: louder than the target, so platforms will turn it down."
                  if (a or 0) > TARGET_LUFS else
                  f"Sound level came out at {a} LUFS (target {TARGET_LUFS:.0f}): its peaks are already near the top, so it "
                  f"plays a little quieter than most videos. YouTube and most apps turn loud videos down but never turn "
                  f"quiet ones up.")}


TRANSLATE_SCHEMA = {
    "type": "object",
    "properties": {"versions": {"type": "array", "items": {
        "type": "object", "properties": {"lang": {"type": "string"}, "script": {"type": "string"}},
        "required": ["lang", "script"], "additionalProperties": False}}},
    "required": ["versions"], "additionalProperties": False,
}
USD_PER_TRANSLATE = 0.02


def translate(text: str, langs: list[str], seconds: float, keep: list[str] | None = None) -> list[dict]:
    """Voiceover scripts in other languages (Claude), written to be said in about the same time, brand names kept."""
    import os
    import anthropic
    from . import review
    langs = [l for l in langs if l in LANGS][:5]
    if not langs:
        raise ValueError("Pick a language.")
    names = ", ".join(f"{LANG_NAMES[l]} ({l})" for l in langs)
    prompt = (f"Translate this advertising voiceover for a {seconds:.0f}-second film into {names}. Write it to be spoken "
              "naturally by a native voice actor in about the same time as the original, as a local copywriter would, not "
              "word for word. Keep brand and product names exactly as written"
              + (f" ({', '.join(keep)})" if keep else "")
              + ". Do not add claims, numbers or promises that are not in the original. Original:\n" + text)
    from . import egress
    client = egress.claude("voiceover translation", chars=len(text), usd=USD_PER_TRANSLATE)
    try:
        resp = client.beta.messages.create(
            model=review.MODEL, max_tokens=4000,
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",
            output_config={"effort": "medium", "format": {"type": "json_schema", "schema": TRANSLATE_SCHEMA}},
            messages=[{"role": "user", "content": prompt}],
        )
    except anthropic.APIError as e:
        raise RuntimeError(f"Translation failed: {e}") from e
    if resp.stop_reason == "refusal":
        raise RuntimeError("The translator declined this script.")
    data = json.loads(next((b.text for b in resp.content if b.type == "text"), "{}"))
    return [v for v in data.get("versions", []) if v.get("lang") in langs and v.get("script", "").strip()]


# Voice tuning: the same recording shaped on this computer (free), from a few plain settings. Asked for after
# a hand-tuned "calm, close, whispering" version of the British narrator worked (2026-12-08).
TUNE_RANGE = {             # setting: (lowest, highest, neutral)
    "warmth": (-3.0, 4.0, 0.0),      # dB around 180 Hz: body, closeness to the mic
    "presence": (-4.0, 3.0, 0.0),    # dB around 3.5 kHz: edge and clarity (down: softer, more intimate)
    "air": (-3.0, 5.0, 0.0),         # dB above 9 kHz: breath
    "deess": (0.0, 1.0, 0.0),        # softens s sounds
    "compress": (0.0, 2.0, 0.0),     # evens the voice out, makes it feel nearer
    "room": (0.0, 0.3, 0.0),         # a small room around the voice
    "speed": (0.85, 1.15, 1.0),      # slower or faster, same pitch
    "pitch": (-2.0, 2.0, 0.0),       # semitones, same speed
    "music": (0.0, 0.6, 0.35),       # music level under the voice
}
TUNE_PRESETS = {
    "natural": {},
    "close": {"warmth": 2.5, "presence": -1.5, "air": 3.0, "deess": 0.5, "compress": 1.0, "room": 0.12, "music": 0.22},
    "bright": {"presence": 2.0, "air": 2.0, "compress": 0.5, "music": 0.3},
    "radio": {"warmth": 3.0, "presence": 1.5, "compress": 1.5, "music": 0.25},
}
TONES = TUNE_PRESETS                                  # older name
MUSIC_UNDER = {k: v.get("music", 0.35) for k, v in TUNE_PRESETS.items()}


def tune_settings(settings: dict | None) -> dict:
    """A preset name and/or settings -> every setting, clamped to its range."""
    settings = dict(settings or {})
    out = {k: r[2] for k, r in TUNE_RANGE.items()}
    out.update(TUNE_PRESETS.get(settings.pop("preset", None) or "natural", {}))
    for k, v in settings.items():
        if k in TUNE_RANGE and v is not None:
            lo, hi, _ = TUNE_RANGE[k]
            out[k] = max(lo, min(hi, float(v)))
    return out


def tune_filter(st: dict) -> str:
    f = ["highpass=f=70"]
    if st["warmth"]:
        f.append(f"equalizer=f=180:t=q:w=1.0:g={st['warmth']:.2f}")
        if st["warmth"] > 1:
            f.append("equalizer=f=450:t=q:w=1.2:g=-2")    # keep it warm, not boxy
    if st["deess"]:
        f.append(f"deesser=i={st['deess']:.2f}:m=0.5:f=0.45")
    if st["presence"]:
        f.append(f"equalizer=f=3500:t=q:w=1.5:g={st['presence']:.2f}")
    if st["air"]:
        f.append(f"highshelf=f=9000:g={st['air']:.2f}")
    if st["compress"]:
        f.append(f"acompressor=threshold={0.12 / (1 + st['compress']):.3f}:ratio={2 + st['compress']:.2f}:attack=8:release=120:makeup=2")
    if st["pitch"]:
        k = 2 ** (st["pitch"] / 12)
        f.append(f"asetrate=44100*{k:.5f},aresample=44100,atempo={1 / k:.5f}")
    if abs(st["speed"] - 1) > 1e-3:
        f.append(f"atempo={st['speed']:.3f}")
    if st["room"]:
        f.append(f"aecho=0.8:0.5:18:{st['room']:.3f}")
    return ",".join(f)


def tune(src: Path, out: Path, settings: dict | None, seconds: float | None = None) -> Path:
    """Shape a voice recording; with seconds, only the start (a quick preview)."""
    st = tune_settings(settings)
    cut = ["-t", f"{seconds:.2f}"] if seconds else []
    subprocess.run(FF + ["-i", str(src), *cut, "-af", "aresample=44100," + tune_filter(st), "-c:a", "libmp3lame", "-q:a", "2",
                         str(out)], check=True, capture_output=True, timeout=300)
    return out


def tone(src: Path, out: Path, name: str) -> Path:
    if name not in TUNE_PRESETS:
        raise ValueError(f"Unknown voice tone: {name}.")
    return tune(src, out, {"preset": name})


def product_spans(cs: list, path: list | None) -> list | None:
    """For each caption, the product's top and bottom (shares of the frame) while it shows, from the film's product
    path [(t, [x0, y0, x1, y1], ...)], so it can be placed clear of it. None without a path."""
    if not path:
        return None
    out = []
    for a, b, *_ in cs:
        boxes = [p[1] for p in path if a - 0.25 <= p[0] <= b + 0.25]
        if not boxes:                              # the nearest point when none falls inside, if it is close
            near = min(path, key=lambda p: min(abs(p[0] - a), abs(p[0] - b)))
            if min(abs(near[0] - a), abs(near[0] - b)) > 1.0:
                out.append(None)                   # no product known here (a clip without a track): the style decides
                continue
            boxes = [near[1]]
        out.append((min(x[1] for x in boxes), max(x[3] for x in boxes)))
    return out
