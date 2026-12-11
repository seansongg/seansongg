"""Direction: presets, filling and checking a shot list, copying an ad's structure."""
import asyncio
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .. import assets, direction, structure, products, recipes

api = APIRouter()


class DirFillReq(BaseModel):
    preset: str
    product_name: str = Field("", max_length=200)
    product_card: str | None = None
    place: str = Field("", max_length=200)


class StructureReq(BaseModel):
    video: str                        # asset id of the ad whose structure to copy
    product_name: str = Field("", max_length=200)
    start: float = Field(0.0, ge=0)       # seconds: where the ad starts and ends in the video (a screen recording
    end: float | None = Field(None, gt=0)  # has the player's buttons before it and other screens after it)


@api.post("/api/structure")
async def copy_structure(req: StructureReq):
    """The structure of an ad (cuts, shot lengths, camera moves, look), as a storyboard to fill in. Free."""
    a = assets.get(req.video)
    if a["kind"] != "video":
        raise HTTPException(400, "Choose a video.")
    try:
        an = await asyncio.to_thread(structure.analyse, Path(a["path"]), req.start, req.end)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return {"analysis": an, "storyboard": structure.to_storyboard(an, (req.product_name or "the product").strip())}


class DirCheckReq(BaseModel):
    shots: str = Field("", max_length=4000)
    look: str = Field("", max_length=2000)


@api.get("/api/direction/presets")
def direction_presets():
    return direction.presets()


@api.post("/api/direction/fill")
def direction_fill(req: DirFillReq):
    """A preset's shots and look, filled with this product and its distinctive part. Free."""
    try:
        return direction.fill(req.preset, req.product_name, products.get(req.product_card) if req.product_card else None, req.place)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@api.post("/api/direction/check")
def direction_check(req: DirCheckReq):
    """Direction notes for shots being written, before any still is made. Free."""
    try:
        shots = recipes.parse_shots(req.shots)
    except ValueError as e:
        return {"notes": [{"level": "warn", "shot": None, "text": str(e), "fix": ""}]}
    return {"notes": direction.check(shots, None, req.look)}
