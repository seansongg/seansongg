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
    freq = {"tts": 220, "sfx": 880, "music": 330, "video_sfx": 660}.get(job["task_type"], 440)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=frequency={freq}:duration={float(secs):.2f}",
                    str(out)], check=True, timeout=60)
    return str(out)


def _test_image(job: dict) -> str:
    """A different test card per take, so a grid of four looks like four images."""
    out = OUTPUTS / f"mock_{job['id']}.png"
    hue = ((job.get("take") or 1) * 70) % 360
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=768x1024",
                    "-vf", f"hue=h={hue}", "-frames:v", "1", str(out)], check=True, timeout=60)
    return str(out)


def _test_pattern(job: dict) -> str:
    """A colour-bar clip of the requested length and shape, so downstream steps see a real video."""
    w, h = (int(v) for v in job["params"].get("ratio", "720:1280").split(":"))
    out = OUTPUTS / f"mock_{job['id']}.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    f"testsrc2=size={w}x{h}:rate=24", "-t", str(job["params"].get("duration", 4)),
                    "-pix_fmt", "yuv420p", str(out)], check=True, timeout=120)
    return str(out)
_tasks: dict[str, dict] = {}


class MockProvider(Provider):
    id = "mock"
    name = "Mock (offline demo)"
    model = "mock-1"
    tasks = {"performance", "photo_edit", "text_to_video", "image_to_video", "video_edit", "image_gen", "image_upscale",
             "tts", "sfx", "music", "video_sfx", "dub", "video_upscale", "frame_rate"}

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
                "tts": {"voices": VOICES, "expressive": False}, "dub": {"languages": DUB_LANGS}}

    def estimate(self, task_type, params, inputs):
        return Estimate(seconds=inputs.get("reference_seconds") or 5, credits=0, usd=0,
                        note="Demo only: returns the input unchanged.")

    async def submit(self, job):
        tid = "mock_" + job["id"]
        inp = job["inputs"]
        if job["task_type"] in ("text_to_video", "image_to_video"):
            out = _test_pattern(job)  # a generated clip, not the still image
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
