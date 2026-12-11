"""3D product files: the viewer's rendered angles become product photos, its turns become turntable clips, and a saved
angle can be placed in a background scene with shadows. All free, made on this computer."""
import base64
import io
import json
import re
import tempfile
import uuid
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from .. import assets, model3d, place, store
from ..config import INPUTS, OUTPUTS

api = APIRouter()

_COLOUR = re.compile(r"^#[0-9a-fA-F]{6}$")
_ANGLE = re.compile(r"^[\w .'-]{1,40}$")


def _model(aid: str) -> dict:
    a = assets.get(aid)
    if a.get("kind") != "model":
        raise HTTPException(400, "That file isn't a 3D model.")
    return a


def _bg(background: str) -> str | None:
    if background in ("", "none", "transparent"):
        return None
    if not _COLOUR.match(background):
        raise HTTPException(400, "Background must be a colour like #ffffff, or none.")
    return background


@api.post("/api/models3d/demo")
def demo_model():
    """A made-up teal mug to try the screen with before any real product file exists."""
    tmp = Path(tempfile.gettempdir()) / f"mug_{uuid.uuid4().hex}.glb"
    a = assets.register(model3d.mug(tmp), origin="3d:demo")
    return {k: v for k, v in a.items() if k != "path"}


@api.post("/api/models3d/{aid}/stills")
async def stills(aid: str, frames: list[UploadFile] = File(...), angles: list[str] = Form(default=[]),
                 background: str = Form("none")):
    """Each rendered angle as a product photo (see-through by default), ready for any flow that takes one."""
    a = _model(aid)
    if not 1 <= len(frames) <= 12:
        raise HTTPException(400, "Send 1 to 12 angles at a time.")
    bg = _bg(background)
    out = []
    for i, f in enumerate(frames):
        angle = angles[i] if i < len(angles) else f"angle {i + 1}"
        if not _ANGLE.match(angle):
            raise HTTPException(400, "Angle names are short words.")
        tmp = Path(tempfile.gettempdir()) / f"m3_{uuid.uuid4().hex}.png"
        model3d.still(await f.read(), tmp, bg)
        new = assets.register(tmp, origin=f"3d:{a['id']}:{angle}")
        out.append({k: v for k, v in new.items() if k != "path"} | {"angle": angle})
    return {"stills": out}


@api.post("/api/models3d/{aid}/turntable")
async def turntable(aid: str, frames: list[UploadFile] = File(...), fps: int = Form(12),
                    background: str = Form("#ffffff")):
    """A full turn of the model as an .mp4 (made on this computer)."""
    a = _model(aid)
    if len(frames) > model3d.MAX_FRAMES:
        raise HTTPException(400, f"A turntable takes at most {model3d.MAX_FRAMES} frames.")
    data = [await f.read() for f in frames]
    tmp = Path(tempfile.gettempdir()) / f"tt_{uuid.uuid4().hex}.mp4"
    model3d.turntable(data, tmp, fps, _bg(background) or "#ffffff")
    new = assets.register(tmp, origin=f"3d:{a['id']}:turntable")
    return {k: v for k, v in new.items() if k != "path"}


# ---------------------------------------------------------------- placing a saved angle in a scene

class PlaceReq(BaseModel):
    product: str                                  # a saved angle (see-through picture)
    background: str                               # a picture: an uploaded or demo asset (as_...) or a finished image job
    x: float = Field(0.5, ge=0, le=1)             # where the product's foot stands, as fractions of the frame
    y: float = Field(0.8, ge=0, le=1)
    height: float = Field(0.45, ge=0.05, le=0.95)  # the product's height as a fraction of the frame
    shadow: str = "auto"
    light: str = "subtle"
    preview: bool = False


def _picture(ref: str) -> Path:
    if ref.startswith("as_"):
        a = assets.get(ref)
        if a.get("kind") != "image":
            raise HTTPException(400, "Pick a picture.")
        return Path(a["path"])
    j = store.get_job(ref)
    if not j or j["status"] != "succeeded" or not str(j.get("output_path") or "").lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
        raise HTTPException(400, "Pick a finished picture.")
    return OUTPUTS / j["output_path"]


@api.post("/api/place")
def place_product(req: PlaceReq):
    """The saved angle standing in the background, with shadows; a preview to look at, or the full picture saved."""
    from PIL import Image
    prod = _picture(req.product)
    with Image.open(prod) as im:
        if im.mode != "RGBA":
            raise HTTPException(400, "Use a see-through angle saved from the 3D screen.")
        product = im.copy()
    with Image.open(_picture(req.background)) as im:
        bg = im.convert("RGB")
    try:
        out, info = place.place(product, bg, req.x, req.y, req.height, req.shadow, req.light,
                                width=900 if req.preview else None)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    if req.preview:
        buf = io.BytesIO()
        out.save(buf, "JPEG", quality=85)
        return {"image": "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode(), "info": info}
    tmp = Path(tempfile.gettempdir()) / f"place_{uuid.uuid4().hex}.jpg"
    out.save(tmp, "JPEG", quality=94)
    a = assets.register(tmp, origin=f"place:{req.product}:{req.background}")
    return {k: v for k, v in a.items() if k != "path"} | {"info": info}


@api.post("/api/place/demo-backgrounds")
def demo_backgrounds():
    """Three made-up scenes to try placing in, offline (stand-ins for generated backgrounds). Made once."""
    keep = INPUTS / "demo_backgrounds.json"
    try:
        known = json.loads(keep.read_text())
        found = [assets.get(k["id"]) | {"name": k["name"]} for k in known]
        return {"backgrounds": [{k: v for k, v in a.items() if k != "path"} for a in found]}
    except Exception:  # noqa: BLE001 - none yet, or one was removed: make them again
        pass
    out = []
    for name, im in place.demo_backgrounds():
        tmp = Path(tempfile.gettempdir()) / f"bg_{uuid.uuid4().hex}.jpg"
        im.save(tmp, "JPEG", quality=92)
        a = assets.register(tmp, origin="place:demo")
        out.append({k: v for k, v in a.items() if k != "path"} | {"name": name})
    keep.write_text(json.dumps([{"id": a["id"], "name": a["name"]} for a in out]))
    return {"backgrounds": out}


@api.get("/api/place/camera")
def camera(background: str, foot: float = 0.75):
    """How high the background's camera seems to be where the product stands (foot: a fraction of the height), so
    the 3D angle can be saved from the same height."""
    from PIL import Image
    with Image.open(_picture(background)) as im:
        return place.camera_for(im.convert("RGB"), min(0.98, max(0.05, foot)))
