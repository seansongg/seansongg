"""Offline provider for demos and tests: no network, no cost.

It "renders" for about 12 seconds and returns the reference video as the output,
so the whole flow (upload, queue, progress, result, usage log) can be tried without a key.
"""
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


def _test_image(job: dict) -> str:
    """A stand-in still. With a product photo: the product placed at the size the shot asks for, on a tone of its own,
    so a storyboard's shots differ the way real stills do (one test card for every shot was flagged as a copy of
    shot 1, and the demo could never reach a film). Without one: a test card, a different one per take and prompt."""
    import hashlib
    out = OUTPUTS / f"mock_{job['id']}.png"
    prompt = (job["params"].get("prompt") or "").lower()
    seed = int(hashlib.sha1(f"{prompt}|{job.get('take') or 1}".encode()).hexdigest(), 16)
    ref = _ref_path(job)
    if ref:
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
    hue = seed % 360
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=768x1024",
                    "-vf", f"hue=h={hue}", "-frames:v", "1", str(out)], check=True, timeout=60)
    return str(out)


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
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    f"testsrc2=size={w}x{h}:rate=24", "-t", secs,
                    "-pix_fmt", "yuv420p", str(out)], check=True, timeout=120)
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
        tid = "mock_" + job["id"]
        inp = job["inputs"]
        if job["task_type"] in ("text_to_video", "image_to_video"):
            out = _test_pattern(job)  # a generated clip, not the still image
        elif job["task_type"] == "talking_video":
            out = _talking(job)
        elif job["task_type"] == "image_gen" or (job["task_type"] == "photo_edit" and inp.get("mask")):
            # a partial edit shows a test card inside the painted part, so the mask can be checked
            out = _test_image(job)
        elif job["task_type"] in ("tts", "sfx", "music", "video_sfx"):
            out = _test_tone(job)
        elif job["task_type"] == "dub":
            out = inp.get("audio_in")
        elif job["task_type"] in ("video_upscale", "frame_rate"):
            out = inp.get("video")
        else:
            out = inp.get("image") or inp.get("reference") or inp.get("character")
        _tasks[tid] = {"start": time.time(), "output": out}
        return tid

    async def poll(self, task_id):
        t = _tasks.get(task_id)
        if not t:  # server restarted mid-render
            return PollResult(status="failed", error="Mock task lost after restart.")
        p = (time.time() - t["start"]) / RENDER_SECONDS
        if p < 1:
            return PollResult(status="running", progress=round(p, 2))
        return PollResult(status="succeeded", progress=1, output=t["output"], credits=0)
