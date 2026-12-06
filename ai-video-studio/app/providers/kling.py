"""Kling 4 through the Runway Dev API (one key, one bill, same task polling as Act-Two).

From https://docs.dev.runwayml.com/api/ (read 2026-12-05/06):
- POST /v1/image_to_video, model kling_4
- promptImage: first frame; references: up to 10 images [{uri}]; referenceVideos: up to 5
  videos [{uri}] "whose style, motion or camera work should guide the output", <= 30 s total
- duration 3-30; ratio auto_720p / auto_1080p / auto_4k ("keeps the input media framing")
Pricing (https://docs.dev.runwayml.com/guides/pricing, list prices from 2026-12-01), 720p with
an input video: 9.4 credits per second of output + 9.4 per second of the longer of input video
and output. A real 8 s job was quoted 151 credits, which matches.

Tested 2026-12-06: one photo + an 8 s single-dancer clip gave full-body dance with the face and
room kept. Clothing pattern (stripes) was lost, so the prompt asks to keep clothing.
"""
from ..config import RUNWAY
from .base import Estimate
from .runway import RunwayProvider

DEFAULT_PROMPT = (
    "The person in the image dances the exact choreography from the reference video, copying only "
    "its body movements and rhythm. Keep the person's face, hair and clothing, including any "
    "patterns, exactly as in the image, in the same place. Full body always in frame, fixed camera, "
    "natural body proportions, no other people, no text."
)
RATE_720P = 9.4  # credits per second, charged on output and again on max(input video, output)


class KlingProvider(RunwayProvider):
    id = "kling"
    name = "Kling 4 (via Runway)"
    model = "kling_4"
    tasks = {"performance"}

    def estimate(self, task_type, params, inputs):
        secs = inputs.get("reference_seconds")
        if secs is None:
            return Estimate(None, None, None, "Length unknown until the video is read.")
        out = min(30, max(3, round(secs)))
        credits = round(RATE_720P * out + RATE_720P * max(secs, out))
        return Estimate(out, credits, round(credits * RUNWAY["usd_per_credit"], 2),
                        "Kling 4 at 720p: 9.4 credits/s of output plus 9.4/s of reference video.")

    async def submit(self, job):
        inp, prm = job["inputs"], job["params"]
        if inp.get("character_type") != "image":
            raise RuntimeError("Kling needs a photo of the person, not a video.")
        secs = inp.get("reference_seconds") or 5
        async with self._client() as c:
            img = await self._upload(c, inp["character"])
            ref = await self._upload(c, inp["reference"])
            body = {
                "model": "kling_4",
                "promptImage": img,
                "references": [{"uri": img}],          # same photo again as the identity reference
                "referenceVideos": [{"uri": ref}],
                "promptText": prm.get("prompt") or DEFAULT_PROMPT,
                "duration": min(30, max(3, round(secs))),
                "ratio": "auto_720p",
            }
            r = await c.post("/v1/image_to_video", json=body)
            if r.status_code >= 400:
                raise RuntimeError(f"Runway {r.status_code}: {r.text[:300]}")
            return r.json()["id"]
