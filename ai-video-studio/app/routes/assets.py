"""Uploads: photos and videos, their checks, a product's box and colour."""
import asyncio
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from .. import assets, checks, products
from .. import review as picreview

api = APIRouter()


class CheckReq(BaseModel):
    character: str | None = None
    reference: str | None = None
    start: float = 0
    end: float | None = None


@api.post("/api/assets")
async def upload(file: UploadFile = File(...)):
    a = await assets.save_upload(file)
    return {k: v for k, v in a.items() if k != "path"}


@api.get("/api/assets/{aid}")
def asset(aid: str):
    return {k: v for k, v in assets.get(aid).items() if k != "path"}


@api.post("/api/checks")
async def run_checks(req: CheckReq):
    out = {"character": [], "reference": []}
    if req.character:
        a = assets.get(req.character)
        if a["kind"] != "image":
            out["character"].append({"level": "warn", "code": "not_photo", "text": "Use a photo of the person."})
        else:
            out["character"] = await asyncio.to_thread(checks.photo_checks, Path(a["path"]), a)
    if req.reference:
        a = assets.get(req.reference)
        end = req.end if req.end is not None else (a.get("seconds") or 0)
        out["reference"] = await asyncio.to_thread(checks.reference_checks, Path(a["path"]), a, req.start, end)
    return out


class BoxReq(BaseModel):
    box: list[float] | None = Field(None, min_length=4, max_length=4)


@api.post("/api/assets/{aid}/box")
def asset_box(aid: str, req: BoxReq):
    """Mark where the product is in a picture (fractions of width and height), or clear it. Free."""
    try:
        assets.get(aid)
    except Exception:  # noqa: BLE001
        raise HTTPException(404, "No such picture.")
    try:
        return {"box": picreview.mark_box(aid, req.box)}
    except ValueError as e:
        raise HTTPException(400, str(e))


class ColourReq(BaseModel):
    box: list[float] = Field(min_length=4, max_length=4)


@api.post("/api/assets/{aid}/colour")
def asset_colour(aid: str, req: ColourReq):
    """The real colour inside a box of a photo, with plain words for it (free)."""
    a = assets.get(aid)
    if a["kind"] != "image":
        raise HTTPException(400, "Pick a photo.")
    hx = products.sample_colour(a["path"], req.box)
    return {"hex": hx, "name": products.colour_name(hx)}
