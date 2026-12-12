"""Offline provider for demos and tests: no network, no cost.

It "renders" for about 12 seconds and returns the reference video as the output,
so the whole flow (upload, queue, progress, result, usage log) can be tried without a key.
"""
import asyncio
import subprocess
import time

from ..config import OUTPUTS
from .audio import DUB_LANGS, VOICES
from .base import Estimate, PollResult, Provider

RENDER_SECONDS = 12


def _test_tone(job: dict) -> str:
    """A short tone standing in for generated audio."""
    p, inp = job["params"], job["inputs"]
    secs = p.get("duration") or inp.get("reference_seconds") or max(2, len(p.get("text") or "") / 15)
    out = OUTPUTS / f"mock_{job['id']}.wav"
    if job["task_type"] == "music":
        # a soft chord over pink noise: a bare 330 Hz tone was called "muffled" by the music check on every demo film
        d = f"{float(secs):.2f}"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"anoisesrc=color=pink:amplitude=0.08:duration={d}",
                        *[a for f in (220, 330, 440) for a in ("-f", "lavfi", "-i", f"sine=frequency={f}:duration={d}")],
                        "-filter_complex", "[1][2][3]amix=inputs=3,volume=0.6[ch];[0][ch]amix=inputs=2:weights=1 2,afade=t=in:d=0.3",
                        str(out)], check=True, timeout=60)
        return str(out)
    freq = {"tts": 220, "sfx": 880, "video_sfx": 660}.get(job["task_type"], 440)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=frequency={freq}:duration={float(secs):.2f}",
                    str(out)], check=True, timeout=60)
    return str(out)


ASPECTS = {"9:16": (720, 1280), "3:4": (768, 1024), "1:1": (1024, 1024), "4:3": (1024, 768), "16:9": (1280, 720)}
# how much of the frame's width the product takes, by the shot size the prompt asks for (macro: a crop of it)
SIZES = (("macro", 2.6), ("extreme close-up", 2.6), ("close-up", 0.95), ("hero", 0.75), ("medium", 0.55),
         ("wide", 0.32))


def _ref_path(job: dict) -> str | None:
    for r in job["inputs"].get("refs") or []:
        if isinstance(r, dict) and r.get("path") and not r.get("person"):
            return r["path"]
    return None


# wall and tabletop colours for demo scenes: calm interiors, so the offline demo looks like a set, not a test card
ROOMS = [((232, 226, 216), (196, 170, 140)), ((214, 224, 222), (120, 132, 128)), ((238, 230, 222), (172, 120, 96)),
         ((40, 44, 52), (88, 76, 66)), ((226, 232, 238), (210, 206, 200)), ((246, 238, 226), (150, 160, 140))]


def _studio_scene(ref: str, prompt: str, seed: int, w: int, h: int, out) -> str:
    """The product cut from its photo, standing on a table against a wall, with a soft shadow and window light: the
    offline demo's stills looked like a photo pasted on a grey card, which undersold the studio in a pitch."""
    import numpy as np
    from PIL import Image, ImageDraw, ImageFilter
    from ..listing import cutout
    im, mask, _ = cutout(ref)
    ys, xs = np.nonzero(mask > 128)
    if len(xs) < 50:
        raise ValueError("nothing cut out")
    box = (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)
    prod, alpha = im.crop(box), Image.fromarray(mask).crop(box)
    wall, table = ROOMS[seed % len(ROOMS)]
    horizon = int(h * (0.58 + (seed // 5 % 9) / 100))
    y = np.linspace(0, 1, h)[:, None]
    x = np.linspace(0, 1, w)[None, :]
    light = 1.08 - 0.22 * np.hypot(x - (0.25 if seed % 2 else 0.75), y - 0.2)     # window light from one side
    rows = np.where(y < horizon / h, 1.0, 0.92 - 0.12 * (y - horizon / h))
    base = np.where((y < horizon / h)[..., None], np.array(wall, float), np.array(table, float))
    bg = Image.fromarray(np.clip(base * (light * rows)[..., None], 0, 255).astype("uint8"), "RGB")
    head = (prompt.split(":", 2)[1] if prompt.count(":") >= 2 else prompt).lower()   # "Macro detail" missed "macro"
    frac = next((f for k, f in SIZES if k in head), 0.6)
    pw = int(w * min(frac, 0.9))
    ph = max(1, int(prod.height * pw / prod.width))
    if ph > h * 0.8:                                  # a tall product keeps to the frame
        ph = int(h * 0.8)
        pw = max(1, int(prod.width * ph / prod.height))
    prod, alpha = prod.resize((pw, ph), Image.LANCZOS), alpha.resize((pw, ph), Image.LANCZOS)
    cx = w // 2 + (seed // 7 % 41 - 20) * w // 300
    foot = min(h - 8, horizon + int((h - horizon) * 0.45))
    if foot - ph < h * 0.06 and frac <= 1:            # a tall product is never cut off at the top
        k = (foot - h * 0.06) / ph
        pw, ph = max(1, int(pw * k)), max(1, int(ph * k))
        prod, alpha = prod.resize((pw, ph), Image.LANCZOS), alpha.resize((pw, ph), Image.LANCZOS)
    x0, y0 = cx - pw // 2, foot - ph
    shadow = Image.new("L", (w, h), 0)
    ImageDraw.Draw(shadow).ellipse((x0 + pw * 0.08, foot - ph * 0.04, x0 + pw * 0.92, foot + ph * 0.06), fill=120)
    shadow = shadow.filter(ImageFilter.GaussianBlur(max(4, pw // 18)))
    bg.paste(Image.new("RGB", (w, h), (20, 16, 12)), (0, 0), shadow)
    bg.paste(prod, (x0, y0), alpha.filter(ImageFilter.GaussianBlur(0.8)))
    if frac > 1:                                      # macro: a crop around the product's middle
        cw, ch = int(w / frac * 1.4), int(h / frac * 1.4)
        left = min(max(0, cx - cw // 2), w - cw)
        top = min(max(0, foot - ph // 2 - ch // 2), h - ch)
        bg = bg.crop((left, top, left + cw, top + ch)).resize((w, h), Image.LANCZOS)
    bg.save(out)
    return str(out)


DEMO_COLOURS = {"teal": (20, 120, 118), "black": (34, 34, 38), "white": (238, 236, 232), "red": (178, 40, 44),
                "blue": (44, 82, 160), "navy": (30, 40, 80), "green": (52, 120, 72), "pink": (226, 150, 170),
                "yellow": (230, 196, 70), "orange": (226, 120, 50), "purple": (110, 70, 150), "grey": (130, 132, 136),
                "gray": (130, 132, 136), "brown": (120, 80, 50), "amber": (190, 120, 40), "gold": (200, 160, 70),
                "silver": (190, 192, 196), "cream": (236, 226, 204), "beige": (214, 196, 168),
                "청록": (20, 120, 118), "검정": (34, 34, 38), "블랙": (34, 34, 38), "흰": (238, 236, 232), "빨간": (178, 40, 44),
                "파란": (44, 82, 160), "초록": (52, 120, 72), "분홍": (226, 150, 170), "노란": (230, 196, 70)}


def _demo_set(prompt: str, seed: int, w: int, h: int, out) -> str:
    """A typed prompt with no product photo: a calm set (wall, table, window light) with a simple object shaped and
    coloured from the prompt's words, marked DEMO. It used to answer with TV colour bars, the first thing a pitch
    audience sees when it types something (2026-12-11)."""
    import numpy as np
    from PIL import Image, ImageDraw, ImageFilter
    p = prompt.lower()
    wall, table = ROOMS[seed % len(ROOMS)]
    horizon = int(h * (0.58 + (seed // 5 % 9) / 100))
    y = np.linspace(0, 1, h)[:, None]
    x = np.linspace(0, 1, w)[None, :]
    light = 1.08 - 0.22 * np.hypot(x - (0.25 if seed % 2 else 0.75), y - 0.2)
    rows = np.where(y < horizon / h, 1.0, 0.92 - 0.12 * (y - horizon / h))
    base = np.where((y < horizon / h)[..., None], np.array(wall, float), np.array(table, float))
    bg = Image.fromarray(np.clip(base * (light * rows)[..., None], 0, 255).astype("uint8"), "RGB")
    col = next((c for k, c in DEMO_COLOURS.items() if k in p), DEMO_COLOURS["teal"])
    kind = next((k for k, words in (("mug", ("mug", "cup", "머그", "컵")), ("bottle", ("bottle", "serum", "병", "세럼")),
                                    ("candle", ("candle", "캔들", "초")), ("box", ("box", "상자", "박스")))
                 if any(wd in p for wd in words)), "vase")
    s = min(w, h) * (0.30 + (seed // 3 % 7) / 100)
    cx, foot = w // 2 + (seed // 7 % 41 - 20) * w // 300, min(h - 8, horizon + int((h - horizon) * 0.45))
    shape = {"mug": (s * 0.62, s * 0.66), "bottle": (s * 0.36, s * 0.95), "candle": (s * 0.5, s * 0.6),
             "box": (s * 0.8, s * 0.55), "vase": (s * 0.5, s * 0.85)}[kind]
    ow, oh = int(shape[0]), int(shape[1])
    x0, y0 = cx - ow // 2, foot - oh
    shadow = Image.new("L", (w, h), 0)
    ImageDraw.Draw(shadow).ellipse((x0 - ow * 0.05, foot - oh * 0.04, x0 + ow * 1.05, foot + oh * 0.06), fill=120)
    bg.paste(Image.new("RGB", (w, h), (20, 16, 12)), (0, 0), shadow.filter(ImageFilter.GaussianBlur(max(4, ow // 14))))
    # the object, shaded from the window side so it reads as round
    obj = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(obj)
    if kind == "bottle":
        d.rounded_rectangle((x0, y0 + oh * 0.28, x0 + ow, foot), radius=int(ow * 0.25), fill=col + (255,))
        d.rectangle((x0 + ow * 0.36, y0 + oh * 0.08, x0 + ow * 0.64, y0 + oh * 0.3), fill=col + (255,))
        d.rounded_rectangle((x0 + ow * 0.3, y0, x0 + ow * 0.7, y0 + oh * 0.1), radius=4, fill=(40, 40, 44, 255))
    elif kind == "box":
        d.rectangle((x0, y0, x0 + ow, foot), fill=col + (255,))
    else:
        d.rounded_rectangle((x0, y0, x0 + ow, foot), radius=int(ow * (0.12 if kind != "vase" else 0.45)), fill=col + (255,))
        if kind == "mug":
            r = int(oh * 0.22)
            d.ellipse((x0 + ow - r // 2, y0 + oh * 0.25, x0 + ow + r * 1.4, y0 + oh * 0.25 + r * 2), outline=col + (255,), width=max(4, ow // 12))
        if kind == "candle":
            d.ellipse((cx - ow * 0.06, y0 - oh * 0.22, cx + ow * 0.06, y0 - oh * 0.02), fill=(255, 200, 90, 255))
    a = np.asarray(obj).astype(float)
    side = (np.linspace(1.15, 0.7, w) if seed % 2 else np.linspace(0.7, 1.15, w))[None, :, None]
    a[..., :3] = np.clip(a[..., :3] * side, 0, 255)
    obj = Image.fromarray(a.astype("uint8"), "RGBA")
    bg.paste(obj, (0, 0), obj)
    ImageDraw.Draw(bg).text((w - 12, h - 12), "DEMO · offline", fill=(255, 255, 255), anchor="rd",
                            stroke_width=2, stroke_fill=(0, 0, 0))
    bg.save(out)
    return str(out)


def _demo_edit(job: dict) -> str:
    """A partial fix offline: the photo itself, tinted toward the colour the instruction names (teal when none) and
    hatched, so the painted part always visibly changes. It used to draw a whole new random studio scene, which in the
    painted corner could be the same cream wall as before: the fix looked like it did nothing (2026-12-12)."""
    import numpy as np
    from PIL import Image
    out = OUTPUTS / f"mock_{job['id']}.png"
    words = (job["params"].get("instruction") or job["params"].get("prompt") or "").lower()
    col = np.array(next((c for k, c in DEMO_COLOURS.items() if k in words), DEMO_COLOURS["teal"]), float)
    im = np.asarray(Image.open(job["inputs"]["image"]).convert("RGB")).astype(float)
    h, w = im.shape[:2]
    mixed = im * 0.3 + col * 0.7
    yy, xx = np.mgrid[0:h, 0:w]
    hatch = ((xx + yy) // max(4, min(w, h) // 80)) % 4 == 0
    # the hatch goes the other way from the tint (light on a dark colour, dark on a light one), so even a photo
    # already in that colour shows the change
    mixed[hatch] = 255 - col if col.mean() < 128 else col * 0.35
    Image.fromarray(np.clip(mixed, 0, 255).astype("uint8")).save(out)
    return str(out)


def _test_image(job: dict) -> str:
    """A stand-in still. With a product photo: the product placed at the size the shot asks for, on a tone of its own,
    so a storyboard's shots differ the way real stills do (one test card for every shot was flagged as a copy of
    shot 1, and the demo could never reach a film). Without one: a test card, a different one per take and prompt."""
    import hashlib
    out = OUTPUTS / f"mock_{job['id']}.png"
    prompt = (job["params"].get("prompt") or "").lower()
    # each picture its own variation: listing takes have no take number, and "New pictures x4" showed four identical
    # choices (2026-12-11)
    seed = int(hashlib.sha1(f"{prompt}|{job.get('take') or 0}|{job.get('id')}".encode()).hexdigest(), 16)
    ref = _ref_path(job)
    if ref:
        try:
            w, h = ASPECTS.get(str(job["params"].get("aspect") or "9:16"), (720, 1280))
            return _studio_scene(ref, prompt, seed, w, h, out)
        except Exception:  # noqa: BLE001 - a product that won't cut out gets the plain paste below
            pass
        try:
            from PIL import Image, ImageFilter
            w, h = ASPECTS.get(str(job["params"].get("aspect") or "9:16"), (720, 1280))
            shade = 30 + seed % 160
            bg = Image.new("RGB", (w, h), (shade, max(0, shade - 12 + seed % 9), max(0, shade - 24 + seed % 17)))
            prod = Image.open(ref).convert("RGB")
            # the shot size named first in the prompt's opening words wins ("Wide shot: …", "Macro detail: …")
            head = prompt.split(":", 2)[1] if prompt.count(":") >= 2 else prompt
            frac = next((f for k, f in SIZES if k in head), 0.6)
            pw = int(w * frac); ph = max(1, int(prod.height * pw / prod.width))
            prod = prod.resize((pw, ph))
            x = (w - pw) // 2 + (seed // 7 % 41 - 20) * w // 400
            y = (h - ph) // 2 + (seed // 11 % 41 - 20) * h // 400
            bg.paste(prod, (x, y))
            bg.filter(ImageFilter.SMOOTH).save(out)
            return str(out)
        except Exception:  # noqa: BLE001 - an unreadable photo falls back to the test card
            pass
    w, h = ASPECTS.get(str(job["params"].get("aspect") or "3:4"), (768, 1024))
    return _demo_set(prompt, seed, w, h, out)


def _test_pattern(job: dict) -> str:
    """A stand-in clip of the requested length and shape. From a picture it is that picture with a slow push-in, so
    it starts on the picture the way a real clip does (colour bars got "the clip doesn't start on your picture" from
    the motion check on every demo shot); with no picture, colour bars."""
    w, h = (int(v) for v in job["params"].get("ratio", "720:1280").split(":"))
    secs = str(job["params"].get("duration", 4))
    out = OUTPUTS / f"mock_{job['id']}.mp4"
    img = job["inputs"].get("image") if job["task_type"] == "image_to_video" else None
    if img:
        move = (f"scale={w * 2}:{h * 2}:force_original_aspect_ratio=increase,crop={w * 2}:{h * 2},"
                f"zoompan=z='min(1+0.0012*on,1.12)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s={w}x{h}:fps=24")
        r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-loop", "1", "-i", img, "-t", secs, "-vf", move,
                            "-pix_fmt", "yuv420p", str(out)], timeout=180)
        if r.returncode == 0:
            return str(out)
    # no picture: the demo set for the prompt with the same slow push-in (colour bars before, 2026-12-11)
    import hashlib
    prompt = (job["params"].get("prompt") or "").lower()
    still = OUTPUTS / f"mock_{job['id']}_set.png"
    _demo_set(prompt, int(hashlib.sha1(f"{prompt}|{job['id']}".encode()).hexdigest(), 16), w, h, still)
    move = (f"scale={w * 2}:{h * 2}:force_original_aspect_ratio=increase,crop={w * 2}:{h * 2},"
            f"zoompan=z='min(1+0.0012*on,1.12)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s={w}x{h}:fps=24")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-loop", "1", "-i", str(still), "-t", secs, "-vf", move,
                    "-pix_fmt", "yuv420p", str(out)], check=True, timeout=180)
    return str(out)


def _talking(job: dict) -> str:
    """A stand-in for a person speaking: the photo with a slow push-in, as long as the script reads, with the
    recording (or a tone) as its sound."""
    from .avatar import seconds_for
    secs = f"{seconds_for(job['params'], job['inputs']):.2f}"
    out = OUTPUTS / f"mock_{job['id']}.mp4"
    sound = job["inputs"].get("audio") or _test_tone({**job, "task_type": "tts", "params": {**job["params"], "duration": float(secs)}})
    move = ("scale=1440:2560:force_original_aspect_ratio=increase,crop=1440:2560,"
            "zoompan=z='min(1+0.0008*on,1.08)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s=720x1280:fps=24")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-loop", "1", "-i", job["inputs"]["image"], "-i", sound, "-t", secs,
                    "-vf", move, "-map", "0:v", "-map", "1:a", "-c:a", "aac", "-shortest", "-pix_fmt", "yuv420p", str(out)],
                   check=True, timeout=180)
    return str(out)


from .avatar import PRESET_VOICES  # noqa: E402 - the same voices as the real avatars

_tasks: dict[str, dict] = {}


class MockProvider(Provider):
    id = "mock"
    name = "Offline demo (no key)"
    model = "mock-1"
    tasks = {"performance", "photo_edit", "text_to_video", "image_to_video", "video_edit", "image_gen", "image_upscale",
             "tts", "sfx", "music", "video_sfx", "dub", "video_upscale", "frame_rate", "talking_video"}

    audio_option, sound_always, hd = True, False, True     # a demo stand-in for any video model

    def fit_duration(self, secs: int) -> int:
        return int(secs)

    def fit_ratio(self, task: str, ratio: str) -> str:
        return ratio

    def options(self) -> dict:
        gen = {"durations": [4, 6, 8], "ratios": ["720:1280", "1280:720"], "audio": False}
        return {"text_to_video": gen, "image_to_video": gen, "video_edit": {"min_seconds": 2, "max_seconds": 30},
                "image_gen": {"aspects": ["9:16", "3:4", "1:1", "4:3", "16:9"], "max_refs": 4, "ref_style": "tag_subject",
                              "qualities": [], "default_quality": None, "strength": "Offline demo."},
                "tts": {"voices": VOICES, "expressive": False}, "dub": {"languages": DUB_LANGS},
                "talking_video": {"voices": PRESET_VOICES}}

    def estimate(self, task_type, params, inputs):
        return Estimate(seconds=inputs.get("reference_seconds") or 5, credits=0, usd=0,
                        note="Demo only: a stand-in made on this computer, no credits.")

    async def submit(self, job):
        """The stand-in work (ffmpeg, cutting the product out) runs off the event loop: run on it, every picture held
        the whole studio for seconds, the offline demo froze while it rendered, and in a long run jobs piled up faster
        than they finished (2026-12-11)."""
        tid = "mock_" + job["id"]
        out = await asyncio.to_thread(self._make, job)
        _tasks[tid] = {"start": time.time(), "output": out}
        return tid

    def _make(self, job):
        inp = job["inputs"]
        if job["task_type"] in ("text_to_video", "image_to_video"):
            out = _test_pattern(job)  # a generated clip, not the still image
        elif job["task_type"] == "talking_video":
            out = _talking(job)
        elif job["task_type"] == "photo_edit" and inp.get("mask"):
            # a partial edit visibly changes inside the painted part, so the mask can be checked
            out = _demo_edit(job)
        elif job["task_type"] == "image_gen":
            out = _test_image(job)
        elif job["task_type"] in ("tts", "sfx", "music", "video_sfx"):
            out = _test_tone(job)
        elif job["task_type"] == "dub":
            out = inp.get("audio_in")
        elif job["task_type"] in ("video_upscale", "frame_rate"):
            out = inp.get("video")
        else:
            out = inp.get("image") or inp.get("reference") or inp.get("character")
        return out

    async def poll(self, task_id):
        t = _tasks.get(task_id)
        if not t:  # server restarted mid-render
            return PollResult(status="failed", error="Mock task lost after restart.")
        p = (time.time() - t["start"]) / RENDER_SECONDS
        if p < 1:
            return PollResult(status="running", progress=round(p, 2))
        return PollResult(status="succeeded", progress=1, output=t["output"], credits=0)
