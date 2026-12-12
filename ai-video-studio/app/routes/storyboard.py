"""Storyboard film: shots, keyframes, fixes, animating and assembling."""
import asyncio

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .. import products, recipes
from .generate import photo_edit_job
from .runs import _run_or_404

api = APIRouter()


# ---------- storyboard film ----------
class KeyReq(BaseModel):
    count: int = Field(1, ge=1, le=4)


class ShotReq(BaseModel):
    text: str | None = Field(None, max_length=400)
    pick: str | None = None
    approve: bool | None = None
    camera: str | None = None
    video: str | None = None


class AnimateReq(BaseModel):
    takes: int = Field(1, ge=1, le=3)
    shots: list[int] | None = None        # more clips for these shots (0-based); default: approved shots with none
    compare: bool = False                 # also one clip per shot on the runner-up model
    priority: str | None = None           # balanced | cheapest | best (kept on the run)


@api.post("/api/runs/{rid}/shots/{i}/keyframes")
async def sb_keyframes(rid: str, i: int, req: KeyReq):
    _run_or_404(rid)
    try:
        return await recipes.new_keyframes(rid, i, req.count)
    except ValueError as e:
        raise HTTPException(400, str(e))


class ShotFixReq(BaseModel):
    instruction: str = Field(min_length=3, max_length=500)
    mask: str                                   # data URL of the painted part
    asset: str | None = None                    # which take to fix (default: the one in use)
    quote_only: bool = False


@api.post("/api/runs/{rid}/shots/{i}/fix")
async def sb_fix(rid: str, i: int, req: ShotFixReq):
    """Change only the painted part of a shot's still (about 11 credits); the result is offered as a new take."""
    run = _run_or_404(rid)
    shots = run["fields"].get("_shots") or []
    if not 0 <= i < len(shots):
        raise HTTPException(400, "No such shot.")
    sh = shots[i]
    src = req.asset or sh["key"]
    if src not in sh.get("takes", []):
        raise HTTPException(400, "Pick one of this shot's stills.")
    card = products.get(run["fields"].get("product_card"))
    j = photo_edit_job(src, req.instruction.strip().rstrip(".") + ". Unbranded: no logos or text.", req.mask,
                       [r["asset"] for r in products.refs(card)] if card else None, quote_only=req.quote_only)
    if req.quote_only:
        return j
    try:
        return recipes.track_shot_fix(rid, i, j["id"])
    except ValueError as e:
        raise HTTPException(400, str(e))


@api.post("/api/runs/{rid}/shots/{i}/find")
async def sb_find(rid: str, i: int):
    """Find the product in this shot's still with Claude (about $0.02)."""
    _run_or_404(rid)
    try:
        return await asyncio.to_thread(recipes.find_product, rid, i)
    except ValueError as e:
        raise HTTPException(400, str(e))


class ShotListReq(BaseModel):
    op: str = Field(pattern="^(add|duplicate|remove|undo_remove|move)$")
    i: int | None = Field(None, ge=0, le=20)
    to: int | None = Field(None, ge=0, le=20)
    text: str | None = Field(None, max_length=400)
    camera: str | None = Field(None, max_length=40)


@api.post("/api/runs/{rid}/shot-list")
def sb_shot_list(rid: str, req: ShotListReq):
    """Add, duplicate, move or remove a shot; free (a new shot's still is made and priced separately)."""
    _run_or_404(rid)
    try:
        return recipes.edit_shots(rid, req.op, req.i, req.to, req.text, req.camera)
    except ValueError as e:
        raise HTTPException(400, str(e))


@api.post("/api/runs/{rid}/shots/{i}")
def sb_shot(rid: str, i: int, req: ShotReq):
    _run_or_404(rid)
    try:
        return recipes.shot_update(rid, i, req.pick, req.approve, req.camera, req.video, req.text)
    except ValueError as e:
        raise HTTPException(400, str(e))


@api.get("/api/runs/{rid}/animate/quote")
def sb_quote(rid: str, takes: int = 1, shot: int | None = None, compare: bool = False, priority: str | None = None):
    _run_or_404(rid)
    return recipes.animate_quote(rid, max(1, min(3, takes)), [shot] if shot is not None else None, compare, priority)


@api.post("/api/runs/{rid}/animate")
async def sb_animate(rid: str, req: AnimateReq):
    _run_or_404(rid)
    try:
        return await recipes.animate(rid, req.takes, req.shots, req.compare, req.priority)
    except ValueError as e:
        raise HTTPException(400, str(e))


@api.post("/api/runs/{rid}/use-suggested")
def sb_use_suggested(rid: str):
    """Pick the suggested clip for every shot without a pick (the person confirmed first). Free."""
    _run_or_404(rid)
    try:
        return recipes.use_suggested(rid)
    except ValueError as e:
        raise HTTPException(400, str(e))


@api.post("/api/runs/{rid}/assemble")
async def sb_assemble(rid: str):
    _run_or_404(rid)
    try:
        return await recipes.assemble(rid)
    except ValueError as e:
        raise HTTPException(400, str(e))
