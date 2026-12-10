"""YouTube editing, all on this computer and free: silences cut out, sound levelled, captions (speech recognition
on this computer when faster-whisper is installed), chapters for the description, thumbnail candidates and a
vertical Short.

Each function works on files and returns plain data, so the recipe in recipes.py only arranges the steps.
"""
import re
import subprocess
from pathlib import Path

import numpy as np

from . import media

FF = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]

# silences: quieter than NOISE_DB for at least the chosen gap; PAD of each side is kept so words aren't clipped
NOISE_DB = -35
PAD = 0.12
GAPS = {"Tight (0.4 s)": 0.4, "Natural (0.7 s)": 0.7, "Only long pauses (1.2 s)": 1.2}

# YouTube's chapter rules: the first at 0:00, at least three, each at least ten seconds
CHAPTER_MIN = 10.0
CHAPTER_EVERY = 90.0       # about one chapter per minute and a half of video
CHAPTER_MAX = 12

THUMB = (1280, 720)
SHORT = (1080, 1920)
SHORT_MAX = 60.0


def seconds(video: Path) -> float:
    return float(media.probe(video).get("seconds") or 0.0)


# ---------------------------------------------------------------- silences

def quiet_level(video: Path) -> float:
    """The level below which this recording is silent, in dB: between its own background noise and its voice. A
    fixed -35 dB would cut away the speech of a recording made quietly (a low mic gain puts a voice near -40)."""
    x = _pcm(video)
    n = 800                                                # 50 ms frames
    if x.size < n * 10:
        return NOISE_DB
    rms = np.sqrt((x[: x.size // n * n].reshape(-1, n) ** 2).mean(1))
    db = 20 * np.log10(np.maximum(rms, 1e-6))
    floor, voice = float(np.percentile(db, 10)), float(np.percentile(db, 90))
    return float(min(-30.0, max(-60.0, floor + 0.4 * (voice - floor))))


def silences(video: Path, gap: float, noise_db: float | None = None) -> list[tuple[float, float]]:
    """The quiet stretches at least gap seconds long, from ffmpeg's silencedetect, quiet meaning below this
    recording's own silence level (quiet_level) unless one is given."""
    noise_db = quiet_level(video) if noise_db is None else noise_db
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(video), "-af",
                        f"silencedetect=noise={noise_db:.1f}dB:d={gap}", "-f", "null", "-"],
                       capture_output=True, text=True, timeout=1800)
    starts = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", r.stderr)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r.stderr)]
    total = seconds(video)
    out = []
    for i, a in enumerate(starts):
        b = ends[i] if i < len(ends) else total            # silent to the end
        out.append((max(0.0, a), min(total, b)))
    return out


# filler words cut when asked: only words that are nothing but a filler, so "어디" or "umbrella" stay
FILLERS = {"um", "umm", "uh", "uhh", "uhm", "er", "erm", "ah", "hmm", "mm", "음", "으음", "음음", "어", "어어", "엄", "흠"}
FILLER_PAD = 0.04


def fillers(segs: list[dict]) -> list[tuple[float, float, float]]:
    """The filler words' spans as (start, end, pad 0): cut whole, nothing of the word kept."""
    out = []
    for s in segs or []:
        for ws, we, w in s.get("words") or []:
            if re.sub(r"[^\w]", "", w.lower()) in FILLERS:
                out.append((max(0.0, ws - FILLER_PAD), we + FILLER_PAD, 0.0))
    return out


def keep(total: float, quiet: list, pad: float = PAD) -> list[tuple[float, float]]:
    """The stretches to keep: everything but the cuts. A silence (a, b) is shrunk by pad on both sides so the breath
    before and after a word stays; a cut given as (a, b, pad) uses its own pad (0 for a filler word)."""
    spans = sorted((x[0], x[1], x[2] if len(x) > 2 else pad) for x in quiet)
    cuts = []
    for a, b, p in spans:
        a2, b2 = (a + p if a > 0 else 0.0), (b - p if b < total else total)
        if b2 - a2 <= 0.05:
            continue
        if cuts and a2 <= cuts[-1][1]:                       # overlapping cuts become one
            cuts[-1] = (cuts[-1][0], max(cuts[-1][1], b2))
        else:
            cuts.append((a2, b2))
    out, t = [], 0.0
    for a, b in cuts:
        if a > t:
            out.append((t, a))
        t = max(t, b)
    if total - t > 0.05:
        out.append((t, total))
    return [(round(a, 3), round(b, 3)) for a, b in out if b - a > 0.05]


ZOOM = 1.1          # every other stretch after a cut is framed this much closer, so a jump cut reads as an edit


def cut(video: Path, parts: list[tuple[float, float]], out: Path, zoom: bool = False) -> None:
    """Join the kept stretches, picture and sound in step. zoom: alternate stretches punched in (a classic
    YouTube jump cut), the change landing exactly on each cut."""
    if not parts:
        raise ValueError("The whole video is silent: nothing to keep.")
    sel = "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in parts)
    meta = media.probe(video)
    has_audio = bool(meta.get("has_audio", True))
    vf = f"select='{sel}',setpts=N/FRAME_RATE/TB"
    if zoom and len(parts) > 1 and meta.get("width") and meta.get("height"):
        t, close = 0.0, []
        for i, (a, b) in enumerate(parts):
            if i % 2:
                close.append(f"between(it,{t:.3f},{t + b - a - 0.001:.3f})")
            t += b - a
        w, h = meta["width"] - meta["width"] % 2, meta["height"] - meta["height"] % 2
        vf += (f",zoompan=z='if({'+'.join(close)},{ZOOM},1)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
               f":d=1:s={w}x{h}:fps={meta.get('fps') or 25}")
    args = FF + ["-i", str(video), "-vf", vf]
    if has_audio:
        args += ["-af", f"aselect='{sel}',asetpts=N/SR/TB"]
    args += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p", "-c:a", "aac",
             "-b:a", "192k", "-movflags", "+faststart", str(out)]
    r = subprocess.run(args, capture_output=True, text=True, timeout=3600)
    if r.returncode:
        raise RuntimeError("Cutting the video failed: " + r.stderr[-300:])


def remap(segs: list[dict], parts: list[tuple[float, float]]) -> list[dict]:
    """A transcript of the original moved onto the cut video: words that were cut go, the rest get their new times.
    The recording is recognised once, before cutting, instead of twice."""
    inside = lambda t: any(a - 0.01 <= t <= b + 0.01 for a, b in parts)
    # a word is kept when any of it is kept: Whisper starts a sentence's first word early, inside the silence
    # before it, and judging by the word's middle dropped that "I" from the captions (2026-12-10)
    overlaps = lambda ws, we: any(ws < b and we > a for a, b in parts)
    out = []
    for s in segs:
        words = [(map_time(ws, parts), map_time(we, parts), w) for ws, we, w in s.get("words") or []
                 if overlaps(ws, we) and re.sub(r"[^\w]", "", w.lower()) not in FILLERS]
        if s.get("words") and not words:
            continue
        if not s.get("words") and not inside((s["start"] + s["end"]) / 2):
            continue
        text = "".join(w for _, _, w in words).strip() if words else s["text"]
        out.append({"start": words[0][0] if words else map_time(s["start"], parts),
                    "end": words[-1][1] if words else map_time(s["end"], parts), "text": text, "words": words})
    return out


def map_time(t: float, parts: list[tuple[float, float]]) -> float:
    """Where a moment of the original lands in the cut video."""
    done = 0.0
    for a, b in parts:
        if t < a:
            return done
        if t <= b:
            return done + (t - a)
        done += b - a
    return done


# ---------------------------------------------------------------- captions

def can_transcribe() -> bool:
    try:
        import faster_whisper  # noqa: F401
        return True
    except ImportError:
        return False


def transcribe(video: Path, lang: str | None = None, model: str | None = None, hotwords: list[str] | None = None) -> list[dict]:
    """Speech to text on this computer with Whisper (faster-whisper): [{start, end, text, words}]. The model is
    downloaded once (free); nothing leaves the computer after that."""
    from faster_whisper import WhisperModel
    import os
    # "small" reads Korean well on a laptop; a faster or better one can be set (base, medium, large-v3)
    m = WhisperModel(model or os.getenv("STUDIO_WHISPER_MODEL", "small"), device="cpu", compute_type="int8")
    # the sound read by ffmpeg, not by faster-whisper's own reader: its PyAV call broke with a newer PyAV
    # condition_on_previous_text off: with it on, a video whose sentences come round again lost its first 30 s of
    # captions (the window was thrown away as a repetition) (2026-12-10)
    # hotwords: names the speech should be heard as (the studio, the brand, products); "아우름" came out as
    # "아우룽" and "아우룸" in one recording without them, right both times with them (2026-12-10)
    hot = " ".join(dict.fromkeys(w.strip() for w in hotwords or [] if w and w.strip())) or None
    segs, _ = m.transcribe(_pcm(video), language=lang or None, vad_filter=True, word_timestamps=True,
                           condition_on_previous_text=False, hotwords=hot)
    return [{"start": s.start, "end": s.end, "text": s.text.strip(),
             "words": [(w.start, w.end, w.word) for w in (s.words or [])]} for s in segs]


def _pcm(video: Path) -> np.ndarray:
    """The sound as 16 kHz mono float samples, what Whisper reads."""
    r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(video), "-vn", "-ac", "1", "-ar", "16000",
                        "-f", "f32le", "-"], capture_output=True, timeout=1800)
    if r.returncode:
        raise RuntimeError("Couldn't read the sound: " + r.stderr.decode(errors="ignore")[-200:])
    return np.frombuffer(r.stdout, dtype=np.float32).copy()


def caption_lines(segs: list[dict], width: int = 42, most: float = 6.0) -> list[tuple[float, float, str]]:
    """Captions of at most two lines of about width characters and most seconds each, split on words, a caption
    ending where a sentence ends: split by length alone, one read "…인스타그램용으로도 한 / 번에 뽑아줘요" and another
    "진짜 대박이였어요 그리고" (2026-12-10)."""
    out = []
    text = lambda ws: " ".join(w for _, _, w in ws)
    for s in segs:
        words = [(a, b, w.strip()) for a, b, w in (s.get("words") or [(s["start"], s["end"], s["text"])]) if w.strip()]
        cur = []
        for ws, we, w in words:
            if cur and (len(text(cur + [(ws, we, w)])) > width * 2 or we - cur[0][0] > most):
                # full: end at the last sentence end inside it, if any, and carry the rest on
                cut = max((k for k in range(len(cur) - 1) if _ends(cur[k][2])), default=len(cur) - 1)
                out.append((cur[0][0], cur[cut][1], _two_lines(text(cur[: cut + 1]), width)))
                cur = cur[cut + 1:]
            cur.append((ws, we, w))
            if _ends(w) and len(text(cur)) >= 8:              # a short exclamation is a caption of its own
                out.append((cur[0][0], we, _two_lines(text(cur), width)))
                cur = []
        if cur:
            out.append((cur[0][0], cur[-1][1], _two_lines(text(cur), width)))
    # each at least half a second, but never running into the next one (overlapping captions stack on screen)
    res = []
    for k, (a, b, t) in enumerate(out):
        nxt = out[k + 1][0] if k + 1 < len(out) else None
        end = max(b, a + 0.5)
        if nxt is not None:
            end = min(end, nxt - 0.02)
        res.append((round(float(a), 2), round(float(max(end, a + 0.1)), 2), t))
    return res


def _two_lines(text: str, width: int) -> str:
    if len(text) <= width:
        return text
    words, best = text.split(), None
    for i in range(1, len(words)):
        a, b = " ".join(words[:i]), " ".join(words[i:])
        score = max(len(a), len(b))
        if best is None or score < best[0]:
            best = (score, a + "\n" + b)
    return best[1] if best else text


# ---------------------------------------------------------------- chapters

def chapters(total: float, cuts: list[float], segs: list[dict] | None = None) -> list[tuple[float, str]]:
    """Chapters that follow YouTube's rules (first at 0:00, at least three, each at least ten seconds), placed on
    the longest pauses in the speech when there is a transcript, otherwise on picture cuts, otherwise evenly. Each
    title is the first words said in it; without a transcript, "Part n" to rename."""
    want = int(min(CHAPTER_MAX, max(3, round(total / CHAPTER_EVERY))))
    if total < CHAPTER_MIN * 3:
        return []
    cands = []                                                # (time, strength)
    if segs:
        for x, y in zip(segs, segs[1:]):
            cands.append(((x["end"] + y["start"]) / 2, y["start"] - x["end"]))
    cands += [(t, 0.5) for t in cuts]
    # aim at even spacing and move each mark to the strongest pause or cut near it: picking the strongest pauses
    # first could take one that blocked every other (a 37 s video got no chapters)
    step = total / want
    chosen = [0.0]
    for k in range(1, want):
        aim = k * step
        near = [c for c in cands if abs(c[0] - aim) <= step / 3]
        t = max(near, key=lambda c: (round(c[1], 2), -abs(c[0] - aim)))[0] if near else aim
        if t - chosen[-1] >= CHAPTER_MIN and total - t >= CHAPTER_MIN:
            chosen.append(t)
    chosen = sorted(chosen)
    if len(chosen) < 3:
        return []
    out = []
    for i, t in enumerate(chosen):
        title = _title_at(t, chosen[i + 1] if i + 1 < len(chosen) else total, segs) or ("Intro" if i == 0 else f"Part {i + 1}")
        out.append((round(t), title))
    return out


def _title_at(a: float, b: float, segs: list[dict] | None) -> str:
    """The first sentence that starts inside the chapter, at most six words. A segment's first words could be the
    end of the sentence before ("this method Finally pour the water…")."""
    if not segs:
        return ""
    words = [w for s in segs for w in (s.get("words") or [])]
    if words:
        starts = [i for i, w in enumerate(words) if (i == 0 or _ends(words[i - 1][2]))
                  and not re.match(r"\s*[a-z]", w[2])]          # "this method." after a cut is a sentence's tail
        i = next((i for i in starts if a - 0.5 <= words[i][0] < b), None)
        if i is None:
            return ""
        sent = []
        for ws, we, w in words[i:]:
            sent.append(w.strip())
            if _ends(w) or len(sent) >= 7:
                break
        text = " ".join(sent)
    else:
        s = next((x for x in segs if a - 0.5 <= x["start"] < b), None)
        if not s:
            return ""
        text = re.split(r"(?<=[.?!])\s", s["text"].strip())[0]
    ws = re.sub(r"[^\w\s'’-]", "", text).split()
    return " ".join(ws[:6]) + ("…" if len(ws) > 6 else "")


def stamp(t: float) -> str:
    t = int(t)
    h, r = divmod(t, 3600)
    m, s = divmod(r, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def chapter_text(ch: list[tuple[float, str]]) -> str:
    return "\n".join(f"{stamp(t)} {title}" for t, title in ch)


# ---------------------------------------------------------------- thumbnails

def _frames(video: Path, total: float, n: int = 120) -> list[tuple[float, np.ndarray]]:
    import cv2
    cap = cv2.VideoCapture(str(video))
    out = []
    for k in range(n):
        t = (k + 0.5) * total / n
        cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
        ok, fr = cap.read()
        if ok:
            out.append((t, fr))
    cap.release()
    return out


def frame_score(fr: np.ndarray) -> float:
    """Sharp, well exposed and colourful scores high; blurred, dark, blown-out or grey scores low."""
    import cv2
    g = cv2.cvtColor(cv2.resize(fr, (320, 180)), cv2.COLOR_BGR2GRAY)
    sharp = min(1.0, cv2.Laplacian(g, cv2.CV_64F).var() / 400)
    mean = g.mean() / 255
    exposure = max(0.0, 1 - abs(mean - 0.5) * 2.2)
    hsv = cv2.cvtColor(cv2.resize(fr, (160, 90)), cv2.COLOR_BGR2HSV)
    colour = min(1.0, hsv[..., 1].mean() / 120)
    clipped = float(((g < 8) | (g > 247)).mean())
    return sharp * 0.5 + exposure * 0.3 + colour * 0.2 - clipped * 0.5


def face_score(fr: np.ndarray) -> tuple[float, tuple | None]:
    """frame_score, raised for a clear face (a person's video is sold by their face), the sharpness judged on the face
    itself: a frame with a hand blurred across it was picked for being sharp elsewhere. Returns (score, face)."""
    import cv2
    from . import faces
    base = frame_score(fr)
    f = faces.detect(fr)
    if not f:
        return base, None
    x, y, w, h, _ = f[0]
    H, W = fr.shape[:2]
    crop = fr[int(y * H): int((y + h) * H), int(x * W): int((x + w) * W)]
    sharp = min(1.0, cv2.Laplacian(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY), cv2.CV_64F).var() / 150) if crop.size else 0.0
    return base + 0.3 + min(0.2, w * h) + 0.4 * sharp - 0.25, f[0][:4]


def thumb_frames(video: Path, count: int = 3, with_face: bool = False) -> list:
    """The best frame from each part of the video (start, middle, end thirds), so the candidates differ. with_face:
    (time, frame, face) with the face box, for framing the thumbnail around it."""
    total = seconds(video)
    frames = [(t, fr) for t, fr in _frames(video, total, 60) if 0.03 * total < t < 0.97 * total]
    out = []
    for k in range(count):
        part = [x for x in frames if k * total / count <= x[0] < (k + 1) * total / count]
        if part:
            scored = [(face_score(fr), t, fr) for t, fr in part]
            (sc, face), t, fr = max(scored, key=lambda x: x[0][0])
            out.append((t, fr, face) if with_face else (t, fr))
    return out


def best_frame(video: Path, a: float, b: float, n: int = 24) -> np.ndarray | None:
    """The best frame between a and b seconds (sharp, well lit, colourful), from the video itself, so a cover
    never shows the captions burned into a clip."""
    import cv2
    cap = cv2.VideoCapture(str(video))
    best, score = None, -9.0
    for k in range(n):
        cap.set(cv2.CAP_PROP_POS_MSEC, (a + (k + 0.5) * (b - a) / n) * 1000)
        ok, fr = cap.read()
        if ok and (sc := frame_score(fr)) > score:
            best, score = fr, sc
    cap.release()
    return best


def thumbnail(fr: np.ndarray, title: str, out: Path, font: str | None = None, accent: str = "#ffd400",
              face: tuple | None = None) -> None:
    """A 1280x720 thumbnail: the frame filling the picture, a dark fade at the bottom, the title big in two lines
    at most. No title: just the frame."""
    import cv2
    from PIL import Image, ImageDraw, ImageFont
    im = Image.fromarray(cv2.cvtColor(fr, cv2.COLOR_BGR2RGB))
    w, h = THUMB
    from PIL import ImageFilter
    from . import faces
    src = (im.width, im.height)
    sc = max(w / im.width, h / im.height)
    if face and face[3] * im.height * sc > h * 0.62:
        # the face is taller than a 16:9 crop can hold (a vertical selfie): the whole picture on a blurred fill of
        # itself, the way YouTube shows vertical videos; a crop cut the head off (2026-12-10)
        bg = im.resize((round(im.width * sc), round(im.height * sc))).crop((0, 0, w, h)).filter(ImageFilter.GaussianBlur(40))
        fg = im.resize((round(im.width * h / im.height), h), Image.LANCZOS)
        bg.paste(fg, ((w - fg.width) // 2, 0))
        im = bg.point(lambda v: v)        # keep as RGB
    else:
        im = im.resize((round(im.width * sc), round(im.height * sc)), Image.LANCZOS)
        # around the face when there is one, eyes about a third of the way down
        cx, cy = faces.crop_centre(face, src, (w, h))
        x0 = int(min(max(cx * im.width - w / 2, 0), im.width - w))
        y0 = int(min(max(cy * im.height - h / 2, 0), im.height - h))
        im = im.crop((x0, y0, x0 + w, y0 + h))
    title = (title or "").strip()
    if title:
        fade = Image.new("L", (1, h))
        for y in range(h):
            fade.putpixel((0, y), int(200 * max(0.0, (y - h * 0.45) / (h * 0.55)) ** 1.2))
        im = Image.composite(Image.new("RGB", (w, h), (0, 0, 0)), im, fade.resize((w, h)))
        d = ImageDraw.Draw(im)
        size, lines = 120, [title]
        while size > 56:
            f = ImageFont.truetype(font, size) if font else ImageFont.load_default(size)
            lines = _wrap(d, title.upper() if len(title) < 30 else title, f, w - 120)
            if len(lines) <= 2:
                break
            size -= 8
        y = h - 60 - len(lines) * int(size * 1.05)
        for i, ln in enumerate(lines[:2]):
            d.text((60, y), ln, font=f, fill=accent if i == 0 and len(lines) > 1 else "#ffffff",
                   stroke_width=max(3, size // 18), stroke_fill="#000000")
            y += int(size * 1.05)
    im.save(out, quality=92)


def _wrap(d, text: str, f, width: int) -> list[str]:
    """Lines that fit width; two lines are balanced ("SLOW COFFEE / AT HOME", not "SLOW COFFEE AT / HOME")."""
    words = text.split()
    if d.textlength(text, font=f) > width and len(words) > 1:
        pairs = [(" ".join(words[:i]), " ".join(words[i:])) for i in range(1, len(words))]
        a, b = min(pairs, key=lambda p: max(d.textlength(p[0], font=f), d.textlength(p[1], font=f)))
        if max(d.textlength(a, font=f), d.textlength(b, font=f)) <= width:
            return [a, b]
    lines, cur = [], ""
    for w in text.split():
        t = (cur + " " + w).strip()
        if d.textlength(t, font=f) <= width or not cur:
            cur = t
        else:
            lines.append(cur)
            cur = w
    return lines + ([cur] if cur else [])


# ---------------------------------------------------------------- Shorts

# vertical clips are made once for Shorts, TikTok and Reels: captions keep clear of the strictest app's own parts
# (TikTok: the caption and music line along the bottom, the buttons down the right side)
SAFE_VERTICAL = (0.28, 0.08, 0.17)
FEED = (1080, 1350)          # Instagram feed, 4:5
REELS_GRID = (1080, 1350)    # the part of a Reels cover the profile grid shows


def short(video: Path, start: float, length: float, out: Path, fit: str = "crop", size: tuple[int, int] = SHORT,
          then: str | None = None, centre: tuple[float, float] = (0.5, 0.5)) -> float:
    """A vertical piece of the video (1080x1920, or 1080x1350 for the Instagram feed), at most a minute: cropped
    to the middle (a person talking to the camera) or the whole picture on a blurred fill. Returns its length."""
    total = seconds(video)
    start = max(0.0, min(start, max(0.0, total - 1)))
    length = max(1.0, min(length, SHORT_MAX, total - start))
    w, h = size
    if fit == "crop":
        # centre: where in the source the crop is centred (the person's face, see faces.crop_centre)
        cx, cy = centre
        vf = (f"scale={w}:{h}:force_original_aspect_ratio=increase,"
              f"crop={w}:{h}:x='max(0,min(iw-{w},iw*{cx:.4f}-{w}/2))':y='max(0,min(ih-{h},ih*{cy:.4f}-{h}/2))',setsar=1")
    else:
        vf = (f"split=2[bg][fg];[bg]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},gblur=sigma=40,"
              f"eq=brightness=-0.08[bgb];[fg]scale={w}:{h}:force_original_aspect_ratio=decrease[fgs];"
              f"[bgb][fgs]overlay=(W-w)/2:(H-h)/2,setsar=1")
    if then:                       # e.g. the captions, drawn in the same encode
        vf += "," + then
    r = subprocess.run(FF + ["-ss", f"{start:.3f}", "-i", str(video), "-t", f"{length:.3f}", "-filter_complex", vf,
                             "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p", "-c:a", "aac",
                             "-b:a", "192k", "-movflags", "+faststart", str(out)],
                       capture_output=True, text=True, timeout=1800)
    if r.returncode:
        raise RuntimeError("Making the Short failed: " + r.stderr[-300:])
    return length


# ---------------------------------------------------------------- highlights for Shorts

HIGHLIGHTS = 3
SNAP = 3.0          # a Short starts and ends on a sentence's edge within this many seconds of the best window


def _energy(video: Path, hop: float = 0.5) -> np.ndarray:
    """Loudness of each half second of the sound (RMS)."""
    x = _pcm(video)
    n = int(16000 * hop)
    if x.size < n:
        return np.zeros(1)
    x = x[: x.size // n * n].reshape(-1, n)
    return np.sqrt((x ** 2).mean(1))


# a bare 다 or 까 isn't enough: "때마다" (each time) and "하니까" (because) run on into the same sentence
END = re.compile(r"[.?!。？！]\s*$|[가-힣](?:요|죠|(?:습니|니|었|았|였|했|한|된|있|없|는|이)다)\s*$")


def _ends(word: str) -> bool:
    """Does a sentence end on this word? Whisper often leaves the periods out of Korean, so "시작했어요" or
    "막아요" ends one too; without that a clip's caption ran on for three sentences (2026-12-10)."""
    return bool(END.search(word))


def _sentences(segs: list[dict] | None) -> list[tuple[float, float, str]]:
    """Sentences with their times, from the words (or the segments when there are no word times)."""
    out = []
    for s in segs or []:
        words = s.get("words") or []
        if not words:
            out.append((s["start"], s["end"], s["text"]))
            continue
        cur = []
        for w in words:
            cur.append(w)
            if _ends(w[2]):
                out.append((cur[0][0], cur[-1][1], "".join(x[2] for x in cur).strip()))
                cur = []
        if cur:
            out.append((cur[0][0], cur[-1][1], "".join(x[2] for x in cur).strip()))
    return out


def highlights(video: Path, segs: list[dict] | None, length: float = 30.0, count: int = HIGHLIGHTS) -> list[dict]:
    """The best moments for Shorts: windows of about `length` seconds where the voice is most lively (louder than
    the video's own usual level, with more peaks), the most is said, and there are questions or exclamations.
    Each starts at a sentence's start and ends at a sentence's end when a sentence edge is near; the picks never
    overlap. Returns [{start, end, score, why, first}]."""
    total = seconds(video)
    length = max(10.0, min(length, SHORT_MAX))
    if total < length + 5:
        return []
    env = _energy(video)
    hop = total / max(1, len(env))
    base = float(np.median(env[env > 0])) if (env > 0).any() else 0.0
    high = float(np.percentile(env, 75)) if env.size else 0.0
    sents = _sentences(segs)
    rate = sum(len(t.split()) for _, _, t in sents) / total if sents else 0.0
    # a clip starts on a real sentence start: one that begins lowercase is the tail of a sentence the recognition
    # split ("grinder Grind them…")
    opens = [x for x in sents if not re.match(r"\s*[a-z]", x[2])]
    cands = []
    for t0 in np.arange(0.0, total - length + 0.01, 1.0):
        t1 = t0 + length
        e = env[int(t0 / hop): max(int(t0 / hop) + 1, int(t1 / hop))]
        lively = min(2.0, float(e.mean()) / base) / 2 if base else 0.0
        peaks = float((e > high).mean()) if e.size else 0.0
        inside = [x for x in sents if x[0] >= t0 and x[1] <= t1]
        said = (sum(len(x[2].split()) for x in inside) / length / rate / 1.5) if rate else 0.0
        marks = sum(x[2].count("?") + x[2].count("!") for x in inside)
        score = 0.35 * lively + 0.25 * peaks + 0.3 * min(1.0, said) + 0.1 * min(1.0, marks / 2)
        cands.append((score, float(t0), float(t1), lively, said, marks))
    # "lively" against this video's own range: an excited stretch was 1.2x the median loudness, under a fixed bar
    loud_bar = float(np.percentile([c[3] for c in cands], 75)) if cands else 1.0
    picks = []
    for score, t0, t1, lively, said, marks in sorted(cands, reverse=True):
        if len(picks) >= count:
            break
        # snap to sentence edges near the window
        starts = [a for a, _, _ in opens if abs(a - t0) <= SNAP]
        a = min(starts, key=lambda x: abs(x - t0)) if starts else t0
        ends = [b for _, b, _ in sents if a + length - SNAP * 2 <= b <= a + min(SHORT_MAX, length + SNAP)]
        b = min(ends, key=lambda x: abs(x - (a + length))) if ends else min(total, a + length)
        if any(a < p["end"] and b > p["start"] for p in picks):
            continue
        why = [w for w, on in (("lively voice", lively >= loud_bar and lively > 0.5), ("a lot said", said > 0.7),
                               ("a question or exclamation", marks > 0)) if on] or ["the strongest stretch left"]
        first = next((x[2] for x in opens if x[0] >= a - 0.05), "")
        picks.append({"start": round(float(a), 2), "end": round(float(b), 2), "score": round(float(score), 3), "why": why,
                      "first": " ".join(re.sub(r"[^\w\s'’?!.,-]", "", first).split()[:8]), "sentence": first.strip()})
    return sorted(picks, key=lambda p: p["start"])



# ---------------------------------------------------------------- Reels cover and post text

def cover(fr: np.ndarray, title: str, out: Path, font: str | None = None, accent: str = "#ffd400",
          face: tuple | None = None) -> None:
    """A 1080x1920 Reels cover: the frame filling it, the title inside the middle 4:5 that the profile grid shows,
    in its lower half, so the grid's crop never cuts it."""
    import cv2
    from PIL import Image, ImageDraw, ImageFont
    im = Image.fromarray(cv2.cvtColor(fr, cv2.COLOR_BGR2RGB))
    w, h = SHORT
    sc = max(w / im.width, h / im.height)
    src = (im.width, im.height)
    im = im.resize((round(im.width * sc), round(im.height * sc)), Image.LANCZOS)
    from . import faces
    cx, cy = faces.crop_centre(face, src, (w, h))
    x0 = int(min(max(cx * im.width - w / 2, 0), im.width - w))
    y0 = int(min(max(cy * im.height - h / 2, 0), im.height - h))
    im = im.crop((x0, y0, x0 + w, y0 + h))
    title = (title or "").strip()
    if title:
        top = (h - REELS_GRID[1]) // 2
        band = Image.new("L", (1, h))
        for y in range(h):
            band.putpixel((0, y), int(170 * max(0.0, min(1.0, (y - (top + REELS_GRID[1] * 0.45)) / (REELS_GRID[1] * 0.3)))))
        im = Image.composite(Image.new("RGB", (w, h), (0, 0, 0)), im, band.resize((w, h)))
        d = ImageDraw.Draw(im)
        size = 110
        while True:
            f = ImageFont.truetype(font, size) if font else ImageFont.load_default(size)
            lines = _wrap(d, title.upper() if len(title) < 30 else title, f, w - 140)
            if len(lines) <= 3 or size <= 56:
                break
            size -= 8
        y = top + REELS_GRID[1] - 70 - len(lines[:3]) * int(size * 1.08)
        for i, ln in enumerate(lines[:3]):
            d.text((w // 2, y), ln, font=f, anchor="mt", fill=accent if i == 0 else "#ffffff",
                   stroke_width=max(3, size // 18), stroke_fill="#000000")
            y += int(size * 1.08)
    im.save(out, quality=92)


STOP = set("""a an the and or but so of to in on at for with from by as is are was were be been it its this that these those
i you he she we they me my your our their them us him her do does did done have has had not no yes just very really
can could will would should about into over than then there here what which who how when where why all any some more
most much many one two get got make made like okay ok well also only even still let lets im youre thats dont
today everyone everybody channel video videos thing things people time going want know think right back next see
look little lot something nothing anything everything guys hello welcome thanks thank""".split())
KO_TAIL = re.compile(r"(으로|에서|에게|까지|부터|처럼|하고|이랑|은|는|이|가|을|를|에|의|도|로|와|과|만|요)$")
# a Korean word that still ends like a verb or an adverb after its particle is off is no hashtag ("넣으면", "만들어줘")
KO_VERBISH = re.compile(r"(면|고|서|게|며|지|니|는데|은데|던|했|해|하|된|되|줘|워|어|아|죠|다|네|까|히|요)$")
KO_STOP = set("계속 다음 그냥 진짜 정말 이제 오늘 여기 거기 저기 우리 제가 저는 이거 그거 근데 그리고 그래서 요즘 처음 제일 "
              "한번 이번 많이 너무 아주 같이 다시 모두 여러분 하나 정도 경우 때문 제대로 바로 항상 벌써 아직 이렇게 그렇게".split())
KO_IS = re.compile(r"(이에요|예요|입니다|이에|이죠|이야|이다)$")      # "아우름이에요" is about 아우름


def keywords(segs: list[dict] | None, n: int = 5, names: list[str] | None = None) -> list[str]:
    """The words said most often, for hashtags: no stop words, Korean particles taken off; names (the brand, the
    products) first when they were said. Free, no AI."""
    counts: dict[str, int] = {}
    for s in segs or []:
        for tok in re.findall(r"[\w']+", s["text"].lower()):
            ko = bool(re.search(r"[가-힣]", tok))
            if ko and tok in KO_STOP:
                continue
            tok = KO_TAIL.sub("", KO_IS.sub("", tok)) if ko else tok.strip("'")
            if len(tok) < (2 if ko else 4) or tok in STOP or tok in KO_STOP or tok.isdigit() or (ko and KO_VERBISH.search(tok)):
                continue
            counts[tok] = counts.get(tok, 0) + 1
    said = " ".join(s["text"] for s in segs or []).lower()
    first = [x.replace(" ", "") for x in dict.fromkeys((nm or "").strip() for nm in names or []) if x and x.lower() in said]
    rest = [w for w, c in sorted(counts.items(), key=lambda x: (-x[1], x[0])) if c >= 2 and w not in {f.lower() for f in first}]
    return (first + rest)[:n]


def post_text(clips: list[dict], tags: list[str]) -> str:
    """For each clip: where it is, a caption to start from (its first sentence) and hashtags, for TikTok and Reels."""
    out = []
    for k, c in enumerate(clips, 1):
        out.append(f"Clip {k} ({stamp(c['start'])}-{stamp(c['end'])})")
        out.append(f"Caption: {c.get('sentence') or c.get('first') or ''}".rstrip())
        if tags:
            out.append(" ".join("#" + t.replace(" ", "") for t in tags))
        out.append("")
    return "\n".join(out)


def word_groups(segs: list[dict], at: float, length: float, most_words: int = 3, most_chars: int = 14) -> list[tuple]:
    """Words of a clip in small groups for word-by-word captions: (start, end, [(word start, word end, word)]), times
    from the clip's start. A group ends at a sentence's end, a pause, or when it is full."""
    words = [(ws - at, we - at, w) for s in segs or [] for ws, we, w in s.get("words") or []
             if we > at and ws < at + length and w.strip()]
    out, cur = [], []
    for k, w in enumerate(words):
        cur.append(w)
        nxt = words[k + 1] if k + 1 < len(words) else None
        full = len(cur) >= most_words or len(" ".join(x[2].strip() for x in cur)) >= most_chars
        if not nxt or full or re.search(r"[.?!,。？！]\s*$", w[2]) or nxt[0] - w[1] > 0.6:
            out.append((max(0.0, cur[0][0]), max(cur[-1][1], cur[0][0] + 0.3), cur))
            cur = []
    # a group stays up until the next one starts (no blinking between words), but not past a pause
    return [(a, min(out[i + 1][0], b + 0.4) if i + 1 < len(out) else b + 0.4, ws) for i, (a, b, ws) in enumerate(out)]



# ---------------------------------------------------------------- caption corrections

def edit_segs(segs: list[dict], a: float, b: float, text: str) -> list[dict]:
    """The transcript with the words between a and b replaced by text, its words spread evenly over that time (the
    corrected words have no times of their own), so captions of every kind come from the corrected words."""
    new = text.split()
    out, placed = [], False
    for s in segs:
        words = s.get("words") or []
        keep = [w for w in words if not (a - 0.01 <= (w[0] + w[1]) / 2 <= b + 0.01)]
        if len(keep) != len(words) and not placed:
            step = (b - a) / max(1, len(new))
            add = [(a + k * step, a + (k + 1) * step - 0.01, " " + w) for k, w in enumerate(new)]
            keep = sorted(keep + add, key=lambda w: w[0])
            placed = True
        if keep:
            out.append({**s, "start": keep[0][0], "end": keep[-1][1], "words": keep,
                        "text": "".join(w[2] for w in keep).strip()})
    return out


def new_words(old: str, new: str) -> list[str]:
    """The words a correction brought in (the names it taught), for the brand's words to hear."""
    clean = lambda t: [KO_TAIL.sub("", x) if re.search(r"[가-힣]", x) and len(x) > 2 else x
                       for x in (re.sub(r"[^\w가-힣'-]", "", w) for w in t.split())]     # "원인을" teaches 원인
    had = set(clean(old))
    return [w for w in dict.fromkeys(clean(new)) if w and w not in had and len(w) >= 2]
