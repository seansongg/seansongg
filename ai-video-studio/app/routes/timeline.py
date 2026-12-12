"""Timeline: edit by hand, made on this computer."""
import asyncio
import json
import shutil
import subprocess
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .. import assets, timeline, finishing, store, voice
from ..config import OUTPUTS
from .brand import brand

api = APIRouter()


# ---------- timeline: edit by hand, made on this computer ----------
class TimelineNew(BaseModel):
    name: str = Field("", max_length=60)


class TimelineSave(BaseModel):
    rev: int
    name: str | None = Field(None, max_length=60)
    doc: dict


def _timeline(tid: str) -> dict:
    try:
        return timeline.get(tid)
    except KeyError:
        raise HTTPException(404, "No such edit.") from None


def _with_lengths(t: dict) -> dict:
    """The edit plus each clip's measured length, so the page never lets a trim run past a clip's real end."""
    lens, urls = {}, {}
    for c in t["doc"].get("clips", []):
        src = c["source"]
        try:
            lens[src] = timeline.source_path(src)[1]
            j = store.get_job(src) if src.startswith("job_") else None
            ra = ((j or {}).get("inputs") or {}).get("result_asset") or {}
            urls[src] = (ra["url"] if j and ra.get("url") and not str(j.get("output_path")).endswith(".mp4")
                         else f"/files/outputs/{j['output_path']}" if j else assets.get(src)["url"])
        except (ValueError, KeyError, TypeError, HTTPException):
            pass
    # and where each clip plays from: the preview opened black when a clip wasn't in the library list yet
    return {**t, "lengths": lens, "urls": urls}


class ScriptReq(BaseModel):
    text: str = Field(max_length=5000)
    start: float = Field(0.2, ge=0)
    seconds: float = Field(gt=0, le=3600)


@api.post("/api/timeline-captions")
def timeline_captions(req: ScriptReq):
    """Captions from a pasted script, split and timed the way the film finish does it. Free."""
    return [{"start": round(a, 2), "end": round(max(a + 0.3, b - 0.05), 2), "text": t[:200]}
            for a, b, t in voice.script_cues(req.text, req.start, req.seconds)]


@api.get("/api/timelines")
def list_timelines():
    return timeline.all_timelines()


@api.post("/api/timelines")
def new_timeline(req: TimelineNew):
    return timeline.create(req.name)


@api.get("/api/timelines/{tid}")
def get_timeline(tid: str):
    return _with_lengths(_timeline(tid))


@api.put("/api/timelines/{tid}")
def save_timeline(tid: str, req: TimelineSave):
    _timeline(tid)
    try:
        return timeline.save(tid, req.name, req.doc, req.rev)
    except ValueError as e:
        raise HTTPException(409, str(e)) from e


class TimelineClip(BaseModel):
    source: str = Field(..., max_length=80)
    label: str = Field("", max_length=80)


@api.post("/api/timelines/{tid}/clips")
def add_timeline_clip(tid: str, req: TimelineClip):
    """Send a finished video (a canvas or template result) to the end of an edit."""
    _timeline(tid)
    if not (req.source.startswith("job_") or req.source.startswith("as_")):
        raise HTTPException(400, "Only a finished video can go on the timeline.")
    try:
        return _with_lengths(timeline.add_clip(tid, req.source, req.label))
    except (KeyError, HTTPException):
        raise HTTPException(400, "Only a finished video can go on the timeline.") from None
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@api.delete("/api/timelines/{tid}")
def delete_timeline(tid: str):
    _timeline(tid)
    timeline.delete(tid)
    return {"ok": True}


@api.get("/api/timeline-media")
def timeline_media():
    """What can go on the timeline: finished videos and sounds from the library, newest first."""
    from ..providers.image_edit import IMAGE_TASKS
    vids, sounds, stills = [], [], []
    for j in store.list_jobs(400):
        if j["status"] != "succeeded":
            continue
        ra = (j.get("inputs") or {}).get("result_asset")
        if j["task_type"] in IMAGE_TASKS | {"logo_lay", "erase"} and ra and str(ra.get("url", "")).lower().endswith(timeline.STILL_EXT):
            # pictures hold on the video track (a title card, a product still between clips, 2026-12-12)
            stills.append({"source": j["id"], "url": ra["url"], "thumb": ra["url"], "still": True, "seconds": 3.0,
                           "label": (j.get("params") or {}).get("user_prompt") or (j.get("params") or {}).get("prompt") or "Picture"})
            continue
        if j["task_type"] in ("tts", "music", "sfx") and ra:
            sounds.append({"asset": ra["id"], "url": ra["url"], "kind": {"tts": "voice"}.get(j["task_type"], j["task_type"]),
                           "label": (j.get("params") or {}).get("prompt") or j["task_type"], "seconds": ra.get("seconds")})
        elif j["task_type"] not in IMAGE_TASKS | {"logo_lay", "erase"} and j.get("output_path") and str(j["output_path"]).endswith(".mp4"):
            vids.append({"source": j["id"], "url": f"/files/outputs/{j['output_path']}",
                         "thumb": f"/files/outputs/{j['inputs']['thumb']}" if (j.get("inputs") or {}).get("thumb") else None,
                         "label": (j.get("params") or {}).get("prompt") or j["task_type"],
                         "seconds": timeline.real_seconds(OUTPUTS / j["output_path"]) or j.get("est_seconds")})
    return {"videos": vids[:80], "sounds": sounds[:80], "stills": stills[:80]}


@api.get("/api/timeline-peaks/{aid}")
async def timeline_peaks(aid: str):
    """A sound's waveform for its block on the timeline (free, measured on this computer once)."""
    a = assets.get(aid)
    if a.get("kind") not in ("audio", "video"):
        raise HTTPException(400, "Only sounds have a waveform.")
    try:
        return await asyncio.to_thread(timeline.peaks, Path(a["path"]))
    except subprocess.CalledProcessError:
        raise HTTPException(400, "This sound couldn't be read.") from None


@api.post("/api/timelines/{tid}/render")
async def render_timeline(tid: str):
    """Make the edit as it is saved: free, on this computer. The result lands in the library like any video."""
    t = _timeline(tid)
    doc = timeline.clean(t["doc"])
    if not doc["clips"]:
        raise HTTPException(400, "Put at least one clip on the timeline.")
    job = store.create_job(task_type="timeline", provider="local", model="ffmpeg",
                           params={"prompt": f"{t['name']}: edit of {len(doc['clips'])} clip(s)", "timeline": tid, "format": doc["format"]},
                           inputs={}, est_seconds=timeline.length(doc), est_credits=0, est_usd=0)
    store.update_job(job["id"], status="running", progress=0.3)
    work = timeline.work_dir()
    b = brand()
    try:
        font = Path(assets.get(b["font_text"])["path"]) if b.get("font_text") else None
    except HTTPException:
        font = None
    # any failure (a timeout, a disk error) ends the job and clears the work folder: only some kinds of error did,
    # and the others left the job "running" and the folder behind (2026-12-11)
    try:
        out, secs, notes = await asyncio.to_thread(timeline.render, doc, work, font)
        final = OUTPUTS / f"{job['id']}.mp4"
        shutil.move(str(out), final)
        extra = {"notes": notes, "timeline": tid}
        if (work / "captions.srt").exists():
            srt = OUTPUTS / f"{job['id']}.srt"
            shutil.move(str(work / "captions.srt"), srt)
            extra["srt"] = f"/files/outputs/{srt.name}"
        thumb = OUTPUTS / f"{job['id']}_thumb.jpg"
        if await asyncio.to_thread(finishing.poster, final, thumb):
            extra["thumb"] = thumb.name
    except Exception as e:  # noqa: BLE001
        msg = getattr(e, "detail", None) or str(e) or type(e).__name__
        if isinstance(e, subprocess.TimeoutExpired):
            msg = "Making the video took too long and was stopped."
        store.update_job(job["id"], status="failed", error=str(msg)[:500])
        raise HTTPException(400, str(msg)) from e
    finally:
        shutil.rmtree(work, ignore_errors=True)
    store.update_job(job["id"], status="succeeded", progress=1, output_path=final.name, est_seconds=secs, inputs=json.dumps(extra))
    return store.get_job(job["id"])
