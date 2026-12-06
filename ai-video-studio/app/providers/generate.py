"""Text-to-video, image-to-video and video editing through the Runway API.

Request formats were read from the API's own validation errors on 2026-12-06 (no paid calls):
- veo3.1   POST /v1/text_to_video | /v1/image_to_video: duration 4/6/8, audio (bool),
           ratio 1280:720, 720:1280, 1080:1920, 1920:1080
- gen4.5   text_to_video: duration 2-10, ratio 1280:720, 720:1280
           image_to_video: duration 2-10, ratio 1280:720, 720:1280, 1104:832, 960:960, 832:1104, 1584:672
- aleph2   POST /v1/video_to_video: videoUri, promptText; keyframes optional; input 2-30 s, <=30 fps
Prices from https://docs.dev.runwayml.com/guides/pricing (read 2026-12-05): gen4.5 12 credits/s,
veo3.1 40/s with audio and 20/s without, aleph2 28/s with a 56-credit minimum.
"""
import math

from ..config import RUNWAY
from .base import Estimate
from .runway import RunwayProvider


def _usd(credits: float) -> float:
    return round(credits * RUNWAY["usd_per_credit"], 2)


class _Gen(RunwayProvider):
    """Shared submit for prompt (+ optional first frame) generation."""
    durations: list[int] = []
    ratios: dict[str, list[str]] = {}
    audio_option = False

    def options(self) -> dict:
        return {t: {"durations": self.durations, "ratios": self.ratios[t], "audio": self.audio_option}
                for t in self.tasks}

    def check(self, task_type: str, params: dict) -> None:
        if int(params.get("duration", 0)) not in self.durations:
            raise ValueError(f"{self.name} makes {', '.join(map(str, self.durations))} second clips.")
        if params.get("ratio") not in self.ratios[task_type]:
            raise ValueError(f"{self.name} can't make {params.get('ratio')} for this task.")

    def body(self, job: dict, image_uri: str | None) -> dict:
        p = job["params"]
        b = {"model": self.model, "promptText": p["prompt"][:1000], "duration": int(p["duration"]),
             "ratio": p["ratio"]}
        if image_uri:
            b["promptImage"] = image_uri
        return b

    async def submit(self, job):
        path = "/v1/image_to_video" if job["task_type"] == "image_to_video" else "/v1/text_to_video"
        async with self._client() as c:
            img = await self._upload(c, job["inputs"]["image"]) if job["task_type"] == "image_to_video" else None
            r = await c.post(path, json=self.body(job, img))
            if r.status_code >= 400:
                raise RuntimeError(f"Runway {r.status_code}: {r.text[:300]}")
            return r.json()["id"]


class Gen45Provider(_Gen):
    id = "gen45"
    name = "Runway Gen-4.5"
    model = "gen4.5"
    tasks = {"text_to_video", "image_to_video"}
    durations = list(range(2, 11))
    ratios = {"text_to_video": ["720:1280", "1280:720"],
              "image_to_video": ["720:1280", "1280:720", "832:1104", "1104:832", "960:960", "1584:672"]}

    def estimate(self, task_type, params, inputs):
        secs = int(params.get("duration") or 5)
        return Estimate(secs, 12 * secs, _usd(12 * secs), "Gen-4.5: 12 credits per second.")


class VeoProvider(_Gen):
    id = "veo"
    name = "Google Veo 3.1 (via Runway)"
    model = "veo3.1"
    tasks = {"text_to_video", "image_to_video"}
    durations = [4, 6, 8]
    ratios = {t: ["720:1280", "1280:720", "1080:1920", "1920:1080"] for t in ("text_to_video", "image_to_video")}
    audio_option = True

    def estimate(self, task_type, params, inputs):
        secs = int(params.get("duration") or 8)
        rate = 40 if params.get("audio", True) else 20
        return Estimate(secs, rate * secs, _usd(rate * secs),
                        f"Veo 3.1: {rate} credits per second {'with' if rate == 40 else 'without'} sound.")

    def body(self, job, image_uri):
        b = super().body(job, image_uri)
        b["audio"] = bool(job["params"].get("audio", True))
        return b


class AlephProvider(RunwayProvider):
    id = "aleph"
    name = "Runway Aleph 2 (video edit)"
    model = "aleph2"
    tasks = {"video_edit"}

    def options(self) -> dict:
        return {"video_edit": {"min_seconds": 2, "max_seconds": 30}}

    def estimate(self, task_type, params, inputs):
        secs = inputs.get("reference_seconds") or 5
        credits = max(56, round(28 * secs))
        return Estimate(secs, credits, _usd(credits), "Aleph 2: 28 credits per second, 56 minimum.")

    async def submit(self, job):
        async with self._client() as c:
            vid = await self._upload(c, job["inputs"]["reference"])
            body = {"model": self.model, "videoUri": vid, "promptText": job["params"]["prompt"][:1000]}
            r = await c.post("/v1/video_to_video", json=body)
            if r.status_code >= 400:
                raise RuntimeError(f"Runway {r.status_code}: {r.text[:300]}")
            return r.json()["id"]


# ---------- video upscaling and frame rate (POST /v1/video_upscale) ----------
# Prices (https://docs.dev.runwayml.com/guides/pricing, "Video Upscale Pricing"): billed per output
# frame, credits = ceil(rate x fps x seconds / 0.01); 720p and 1k $0.007, 2k $0.009, 4k $0.012 per frame.
# enhance_frame_rate: 1 credit per 2 s. Input up to 30 s (upscale) or 300 s (frame rate).
UPSCALE_RATE = {"720p": 0.007, "1k": 0.007, "2k": 0.009, "4k": 0.012}
FRAME_RATES = ["24", "25", "30", "48", "50", "60", "120"]


class VideoUpscale(RunwayProvider):
    id, name, model = "vupscale", "Magnific video upscaler", "magnific_video_upscaler_creative"
    tasks = {"video_upscale"}

    def options(self) -> dict:
        return {"video_upscale": {"resolutions": list(UPSCALE_RATE), "flavors": ["natural", "vivid"], "max_seconds": 30}}

    def estimate(self, task_type, params, inputs):
        secs, fps = inputs.get("reference_seconds") or 5, inputs.get("fps") or 24
        usd = UPSCALE_RATE.get(params.get("resolution", "2k"), 0.009) * fps * secs
        credits = max(1, math.ceil(round(usd / 0.01, 6)))
        return Estimate(secs, credits, _usd(credits),
                        f"{params.get('resolution', '2k')}: {fps:g} fps × {secs:.1f} s = {round(fps * secs)} frames.")

    async def submit(self, job):
        p = job["params"]
        async with self._client() as c:
            uri = await self._upload(c, job["inputs"]["video"])
            body = {"model": self.model, "videoUri": uri, "resolution": p.get("resolution", "2k"),
                    "flavor": p.get("flavor", "natural"), "creativity": int(p.get("creativity", 10)),
                    "fpsBoost": bool(p.get("fps_boost", False))}
            r = await c.post("/v1/video_upscale", json=body)
            if r.status_code >= 400:
                raise RuntimeError(f"Runway {r.status_code}: {r.text[:300]}")
            return r.json()["id"]


class FrameRate(RunwayProvider):
    id, name, model = "framerate", "Frame rate converter", "enhance_frame_rate"
    tasks = {"frame_rate"}

    def options(self) -> dict:
        return {"frame_rate": {"rates": FRAME_RATES}}

    def estimate(self, task_type, params, inputs):
        secs = inputs.get("reference_seconds") or 5
        credits = max(1, math.ceil(secs / 2))
        return Estimate(secs, credits, _usd(credits), "1 credit per 2 seconds.")

    async def submit(self, job):
        async with self._client() as c:
            uri = await self._upload(c, job["inputs"]["video"])
            body = {"model": self.model, "videoUri": uri, "targetFramerate": str(job["params"].get("fps", "60"))}
            r = await c.post("/v1/video_upscale", json=body)
            if r.status_code >= 400:
                raise RuntimeError(f"Runway {r.status_code}: {r.text[:300]}")
            return r.json()["id"]
