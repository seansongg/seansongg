"""3D product files: the viewer's rendered angles become product photos, its turns become turntable clips. Free."""
import re
import tempfile
import uuid
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from .. import assets, model3d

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
