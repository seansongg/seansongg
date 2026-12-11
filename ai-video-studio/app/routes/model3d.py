"""3D product files: the viewer's rendered angles become product photos, its turns become turntable clips, and a saved
angle can be placed in a background scene with shadows. All free, made on this computer."""
import base64
import io
import json
import re
import tempfile
import uuid
from pathlib import Path

from functools import lru_cache

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from .. import assets, model3d, place, relight, scenelight, store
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
    lightset: str | None = None                    # the product relit to match the scene (POST .../lightset)
    contrast: str = "natural"                      # soft / natural / strong: how much brighter the lit side is
    stops: float = Field(0.0, ge=-1, le=1)         # brightness against today's still, in stops
    reflection: str = "none"                       # none / faint / clear: on a polished surface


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
    if req.contrast not in scenelight.CONTRAST or req.reflection not in place.REFLECT:
        raise HTTPException(400, "Unknown contrast or reflection setting.")
    if req.reflection != "none" and not req.lightset:
        raise HTTPException(400, "Match the light first: the reflection is rendered from below the surface.")
    with Image.open(_picture(req.background)) as im:
        bg = im.convert("RGB")
    extra, lit_info = {}, None
    if req.lightset:
        meta = _lightset(req.lightset)
        product, mirror, lit_info = _lit(req.lightset, req.contrast, req.light, round(req.stops * 3) / 3)
        extra = {"light": "off", "mirror": mirror, "reflection": req.reflection, "phi": meta["phi"],
                 "zoom": meta["zoom"], "light_az": meta.get("az")}
    else:
        with Image.open(_picture(req.product)) as im:
            if im.mode != "RGBA":
                raise HTTPException(400, "Use a see-through angle saved from the 3D screen.")
            product = im.copy()
        extra = {"light": req.light}
    try:
        out, info = place.place(product, bg, req.x, req.y, req.height, req.shadow,
                                width=900 if req.preview else None, **extra)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    if lit_info is not None:
        info["light"] = lit_info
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



# ---------------------------------------------------------------- matching the scene's light

def _prompt_of(background: str) -> str | None:
    """The description a generated background was made from (for gloss and light words), if it was made here."""
    for j in store.list_jobs(200):
        ra = (j.get("inputs") or {}).get("result_asset") or {}
        if ra.get("id") == background:
            return (j.get("params") or {}).get("prompt")
    return None


@lru_cache(64)
def _reading(background: str, x: float, y: float) -> tuple:
    from PIL import Image
    with Image.open(_picture(background)) as im:
        bg = im.convert("RGB")
    hz = place.horizon(bg, below=y)
    est = scenelight.estimate(bg, foot=(x, y), horizon=hz)
    return est, scenelight.hints(bg, (x, y), hz, _prompt_of(background))


def _estimate(background: str, x: float, y: float):
    return _reading(background, round(x * 20) / 20, round(y * 20) / 20)      # the same reading for nearby spots


@api.get("/api/place/light")
def scene_light(background: str, x: float = 0.5, y: float = 0.75):
    """Where the background's light comes from, in words, with the choices to render it with."""
    try:
        est, hint = _estimate(background, min(1.0, max(0.0, x)), min(0.98, max(0.05, y)))
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001 - an unreadable picture
        raise HTTPException(400, "That background can't be read.") from None
    auto = None
    if est["clear"]:
        az, el, _ = scenelight.render_light(est, "auto")
        auto = {"az": az, "el": el}
    return {"says": scenelight.describe(est), "clear": est["clear"], "confidence": est["confidence"],
            "azimuth": est["azimuth"], "elevation": est["elevation"], "ratio": est["ratio"], "auto": auto,
            "options": [{"value": v, "label": lab, "az": az, "el": el} for v, lab, az, el in scenelight.OPTIONS],
            "gloss": hint["gloss"], "light_word": hint["light_word"], "evidence": est["evidence"]}


@api.get("/api/place/light/{az}/{el}/{theta}.hdr")
def light_map(az: int, el: int, theta: int):
    """The light map for the viewer: the scene's window light alone, as Radiance .hdr (the viewer reads true light
    levels only from a path ending in .hdr). Fixed steps of 5 degrees keep the viewer's cache of maps small."""
    if az % 5 or el % 5 or theta % 5 or not (-180 <= az <= 180 and 0 <= el <= 90 and -360 <= theta <= 360):
        raise HTTPException(400, "Light maps come in steps of 5 degrees.")
    return Response(scenelight.light_hdr(az, el, theta), media_type="image/vnd.radiance",
                    headers={"Cache-Control": "public, max-age=31536000, immutable"})


def _lightset(lid: str) -> dict:
    if not re.fullmatch(r"ls_[0-9a-f]{12}", lid or ""):
        raise HTTPException(400, "Unknown light set: match the light again.")
    p = INPUTS / "lightsets" / f"{lid}.json"
    if not p.exists():
        raise HTTPException(400, "Unknown light set: match the light again.")
    return json.loads(p.read_text())


@lru_cache(16)
def _lit(lid: str, contrast: str, colour: str, stops: float):
    """The relit product and mirror for a light set and settings (no re-render: the server mixes the stored renders)."""
    from PIL import Image
    meta = _lightset(lid)
    paths = {k: Path(assets.get(v)["path"]) for k, v in meta["parts"].items()}
    with Image.open(paths["today"]) as t:
        today = t.copy()
    with Image.open(paths["mirror_today"]) as t:
        mirror_today = t.copy()
    if meta["choice"] == "studio":
        return today, mirror_today, {"says": "Studio light (as saved)", "notes": [], "check": {}}
    lt = scenelight.render_light(meta["est"], meta["choice"], contrast)
    with Image.open(paths["key"]) as k:
        key = k.copy()
    with Image.open(paths["mirror_key"]) as k:
        mirror_key = k.copy()
    out, params, info = relight.relight(today, key, lt[2], colour, meta["est"], stops)
    mirror = relight.apply(mirror_today, mirror_key, params)
    info.update({"says": meta["says"], "az": lt[0], "el": lt[1], "check": relight.check(today, out, lt[0])})
    return out, mirror, info


@api.post("/api/models3d/{aid}/lightset")
async def lightset(aid: str, today: UploadFile = File(...), mirror_today: UploadFile = File(...),
                   key: UploadFile | None = File(None), mirror_key: UploadFile | None = File(None),
                   theta: float = Form(...), phi: float = Form(...), zoom: float = Form(2.2), choice: str = Form("auto"),
                   contrast: str = Form("natural"), light: str = Form("off"), background: str = Form(...),
                   x: float = Form(0.5), y: float = Form(0.75), az: int | None = Form(None), el: int | None = Form(None)):
    """The four renders of one angle (today's studio and the scene's light, each also from below the surface): kept
    as a light set, and the relit still made from them."""
    from PIL import Image
    a = _model(aid)
    if choice not in scenelight.CHOICES or contrast not in scenelight.CONTRAST or light not in ("off", "subtle"):
        raise HTTPException(400, "Unknown light, contrast or colour setting.")
    if not 1.5 <= zoom <= 3:
        raise HTTPException(400, "Unexpected mirror lens.")
    est, _ = _estimate(background, min(1.0, max(0.0, x)), min(0.98, max(0.05, y)))
    try:
        want = scenelight.render_light(est, choice, contrast)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    if want is not None and (az, el) != (want[0], want[1]):
        raise HTTPException(400, "The light changed: match it again.")
    files = {"today": today, "mirror_today": mirror_today}
    if want is not None:
        if key is None or mirror_key is None:
            raise HTTPException(400, "The scene-light renders are missing: match the light again.")
        files |= {"key": key, "mirror_key": mirror_key}
    ims = {}
    for name, f in files.items():
        try:
            im = Image.open(io.BytesIO(await f.read()))
            im.load()
        except Exception:  # noqa: BLE001
            raise HTTPException(400, "A render couldn't be read: match the light again.") from None
        if im.format != "PNG" or im.mode != "RGBA" or max(im.size) > model3d.MAX_SIDE:
            raise HTTPException(400, "Renders must be see-through PNGs.")
        ims[name] = im
    if len({im.size for im in ims.values()}) != 1:
        raise HTTPException(400, "The renders differ in size: match the light again.")
    if want is not None and (relight.shape_changed(ims["today"], ims["key"]) or
                             relight.shape_changed(ims["mirror_today"], ims["mirror_key"])):
        raise HTTPException(400, "The shape changed between the two renders: match the light again.")
    lid = "ls_" + uuid.uuid4().hex[:12]
    parts = {}
    for name, im in ims.items():
        tmp = Path(tempfile.gettempdir()) / f"ls_{uuid.uuid4().hex}.png"
        im.save(tmp)
        parts[name] = assets.register(tmp, origin=f"3d:{a['id']}:light:{lid}:{name}")["id"]
    meta = {"id": lid, "model": a["id"], "parts": parts, "theta": theta, "phi": phi, "zoom": zoom, "choice": choice,
            "az": want[0] if want else None, "el": want[1] if want else None, "background": background, "x": x, "y": y,
            "est": est, "says": scenelight.describe(est) if choice == "auto" else
            next(lab for v, lab, *_ in scenelight.OPTIONS if v == choice)}
    (INPUTS / "lightsets").mkdir(parents=True, exist_ok=True)
    (INPUTS / "lightsets" / f"{lid}.json").write_text(json.dumps(meta))
    product, _, info = _lit(lid, contrast, light, 0.0)
    tmp = Path(tempfile.gettempdir()) / f"lit_{uuid.uuid4().hex}.png"
    product.save(tmp)
    still = assets.register(tmp, origin=f"3d:{a['id']}:lit:{lid}")
    return {"lightset": lid, "still": {k: v for k, v in still.items() if k != "path"} | {"angle": "Lit to match the background"},
            "says": meta["says"], "info": info}
