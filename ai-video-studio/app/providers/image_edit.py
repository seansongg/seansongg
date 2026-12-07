"""Photo clean-up (remove clutter, empty the hands) with Gemini image editing via the Runway API.

POST /v1/text_to_image, model gemini_image3.1_flash, referenceImages [{uri}], ratio from the
list the API returns on a bad request (checked 2026-12-06). Two real edits cost 11 credits each
at 1536:2752; the docs pricing for this model was not checked, so the estimate is that figure.
"""
from .. import regions
from ..config import RUNWAY
from .base import Estimate
from .runway import RunwayProvider

RATIOS = ["1536:2752", "2752:1536", "1696:2528", "2528:1696", "1792:2400", "2400:1792", "2048:2048"]
OBSERVED_CREDITS = 11


def closest_ratio(w: int | None, h: int | None) -> str:
    if not (w and h):
        return RATIOS[0]
    a = w / h
    return min(RATIOS, key=lambda r: abs(int(r.split(":")[0]) / int(r.split(":")[1]) - a))


class GeminiEditProvider(RunwayProvider):
    id = "gemini_edit"
    name = "Gemini image edit (via Runway)"
    model = "gemini_image3.1_flash"
    tasks = {"photo_edit"}

    def estimate(self, task_type, params, inputs):
        return Estimate(None, OBSERVED_CREDITS, round(OBSERVED_CREDITS * RUNWAY["usd_per_credit"], 2),
                        "About 11 credits per edit (observed).")

    async def submit(self, job):
        inp, prm = job["inputs"], job["params"]
        instruction = prm["instruction"].strip()
        refs = inp.get("refs") or []
        if inp.get("mask"):   # partial edit: only the painted part may change
            prompt = regions.prompt(instruction, inp["mask"]["where"], len(refs))
        else:
            prompt = (f"Edit this photo: {instruction}. Fill removed areas with the surroundings already in "
                      "the photo. Keep every person completely unchanged: same face, hair, clothes, pose and "
                      "position. Photorealistic, same camera angle and lighting.")
        async with self._client() as c:
            uris = [{"uri": await self._upload(c, inp["image"])}]
            for r in refs:
                uris.append({"uri": await self._upload(c, r["path"])})
            body = {"model": self.model, "promptText": prompt[:3000],
                    "ratio": closest_ratio(inp.get("width"), inp.get("height")),
                    "referenceImages": uris}
            r = await c.post("/v1/text_to_image", json=body)
            if r.status_code >= 400:
                raise RuntimeError(f"Runway {r.status_code}: {r.text[:300]}")
            return r.json()["id"]


IMAGE_TASKS = {"photo_edit", "image_gen", "image_upscale"}


def output_suffix(task_type: str) -> str:
    return ".png" if task_type in IMAGE_TASKS else ".mp4"

