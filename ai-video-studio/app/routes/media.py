"""Video tools on finished jobs: video upscale, frame rate, hiding faces."""
import asyncio
import json
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from typing import Annotated
from pydantic import BaseModel, Field

from .. import mosaic, finishing, media, store, worker
from ..config import OUTPUTS
from ..providers import pick
from .jobs import _video_of

api = APIRouter()


class VUpscaleReq(BaseModel):
    resolution: str = Field("2k", pattern="^(720p|1k|2k|4k)$")
    flavor: str = Field("natural", pattern="^(natural|vivid)$")
    creativity: int = Field(10, ge=0, le=100)
    fps_boost: bool = False


class FpsReq(BaseModel):
    fps: str = Field("60", pattern="^(24|25|30|48|50|60|120)$")


def _video_inputs(j: dict, src: Path) -> dict:
    m = media.probe(src)
    return {"video": str(src), "reference_seconds": m.get("seconds") or 5, "fps": m.get("fps") or 24,
            "reference_url": f"/files/outputs/{j['output_path']}"}


@api.get("/api/jobs/{jid}/upscale-quote")
def upscale_quote(jid: str, resolution: str = "2k", fps: str = "60"):
    j, src = _video_of(jid)
    inputs = _video_inputs(j, src)
    up = pick("video_upscale").estimate("video_upscale", {"resolution": resolution}, inputs)
    fr = pick("frame_rate").estimate("frame_rate", {"fps": fps}, inputs)
    return {"seconds": inputs["reference_seconds"], "fps": inputs["fps"],
            "upscale": {"credits": up.credits, "usd": up.usd, "note": up.note},
            "frame_rate": {"credits": fr.credits, "usd": fr.usd, "note": fr.note}}


@api.post("/api/jobs/{jid}/upscale-video")
async def upscale_video(jid: str, req: VUpscaleReq):
    j, src = _video_of(jid)
    inputs = _video_inputs(j, src)
    if inputs["reference_seconds"] > 30:
        raise HTTPException(400, "The upscaler takes clips up to 30 seconds.")
    prov = pick("video_upscale")
    params = {**req.model_dump(), "prompt": f"Upscale to {req.resolution}"}
    est = prov.estimate("video_upscale", params, inputs)
    job = store.create_job(task_type="video_upscale", provider=prov.id, model=prov.model, params=params, inputs=inputs,
                           est_seconds=inputs["reference_seconds"], est_credits=est.credits, est_usd=est.usd,
                           project_code=j.get("project_code"), parent_id=jid)
    asyncio.create_task(worker.submit(job))
    return job


@api.post("/api/jobs/{jid}/framerate")
async def framerate(jid: str, req: FpsReq):
    j, src = _video_of(jid)
    inputs = _video_inputs(j, src)
    prov = pick("frame_rate")
    params = {"fps": req.fps, "prompt": f"Smooth motion to {req.fps} fps"}
    est = prov.estimate("frame_rate", params, inputs)
    job = store.create_job(task_type="frame_rate", provider=prov.id, model=prov.model, params=params, inputs=inputs,
                           est_seconds=inputs["reference_seconds"], est_credits=est.credits, est_usd=est.usd,
                           project_code=j.get("project_code"), parent_id=jid)
    asyncio.create_task(worker.submit(job))
    return job


# ---------- hide faces in a video, on this computer (free) ----------
class AreaReq(BaseModel):
    t: float = Field(0, ge=0, le=36000, allow_inf_nan=False)       # the second it was marked on
    box: list[Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]] = Field(min_length=4, max_length=4)  # x, y, w, h in shares


class FacesReq(BaseModel):
    mode: str = Field("all", pattern="^(all|others|pick)$")       # every face, all but the main person, or picked ones
    style: str = Field("blur", pattern="^(blur|mosaic)$")
    strength: str = Field("strong", pattern="^(strong|normal|light)$")
    pick: list[int] = Field(default_factory=list, max_length=50)   # face ids from GET .../faces
    areas: list[AreaReq] = Field(default_factory=list, max_length=10)   # a number plate, a logo: marked by hand


def _finished_video(jid: str) -> Path:
    src = store.get_job(jid)
    if not src or src["status"] != "succeeded" or not str(src.get("output_path") or "").endswith(".mp4"):
        raise HTTPException(400, "Only a finished video can have its faces hidden.")
    return OUTPUTS / src["output_path"]


@api.get("/api/jobs/{jid}/faces")
async def video_faces(jid: str):
    """The faces in a finished video, each with a thumbnail, to pick which to hide. On this computer, free."""
    video = _finished_video(jid)
    try:
        found = await asyncio.to_thread(mosaic.people, video, OUTPUTS, jid, OUTPUTS / f"{jid}_faces.json")
    except (ValueError, RuntimeError) as e:
        raise HTTPException(400, str(e)) from e
    return [{**f, "thumb": f"/files/outputs/{f['thumb']}"} for f in found]


@api.get("/api/jobs/{jid}/still")
async def video_still(jid: str, t: float = 0):
    """One frame of a finished video as a picture, to mark an area on."""
    video = _finished_video(jid)
    out = OUTPUTS / f"{jid}_still_{int(max(0, t) * 10)}.jpg"
    if not out.exists():
        await asyncio.to_thread(finishing._run, finishing.FF + ["-ss", f"{max(0.0, t):.2f}", "-i", str(video),
                                                                "-frames:v", "1", "-q:v", "3", str(out)], "still")
    if not out.exists():
        raise HTTPException(400, "Couldn't take a picture at that moment.")
    return FileResponse(out)


@api.post("/api/jobs/{jid}/hide-faces")
async def hide_faces(jid: str, req: FacesReq):
    """The video again with faces hidden, as a new video in the library. Nothing is uploaded; no credits."""
    _finished_video(jid)
    src = store.get_job(jid)
    label = {"all": "every face", "others": "faces except the main person", "pick": "picked faces"}[req.mode]
    if req.mode == "pick" and not req.pick and not req.areas:
        raise HTTPException(400, "Pick at least one face or mark an area to hide.")
    job = store.create_job(task_type="face_blur", provider="local", model="yunet",
                           params={"prompt": f"Hidden: {label} ({req.style}, {req.strength})", "source": jid,
                                   "mode": req.mode, "style": req.style, "strength": req.strength,
                                   "pick": req.pick, "areas": [a.model_dump() for a in req.areas]},
                           inputs={}, est_seconds=src.get("est_seconds") or 0, est_credits=0, est_usd=0,
                           project_code=src.get("project_code") or "")
    store.update_job(job["id"], status="running", progress=0.2)
    out = OUTPUTS / f"{job['id']}.mp4"
    try:
        info = await asyncio.to_thread(mosaic.hide, OUTPUTS / src["output_path"], out, req.mode, req.style, req.strength,
                                       req.pick, [a.model_dump() for a in req.areas], OUTPUTS / f"{jid}_faces.json")
    except Exception as e:  # noqa: BLE001 - any failure ends the job: others (a broken pipe, a cv2 error) left it "running"
        store.update_job(job["id"], status="failed", error=str(e)[:500])
        raise HTTPException(400, str(e) if isinstance(e, (ValueError, RuntimeError)) else "Hiding faces failed.") from e
    extra = {"faces": info, "notes": [info["note"]], "source": jid}
    thumb = OUTPUTS / f"{job['id']}_thumb.jpg"
    if await asyncio.to_thread(finishing.poster, out, thumb):
        extra["thumb"] = thumb.name
    store.update_job(job["id"], status="succeeded", progress=1, output_path=out.name,
                     est_seconds=media.probe(out).get("seconds") or 0, inputs=json.dumps(extra))
    return store.get_job(job["id"])
