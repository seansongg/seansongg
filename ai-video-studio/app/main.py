"""HTTP API and static UI.  Run:  uvicorn app.main:app --port 8000"""
import asyncio
import csv
import io
import json
import shutil
import subprocess
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import store, worker
from .config import BRAND, DATA, INPUTS, MAX_UPLOAD_MB, ROOT, RUNWAY, TASKS
from .providers import PROVIDERS, pick

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp"}
VIDEO_EXT = {".mp4", ".mov", ".webm", ".mkv"}


@asynccontextmanager
async def lifespan(_app):
    store.init()
    loop_task = asyncio.create_task(worker.run())
    yield
    loop_task.cancel()


app = FastAPI(title="Studio Desk", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")
app.mount("/files", StaticFiles(directory=DATA), name="files")


def probe(path: Path) -> dict:
    """Duration and size via ffprobe, if installed. Empty dict when unknown."""
    if not shutil.which("ffprobe"):
        return {}
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=width,height:stream_side_data=rotation:format=duration", "-of", "json", str(path)],
        capture_output=True, text=True, timeout=30)
    try:
        j = json.loads(out.stdout)
        s = (j.get("streams") or [{}])[0]
        w, h = s.get("width"), s.get("height")
        rot = next((abs(int(d.get("rotation", 0))) for d in s.get("side_data_list", []) if "rotation" in d), 0)
        if rot == 90 and w and h:
            w, h = h, w
        dur = j.get("format", {}).get("duration")
        return {"width": w, "height": h, "seconds": round(float(dur), 2) if dur else None}
    except (ValueError, KeyError):
        return {}


async def save_upload(f: UploadFile, allowed: set[str]) -> Path:
    ext = Path(f.filename or "").suffix.lower()
    if ext not in allowed:
        raise HTTPException(400, f"{f.filename}: file type {ext or '?'} not supported.")
    dest = INPUTS / f"{uuid.uuid4().hex[:12]}{ext}"
    size = 0
    with dest.open("wb") as fh:
        while chunk := await f.read(1 << 20):
            size += len(chunk)
            if size > MAX_UPLOAD_MB << 20:
                fh.close()
                dest.unlink(missing_ok=True)
                raise HTTPException(400, f"{f.filename} is over {MAX_UPLOAD_MB} MB.")
            fh.write(chunk)
    return dest


@app.get("/")
def index():
    return FileResponse(ROOT / "static" / "index.html")


@app.get("/api/config")
def config():
    provs = []
    for p in PROVIDERS.values():
        ok, why = p.available()
        provs.append({"id": p.id, "name": p.name, "model": p.model, "tasks": sorted(p.tasks),
                      "available": ok, "reason": why})
    return {"brand": BRAND, "tasks": TASKS, "providers": provs, "ratios": RUNWAY["ratios"]}


@app.get("/api/estimate")
def estimate(task_type: str = "performance", provider: str = "auto", seconds: float | None = None):
    try:
        p = pick(task_type, provider)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    e = p.estimate(task_type, {}, {"reference_seconds": seconds})
    return {"provider": p.id, "provider_name": p.name, **e.__dict__}


@app.post("/api/jobs")
async def create_job(
    task_type: str = Form("performance"),
    provider: str = Form("auto"),
    character: UploadFile = File(...),
    reference: UploadFile = File(...),
    body_control: bool = Form(True),
    expression_intensity: int = Form(3),
    ratio: str = Form("720:1280"),
    seed: str = Form(""),
    user_name: str = Form(""),
    project_code: str = Form(""),
):
    if task_type != "performance":
        raise HTTPException(400, "Only dance / motion transfer is connected so far.")
    if not 1 <= expression_intensity <= 5:
        raise HTTPException(400, "Expression intensity is 1 to 5.")
    if ratio not in RUNWAY["ratios"]:
        raise HTTPException(400, "Unsupported output ratio.")
    try:
        prov = pick(task_type, provider)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e

    char_path = await save_upload(character, IMAGE_EXT | VIDEO_EXT)
    try:
        ref_path = await save_upload(reference, VIDEO_EXT)
    except HTTPException:
        char_path.unlink(missing_ok=True)
        raise
    ref = probe(ref_path)
    char = probe(char_path)
    secs = ref.get("seconds")
    problem = None
    if secs is not None and not 3 <= secs <= 30:
        problem = f"Reference video is {secs:.1f} s; it must be 3 to 30 s."
    for label, m in (("Photo", char), ("Reference video", ref)):
        if m.get("width") and m.get("height") and not 0.5 <= m["width"] / m["height"] <= 2.358:
            problem = f"{label} aspect ratio must be between 1:2 and about 2.36:1."
    if problem:  # don't keep people's photos around for a rejected request
        char_path.unlink(missing_ok=True)
        ref_path.unlink(missing_ok=True)
        raise HTTPException(400, problem)

    inputs = {"character": str(char_path), "reference": str(ref_path), "reference_seconds": secs,
              "character_type": "video" if char_path.suffix in VIDEO_EXT else "image",
              "character_url": f"/files/inputs/{char_path.name}",
              "reference_url": f"/files/inputs/{ref_path.name}"}
    params = {"body_control": body_control, "expression_intensity": expression_intensity,
              "ratio": ratio, "seed": seed}
    est = prov.estimate(task_type, params, inputs)
    job = store.create_job(task_type=task_type, provider=prov.id, model=prov.model, params=params,
                           inputs=inputs, est_seconds=est.seconds, est_credits=est.credits,
                           est_usd=est.usd, user_name=user_name or None,
                           project_code=project_code or None)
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
