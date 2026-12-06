"""HTTP API and static UI.  Run:  uvicorn app.main:app --port 8000

Flow (what the first real job taught us to do, now one screen):
  1. upload a photo and a reference video  -> /api/assets (sizes, sound, suggested crop)
  2. optional photo clean-up                -> /api/photo-edit (returns a new photo asset)
  3. pick segment + crop, read the checks   -> /api/checks
  4. generate (optionally a 3 s test first) -> /api/jobs; the worker adds the song and a
     side-by-side when the video comes back
"""
import asyncio
import csv
import io
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import assets, checks, media, store, worker
from .config import BRAND, DATA, INPUTS, ROOT, RUNWAY, TASKS
from .providers import PROVIDERS, pick


@asynccontextmanager
async def lifespan(_app):
    store.init()
    loop_task = asyncio.create_task(worker.run())
    yield
    loop_task.cancel()


app = FastAPI(title="Studio Desk", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")
app.mount("/files", StaticFiles(directory=DATA), name="files")


class Crop(BaseModel):
    x: float = Field(0, ge=0, le=1)
    y: float = Field(0, ge=0, le=1)
    w: float = Field(1, gt=0, le=1)
    h: float = Field(1, gt=0, le=1)


class CheckReq(BaseModel):
    character: str | None = None
    reference: str | None = None
    start: float = 0
    end: float | None = None


class PhotoEditReq(BaseModel):
    asset: str
    instruction: str = Field(min_length=3, max_length=1000)
    provider: str = "auto"


class GenReq(BaseModel):
    provider: str = "auto"
    prompt: str = Field(min_length=3, max_length=1000)
    image: str | None = None          # asset id of a first frame -> image_to_video
    duration: int = 5
    ratio: str = "720:1280"
    audio: bool = True
    project_code: str = ""


class EditReq(BaseModel):
    provider: str = "auto"
    video: str
    start: float = Field(0, ge=0)
    end: float
    prompt: str = Field(min_length=3, max_length=1000)
    project_code: str = ""


class JobReq(BaseModel):
    task_type: str = "performance"
    provider: str = "auto"
    character: str
    reference: str
    start: float = Field(0, ge=0)
    end: float
    crop: Crop = Crop()
    test_seconds: float | None = Field(None, ge=3, le=10)
    body_control: bool = True
    expression_intensity: int = Field(3, ge=1, le=5)
    ratio: str = "720:1280"
    project_code: str = ""
    user_name: str = ""


@app.get("/")
def index():
    return FileResponse(ROOT / "static" / "index.html")


@app.get("/api/config")
def config():
    provs = []
    for p in PROVIDERS.values():
        ok, why = p.available()
        provs.append({"id": p.id, "name": p.name, "model": p.model, "tasks": sorted(p.tasks),
                      "available": ok, "reason": why, "options": p.options()})
    return {"brand": BRAND, "tasks": TASKS, "providers": provs, "ratios": RUNWAY["ratios"]}


@app.post("/api/assets")
async def upload(file: UploadFile = File(...)):
    a = await assets.save_upload(file)
    return {k: v for k, v in a.items() if k != "path"}


@app.get("/api/assets/{aid}")
def asset(aid: str):
    return {k: v for k, v in assets.get(aid).items() if k != "path"}


@app.post("/api/checks")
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


@app.get("/api/estimate")
def estimate(task_type: str = "performance", provider: str = "auto", seconds: float | None = None,
             duration: int | None = None, audio: bool = True):
    try:
        p = pick(task_type, provider)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    e = p.estimate(task_type, {"duration": duration, "audio": audio}, {"reference_seconds": seconds})
    return {"provider": p.id, "provider_name": p.name, **e.__dict__}


@app.post("/api/photo-edit")
async def photo_edit(req: PhotoEditReq):
    a = assets.get(req.asset)
    if a["kind"] != "image":
        raise HTTPException(400, "Only photos can be cleaned up.")
    try:
        prov = pick("photo_edit", req.provider)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    inputs = {"asset": a["id"], "image": a["path"], "width": a.get("width"), "height": a.get("height"),
              "character_url": a["url"], "character_type": "image"}
    params = {"instruction": req.instruction}
    est = prov.estimate("photo_edit", params, inputs)
    job = store.create_job(task_type="photo_edit", provider=prov.id, model=prov.model, params=params,
                           inputs=inputs, est_credits=est.credits, est_usd=est.usd)
    asyncio.create_task(worker.submit(job))
    return job


@app.post("/api/jobs")
async def create_job(req: JobReq):
    if req.task_type != "performance":
        raise HTTPException(400, "Only dance / motion transfer is connected so far.")
    if req.ratio not in RUNWAY["ratios"]:
        raise HTTPException(400, "Unsupported output ratio.")
    char, ref = assets.get(req.character), assets.get(req.reference)
    if ref["kind"] != "video":
        raise HTTPException(400, "The reference must be a video.")
    end = min(req.end, ref.get("seconds") or req.end)
    if req.test_seconds:
        end = min(end, req.start + req.test_seconds)
    if not 3 <= end - req.start <= 30:
        raise HTTPException(400, f"Segment is {end - req.start:.1f}s; it must be 3 to 30 seconds.")
    try:
        prov = pick(req.task_type, req.provider)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    if prov.id == "kling" and char["kind"] != "image":
        raise HTTPException(400, "Kling needs a photo of the person, not a video.")

    # the motion reference the vendor sees: cut, cropped, no sound; the song is kept aside
    stem = "clip_" + uuid.uuid4().hex[:10]
    clip, song = INPUTS / f"{stem}.mp4", INPUTS / f"{stem}.m4a"
    await asyncio.to_thread(media.make_clip, Path(ref["path"]), req.start, end, req.crop.model_dump(), ref, clip)
    db = ref.get("audio_db")
    has_song = False
    if ref.get("has_audio") and db is not None and db > -60:  # skip recordings made on mute
        has_song = await asyncio.to_thread(media.extract_audio, Path(ref["path"]), req.start, end, song)
    clip_meta = media.probe(clip)

    inputs = {"character": char["path"], "character_type": char["kind"], "character_url": char["url"],
              "reference": str(clip), "reference_url": f"/files/inputs/{clip.name}",
              "reference_seconds": clip_meta.get("seconds") or round(end - req.start, 2),
              "audio": str(song) if has_song else None,
              "source_reference": ref["id"], "segment": [req.start, end], "crop": req.crop.model_dump(),
              "test": bool(req.test_seconds)}
    params = {"body_control": req.body_control, "expression_intensity": req.expression_intensity,
              "ratio": req.ratio}
    est = prov.estimate(req.task_type, params, inputs)
    job = store.create_job(task_type=req.task_type, provider=prov.id, model=prov.model, params=params,
                           inputs=inputs, est_seconds=est.seconds, est_credits=est.credits,
                           est_usd=est.usd, user_name=req.user_name or None,
                           project_code=req.project_code or None)
    asyncio.create_task(worker.submit(job))
    return job


@app.post("/api/generate")
async def generate(req: GenReq):
    task = "image_to_video" if req.image else "text_to_video"
    try:
        prov = pick(task, req.provider)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    params = {"prompt": req.prompt, "duration": req.duration, "ratio": req.ratio, "audio": req.audio}
    try:
        prov.check(task, params)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    inputs = {}
    if req.image:
        a = assets.get(req.image)
        if a["kind"] != "image":
            raise HTTPException(400, "The first frame must be a photo.")
        inputs = {"image": a["path"], "character_url": a["url"], "character_type": "image"}
    est = prov.estimate(task, params, inputs)
    job = store.create_job(task_type=task, provider=prov.id, model=prov.model, params=params, inputs=inputs,
                           est_seconds=est.seconds, est_credits=est.credits, est_usd=est.usd,
                           project_code=req.project_code or None)
    asyncio.create_task(worker.submit(job))
    return job


@app.post("/api/edit")
async def edit(req: EditReq):
    a = assets.get(req.video)
    if a["kind"] != "video":
        raise HTTPException(400, "Choose a video to edit.")
    end = min(req.end, a.get("seconds") or req.end)
    if not 2 <= end - req.start <= 30:
        raise HTTPException(400, f"Segment is {end - req.start:.1f}s; Aleph edits 2 to 30 seconds.")
    try:
        prov = pick("video_edit", req.provider)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    stem = "edit_" + uuid.uuid4().hex[:10]
    clip, song = INPUTS / f"{stem}.mp4", INPUTS / f"{stem}.m4a"
    # 24 fps keeps under Aleph's 30 fps input limit; the sound is kept aside and put back after
    await asyncio.to_thread(media.make_clip, Path(a["path"]), req.start, end, {"x": 0, "y": 0, "w": 1, "h": 1}, a, clip)
    has_song = bool(a.get("has_audio")) and (a.get("audio_db") is not None and a["audio_db"] > -60) and \
        await asyncio.to_thread(media.extract_audio, Path(a["path"]), req.start, end, song)
    inputs = {"reference": str(clip), "reference_url": f"/files/inputs/{clip.name}",
              "reference_seconds": media.probe(clip).get("seconds") or round(end - req.start, 2),
              "audio": str(song) if has_song else None, "source_reference": a["id"], "segment": [req.start, end]}
    params = {"prompt": req.prompt}
    est = prov.estimate("video_edit", params, inputs)
    job = store.create_job(task_type="video_edit", provider=prov.id, model=prov.model, params=params,
                           inputs=inputs, est_seconds=est.seconds, est_credits=est.credits, est_usd=est.usd,
                           project_code=req.project_code or None)
    asyncio.create_task(worker.submit(job))
    return job


@app.get("/api/jobs")
def jobs():
    return store.list_jobs()


@app.get("/api/jobs/{jid}")
def job(jid: str):
    j = store.get_job(jid)
    if not j:
        raise HTTPException(404, "No such job.")
    return j


@app.post("/api/jobs/{jid}/cancel")
async def cancel(jid: str):
    j = store.get_job(jid)
    if not j:
        raise HTTPException(404, "No such job.")
    if j["status"] in ("queued", "running"):
        if j.get("provider_task_id"):
            await PROVIDERS[j["provider"]].cancel(j["provider_task_id"])
        store.update_job(jid, status="cancelled")
    return store.get_job(jid)


@app.get("/api/usage.csv")
def usage_csv():
    rows = store.usage_rows()
    buf = io.StringIO()
    cols = ["event_id", "created_at", "job_id", "user_name", "project_code", "provider", "model",
            "task_type", "output_seconds", "credits", "cost_usd", "status"]
    w = csv.DictWriter(buf, fieldnames=cols)
    w.writeheader()
    w.writerows(rows)
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": "attachment; filename=usage_events.csv"})


@app.get("/api/usage")
def usage():
    return store.usage_rows()


@app.get("/api/spend")
def spend():
    """Totals for the cost panel: overall, by month, model, task and project, plus money lost
    on rejected jobs (vendors charge for moderation failures)."""
    rows = store.usage_rows()
    def group(key):
        out: dict[str, dict] = {}
        for r in rows:
            k = key(r) or "—"
            g = out.setdefault(k, {"key": k, "jobs": 0, "credits": 0.0, "usd": 0.0, "seconds": 0.0})
            g["jobs"] += 1
            g["credits"] += r["credits"] or 0
            g["usd"] += r["cost_usd"] or 0
            if r["status"] == "succeeded":
                g["seconds"] += r["output_seconds"] or 0
        return sorted(out.values(), key=lambda g: -g["usd"])
    wasted = [r for r in rows if r["status"] != "succeeded" and (r["credits"] or 0) > 0]
    total = sum(r["cost_usd"] or 0 for r in rows)
    return {
        "total_usd": round(total, 2),
        "total_credits": sum(r["credits"] or 0 for r in rows),
        "jobs": len(rows),
        "succeeded": sum(r["status"] == "succeeded" for r in rows),
        "wasted_usd": round(sum(r["cost_usd"] or 0 for r in wasted), 2),
        "by_month": sorted(group(lambda r: r["created_at"][:7]), key=lambda g: g["key"]),
        "by_model": group(lambda r: r["model"]),
        "by_task": group(lambda r: r["task_type"]),
        "by_project": group(lambda r: r["project_code"]),
    }
