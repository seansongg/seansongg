"""Image generation (a Midjourney-style grid) and upscaling through the Runway API.

Formats were read from the API's own validation messages and prices from
https://docs.dev.runwayml.com/guides/pricing (read 2026-12-06):
- POST /v1/text_to_image: promptText, ratio (per-model list), referenceImages
  - gemini_image3.1_flash (Nano Banana 2): 7 credits per 1K image; up to 14 refs {uri, tag, subject}
  - gemini_image3_pro (Nano Banana Pro): 20 credits per 1K/2K image; same refs
  - gpt_image_2: quality low/medium/high = 1/5/20 credits at 1K-2K; up to 16 refs, by order
  - ideogram_4_5: quality very_low/low/medium/high = 1/4/8/25 credits; up to 5 refs; best at lettering
  - seedream5.5: 2 credits per 1K image + 0.8 per reference, rounded up; refs by order ("Figure 1")
  - gen4_image: 8 credits per 1080p image; up to 3 refs {uri, tag} used as @tag in the prompt; seed
- POST /v1/image_upscale, magnific_precision_upscaler_v2: imageUri, scaleFactor 2/4/8/16;
  25 credits per image, 150 when the output exceeds 4096 px.
One image per job: a grid of four is four takes, so each can be reviewed, varied or upscaled alone.
"""
import math
import re

from ..config import RUNWAY
from .base import Estimate
from .runway import RunwayProvider

ASPECTS = {"1:1": 1.0, "4:5": 0.8, "3:4": 0.75, "2:3": 2 / 3, "9:16": 0.5625,
           "5:4": 1.25, "4:3": 4 / 3, "3:2": 1.5, "16:9": 16 / 9, "21:9": 21 / 9}
TAG_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{2,15}$")


def _usd(c: float) -> float:
    return round(c * RUNWAY["usd_per_credit"], 2)


def _closest(ratios: list[str], aspect: str) -> str:
    a = ASPECTS.get(aspect, 1.0)
    return min(ratios, key=lambda r: abs(math.log((int(r.split(":")[0]) / int(r.split(":")[1])) / a)))


class _ImageGen(RunwayProvider):
    tasks = {"image_gen"}
    ratios: list[str] = []
    max_refs = 0
    ref_style = "order"           # "tag" (prompt can say @tag), "tag_subject" (+ person/object), "order"
    qualities: dict[str, float] = {}
    default_quality: str | None = None
    per_image = 0.0
    per_ref = 0.0
    strength = ""

    def options(self) -> dict:
        aspects = sorted({min(ASPECTS, key=lambda k: abs(math.log(int(r.split(':')[0]) / int(r.split(':')[1]) / ASPECTS[k])))
                          for r in self.ratios}, key=lambda k: ASPECTS[k])
        return {"image_gen": {"aspects": aspects, "max_refs": self.max_refs, "ref_style": self.ref_style,
                              "qualities": list(self.qualities), "default_quality": self.default_quality,
                              "strength": self.strength}}

    def check(self, task_type, params):
        refs = params.get("refs") or []
        if len(refs) > self.max_refs:
            raise ValueError(f"{self.name} takes at most {self.max_refs} reference images.")
        for r in refs:
            if r.get("tag") and not TAG_RE.match(r["tag"]):
                raise ValueError(f"Tag '{r['tag']}': 3-16 letters, digits or _, starting with a letter.")
        if self.qualities and params.get("quality") and params["quality"] not in self.qualities:
            raise ValueError(f"Quality must be one of {', '.join(self.qualities)}.")

    def estimate(self, task_type, params, inputs):
        q = params.get("quality") or self.default_quality
        per = self.qualities.get(q, self.per_image) if self.qualities else self.per_image
        credits = math.ceil(per + self.per_ref * len(params.get("refs") or []))
        return Estimate(None, credits, _usd(credits), f"{self.name}: about {credits} credits per image.")

    def ref_body(self, ref: dict, uri: str) -> dict:
        if self.ref_style == "order":
            return {"uri": uri}
        b = {"uri": uri}
        if ref.get("tag"):
            b["tag"] = ref["tag"]
        if self.ref_style == "tag_subject" and ref.get("person"):
            b["subject"] = "human"
        return b

    async def submit(self, job):
        p, inp = job["params"], job["inputs"]
        async with self._client() as c:
            refs = []
            for ref in inp.get("refs", []):
                refs.append(self.ref_body(ref, await self._upload(c, ref["path"])))
            body = {"model": self.model, "promptText": p["prompt"][:3000], "ratio": _closest(self.ratios, p.get("aspect", "1:1"))}
            if refs:
                body["referenceImages"] = refs
            if self.qualities:
                body["quality"] = p.get("quality") or self.default_quality
            r = await c.post("/v1/text_to_image", json=body)
            if r.status_code >= 400:
                raise RuntimeError(f"Runway {r.status_code}: {r.text[:300]}")
            return r.json()["id"]


class NanoBanana2(_ImageGen):
    id, name, model = "nano2", "Nano Banana 2 (Gemini)", "gemini_image3.1_flash"
    ratios = ["1024:1024", "832:1248", "1248:832", "864:1184", "1184:864", "896:1152", "1152:896",
              "768:1344", "1344:768", "1536:672"]
    max_refs, ref_style, per_image = 14, "tag_subject", 7
    strength = "Keeps people and products consistent across images. Good default."


class NanoBananaPro(_ImageGen):
    id, name, model = "nanopro", "Nano Banana Pro (Gemini)", "gemini_image3_pro"
    ratios = ["1024:1024", "832:1248", "1248:832", "864:1184", "1184:864", "896:1152", "1152:896",
              "768:1344", "1344:768", "1536:672"]
    max_refs, ref_style, per_image = 14, "tag_subject", 20
    strength = "Highest detail and realism."


class GptImage2(_ImageGen):
    id, name, model = "gptimage", "GPT Image 2 (OpenAI)", "gpt_image_2"
    ratios = ["1920:1920", "1536:1920", "1440:1920", "1280:1920", "1088:1920", "1920:1536", "1920:1440",
              "1920:1280", "1920:1088", "2048:880"]
    max_refs, ref_style = 16, "order"
    qualities, default_quality = {"low": 1, "medium": 5, "high": 20}, "medium"
    strength = "Follows long, precise instructions; good at layouts."


class Ideogram45(_ImageGen):
    id, name, model = "ideogram", "Ideogram 4.5", "ideogram_4_5"
    ratios = ["1024:1024", "896:1120", "864:1152", "832:1248", "720:1280", "1120:896", "1152:864",
              "1248:832", "1280:720"]
    max_refs, ref_style = 5, "order"
    qualities, default_quality = {"very_low": 1, "low": 4, "medium": 8, "high": 25}, "medium"
    strength = "Best for words in the image: posters, packaging, headlines."


class Seedream55(_ImageGen):
    id, name, model = "seedream", "Seedream 5.5 (ByteDance)", "seedream5.5"
    ratios = ["1024:1024", "864:1152", "832:1248", "800:1424", "1152:864", "1248:832", "1424:800", "1568:672"]
    max_refs, ref_style, per_image, per_ref = 4, "order", 2, 0.8
    strength = "Fast and cheapest; good for exploring ideas."


class Gen4Image(_ImageGen):
    id, name, model = "gen4img", "Runway Gen-4 Image", "gen4_image"
    ratios = ["1080:1080", "1080:1440", "1440:1080", "1080:1920", "1920:1080"]
    max_refs, ref_style, per_image = 3, "tag", 8
    strength = "Name references in the prompt with @tag (e.g. @hero in @studio)."


class MagnificUpscale(RunwayProvider):
    id, name, model = "magnific", "Magnific upscaler", "magnific_precision_upscaler_v2"
    tasks = {"image_upscale"}

    def estimate(self, task_type, params, inputs):
        w, h = inputs.get("width") or 1024, inputs.get("height") or 1024
        big = max(w, h) * int(params.get("scale", 2)) > 4096
        credits = 150 if big else 25
        return Estimate(None, credits, _usd(credits), f"Magnific: {credits} credits ({'over' if big else 'up to'} 4096 px).")

    async def submit(self, job):
        async with self._client() as c:
            uri = await self._upload(c, job["inputs"]["image"])
            body = {"model": self.model, "imageUri": uri, "scaleFactor": int(job["params"].get("scale", 2))}
            r = await c.post("/v1/image_upscale", json=body)
            if r.status_code >= 400:
                raise RuntimeError(f"Runway {r.status_code}: {r.text[:300]}")
            return r.json()["id"]


IMAGE_PROVIDERS = (NanoBanana2(), NanoBananaPro(), GptImage2(), Ideogram45(), Seedream55(), Gen4Image(), MagnificUpscale())
