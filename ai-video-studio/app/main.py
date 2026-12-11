"""HTTP API and static UI.  Run:  uvicorn app.main:app --port 8000

Flow (what the first real job taught us to do, now one screen):
  1. upload a photo and a reference video  -> /api/assets (sizes, sound, suggested crop)
  2. optional photo clean-up                -> /api/photo-edit (returns a new photo asset)
  3. pick segment + crop, read the checks   -> /api/checks
  4. generate (optionally a 3 s test first) -> /api/jobs; the worker adds the song and a
     side-by-side when the video comes back
"""
import asyncio
import re
import time
import csv
import io
import json
import os
import shutil
import subprocess
import threading
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from typing import Annotated
from pydantic import BaseModel, Field

from . import approvals, assets, mosaic, boards, canvas, timeline, direction, structure, voices, motion_stats, reframe, router, voice, checks, finishing, lessons, listing, media, metrics, mixing, products, recipes, regions, store, worker
from . import review as picreview, translate, auth, budget, egress, speechcheck
from .config import BRAND, DATA, INPUTS, MEASURED_CREDITS, OUTPUTS, ROOT, RUNWAY, TASKS
from .providers import PROVIDERS, pick


@asynccontextmanager
async def lifespan(_app):
    auth.mode()            # stops the start when STUDIO_AUTH is neither off nor header
    store.init()
    recipes.init()
    loop_task = asyncio.create_task(worker.run())
    recipes.clear_interrupted()
    recipes.resume_collectors()
    yield
    loop_task.cancel()


app = FastAPI(title="Aurum", lifespan=lifespan)


@app.middleware("http")
async def body_size(request: Request, call_next):
    """A request far bigger than any upload is refused before its body is read: the size check in the upload
    handler came after the whole body had already been written to a temporary file (2026-12-11)."""
    from .config import MAX_UPLOAD_MB
    try:
        n = int(request.headers.get("content-length") or 0)
    except ValueError:
        n = 0
    if n > (MAX_UPLOAD_MB + 20) << 20:
        return JSONResponse({"detail": f"That is over {MAX_UPLOAD_MB} MB."}, status_code=413)
    # the client review API is open without sign-in and only ever takes a name and a comment: anyone could post
    # 200 MB of JSON with a made-up link and fill the server's memory (2026-12-11)
    if request.url.path.startswith("/api/review/") and request.method not in ("GET", "HEAD"):
        if not request.headers.get("content-length"):
            return JSONResponse({"detail": "Send the size of the request."}, status_code=411)
        if n > 64 << 10:
            return JSONResponse({"detail": "That is too long."}, status_code=413)
    return await call_next(request)


@app.middleware("http")
async def sign_in(request: Request, call_next):
    """With sign-in on, everything but a client's review link needs the person the sign-in proxy names."""
    if auth.mode() == "off":
        return await call_next(request)
    user = auth.user_of(request)
    if user:
        request.state.user = user
        egress.set_user(user["email"])
    elif not auth.public(request):
        return JSONResponse({"detail": "Sign in first."}, status_code=401)
    return await call_next(request)


app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")
# only uploads and results are served. The whole data folder was, so the database and approvals.json (with every
# client review link's token) could be downloaded by anyone who could reach the studio (2026-12-10)
app.mount("/files/inputs", StaticFiles(directory=INPUTS, check_dir=False), name="inputs")
app.mount("/files/outputs", StaticFiles(directory=OUTPUTS, check_dir=False), name="outputs")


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
    mask: str | None = None            # PNG data URL of the painted part; only that part may change
    refs: list[str] = Field(default_factory=list, max_length=3)   # photos of the real part to copy


class FixReq(BaseModel):
    instruction: str = Field(min_length=3, max_length=1000)
    mask: str
    refs: list[str] = Field(default_factory=list, max_length=3)
    quote_only: bool = False
    is_product: bool = True        # False when the painted part is not the product (a watch, a sleeve, a prop)


class GenReq(BaseModel):
    provider: str = "auto"
    prompt: str = Field(min_length=3, max_length=1000)
    image: str | None = None          # asset id of a first frame -> image_to_video
    duration: int = 5
    ratio: str = "720:1280"
    audio: bool | None = None         # None: on Auto the shot's words decide (speech, a click); a named model makes sound
    project_code: str = ""
    takes: int = Field(1, ge=1, le=4)
    board: str | None = None
    brand: bool = False               # add the brand kit's look and people line
    camera: str | None = Field(None, max_length=40)   # the named camera move, kept for what the studio learns
    priority: str = "balanced"        # Auto only: balanced (cost of a usable clip), cheapest, best
    compare: bool = False             # Auto only: also one take on the runner-up model, side by side
    used: float | None = Field(None, ge=0.3, le=15)   # free still move only: seconds of the clip the film uses
    quote: bool = False               # only say what it would cost; start nothing
    sweep: bool = False               # free still move only: a key light crosses the picture (an ad revealed by light)


class EditReq(BaseModel):
    provider: str = "auto"
    video: str
    start: float = Field(0, ge=0)
    end: float
    prompt: str = Field(min_length=3, max_length=1000)
    project_code: str = ""
    takes: int = Field(1, ge=1, le=4)
    board: str | None = None


class ImageRef(BaseModel):
    asset: str
    tag: str | None = None
    person: bool = False


class ImageReq(BaseModel):
    provider: str = "auto"
    prompt: str = Field(min_length=3, max_length=3000)
    aspect: str = "1:1"
    count: int = Field(4, ge=1, le=4)
    quality: str | None = None
    refs: list[ImageRef] = Field(default_factory=list, max_length=16)
    project_code: str = ""
    parent_id: str | None = None      # set by "Vary"
    board: str | None = None
    brand: bool = False               # add the brand kit's look and people line
    quote: bool = False               # only say what it would cost; start nothing


class BoardReq(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=60)
    project_code: str | None = Field(None, max_length=40)
    notes: str | None = Field(None, max_length=600)
    items: list[dict] | None = None   # [{asset, role}]


class BoardAddReq(BaseModel):
    asset: str | None = None
    job: str | None = None            # add a finished image from the library
    role: str = "style"


class AudioReq(BaseModel):
    kind: str = Field(pattern="^(tts|sfx|music)$")
    provider: str = "auto"
    text: str | None = Field(None, max_length=5000)        # voiceover script
    prompt: str | None = Field(None, max_length=4000)      # sound effect / music description
    voice: str = "Maya"
    speed: float | None = Field(None, ge=0.7, le=1.2)
    stability: float | None = Field(None, ge=0, le=1)    # lower: wider emotional range
    style: float | None = Field(None, ge=0, le=1)        # higher: more of the speaker's own manner
    language: str | None = Field(None, max_length=8)
    duration: float | None = Field(None, ge=0.5, le=600)
    loop: bool = False
    instrumental: bool | None = None
    takes: int = Field(1, ge=1, le=4)
    project_code: str = ""
    quote: bool = False               # only say what it would cost; start nothing
    brand_kit: str | None = None       # whose pronunciations: a run's own brand, else the one in use


class SoundReq(BaseModel):
    prompt: str | None = Field(None, max_length=2000)
    preserve_speech: bool = True
    takes: int = Field(1, ge=1, le=3)


class DubReq(BaseModel):
    lang: str
    clone_voice: bool = True


class MixLayer(BaseModel):
    asset: str
    kind: str = Field(pattern="^(voice|music|sfx)$")
    volume: float = Field(1.0, ge=0, le=2)
    start: float = Field(0, ge=0)
    offset: float = Field(0, ge=0, le=600)   # seconds into the sound to start from (music: its steadiest part)


class MixReq(BaseModel):
    original: float = Field(1.0, ge=0, le=2)
    layers: list[MixLayer] = Field(min_length=1, max_length=8)
    duck: bool = True


class UpscaleReq(BaseModel):
    scale: int = Field(2, ge=2, le=4)


class ReviewReq(BaseModel):
    review_status: str | None = Field(None, pattern="^(draft|review|approved|rejected)$")
    starred: bool | None = None
    note: str | None = Field(None, max_length=2000)


class DeliverReq(BaseModel):
    formats: list[str] = ["9:16", "1:1", "16:9"]
    fit: str = Field("follow", pattern="^(blur|crop|follow)$")   # follow: crop that tracks the product, else blur
    label: bool = True
    end_card: bool = True
    card_seconds: float = Field(2.0, ge=0.5, le=6)


class ContinueReq(BaseModel):
    prompt: str = Field(min_length=3, max_length=1000)
    provider: str = "auto"
    duration: int = 5
    ratio: str | None = None
    audio: bool = True
    takes: int = Field(1, ge=1, le=4)


class SequenceReq(BaseModel):
    clips: list[str] = Field(min_length=1, max_length=20)
    format: str = "9:16"
    crossfade: float = Field(0.4, ge=0, le=2)
    music: str | None = None          # asset id of an audio or video file
    keep_sound: bool = True
    project_code: str = ""
    lengths: list[float] | None = None  # seconds of each clip to use (cuts moved onto the beat)
    fades: list[str] | None = None      # per clip: 'in', 'out', 'both' or '' (rise from / fall into black)


class BrandReq(BaseModel):
    name: str | None = Field(None, max_length=60)
    tagline: str | None = Field(None, max_length=80)
    primary: str | None = Field(None, pattern="^#[0-9a-fA-F]{6}$")
    accent: str | None = Field(None, pattern="^#[0-9a-fA-F]{6}$")
    end_card_text: str | None = Field(None, max_length=80)
    disclosure_text: str | None = Field(None, max_length=40)
    listing_paper: str | None = Field(None, pattern="^#[0-9a-fA-F]{6}$")
    listing_ink: str | None = Field(None, pattern="^#[0-9a-fA-F]{6}$")
    font_display: str | None = None    # asset id of a .ttf/.otf; "" = bundled
    font_text: str | None = None
    people_gender: str | None = Field(None, pattern="^(any|men|women|mixed)$")
    people_age: str | None = Field(None, pattern="^(any|20s|30s-40s|50\\+)$")
    people_style: str | None = Field(None, pattern="^(|refined|casual|sporty|rugged|minimal)$")
    people_notes: str | None = Field(None, max_length=300)
    scene_look: str | None = Field(None, max_length=600)
    pronunciations: str | None = Field(None, max_length=2000)   # "Thorne & Vale = Thorn and Vale", one per line
    auto_review: bool | None = None   # check every new picture with Claude before it is used (costs a few cents each)
    logo: str | None = None           # asset id; "" removes it
    # the brand guide every ad is checked against (all optional)
    guide_colors: str | None = Field(None, max_length=300)     # "#1f2123 #f6f6f4 #c9a24b"
    guide_banned: str | None = Field(None, max_length=1000)    # words never to use, one per line or comma
    guide_required: str | None = Field(None, max_length=80)    # a line every ad must carry
    guide_logo_min: float | None = Field(None, ge=0, le=50)    # % of the ad's width
    guide_logo_clear: float | None = Field(None, ge=0, le=50)  # % of the ad's width around the logo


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
    return {"studio": studio(), "brand": get_brand(), "tasks": TASKS, "providers": provs, "ratios": RUNWAY["ratios"],
            "formats": list(finishing.FORMATS), "review_available": picreview.available(),
            "translate_usd": translate.USD_PER_TRANSLATION}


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
             duration: int | None = None, audio: bool = True, quality: str | None = None, refs: int = 0):
    try:
        p = pick(task_type, provider)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    e = p.estimate(task_type, {"duration": duration, "audio": audio, "quality": quality, "refs": [{}] * refs},
                   {"reference_seconds": seconds})
    return {"provider": p.id, "provider_name": p.name, **e.__dict__}


def photo_edit_job(asset_id: str, instruction: str, mask: str | None = None, refs: list[str] | None = None,
                   provider: str = "auto", quote_only: bool = False) -> dict:
    """Queue an AI photo edit. With a mask, only the painted part changes (the rest is restored)."""
    a = assets.get(asset_id)
    if a["kind"] != "image":
        raise HTTPException(400, "Only photos can be edited.")
    try:
        prov = pick("photo_edit", provider)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    inputs = {"asset": a["id"], "image": a["path"], "width": a.get("width"), "height": a.get("height"),
              "character_url": a["url"], "character_type": "image"}
    if mask:
        try:
            inputs["mask"] = regions.save_mask(mask, (a["width"], a["height"]), OUTPUTS / f"mask_{uuid.uuid4().hex[:12]}.png")
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
    if refs:
        rs = [assets.get(r) for r in refs]
        if any(r["kind"] != "image" for r in rs):
            raise HTTPException(400, "Reference photos must be images.")
        inputs["refs"] = [{"asset": r["id"], "path": r["path"]} for r in rs]
    params = {"instruction": instruction}
    est = prov.estimate("photo_edit", params, inputs)
    if quote_only:
        return {"credits": est.credits, "usd": est.usd, "note": est.note, "where": (inputs.get("mask") or {}).get("where")}
    job = store.create_job(task_type="photo_edit", provider=prov.id, model=prov.model, params=params,
                           inputs=inputs, est_credits=est.credits, est_usd=est.usd)
    asyncio.create_task(worker.submit(job))
    return job


@app.post("/api/photo-edit")
async def photo_edit(req: PhotoEditReq):
    return photo_edit_job(req.asset, req.instruction, req.mask, req.refs, req.provider)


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


def _route(req: GenReq, task: str) -> dict:
    need = router.read_need(req.prompt, req.camera, req.duration, req.ratio, image=task == "image_to_video",
                            sound=req.audio, priority=req.priority)
    return router.choose(need, PROVIDERS)


@app.get("/api/route")
def route_preview(prompt: str = "", image: bool = True, duration: int = 5, ratio: str = "720:1280",
                  camera: str | None = None, audio: bool | None = None, priority: str = "balanced"):
    """Which model Auto would use for this shot, why, and the alternatives. Free."""
    req = GenReq(prompt=prompt if len(prompt) >= 3 else "a shot", duration=duration, ratio=ratio, camera=camera,
                 audio=audio, priority=priority)
    try:
        return _route(req, "image_to_video" if image else "text_to_video")
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@app.get("/api/speech/preflight")
def speech_preflight(prompt: str = "", seconds: float = 8, audio: bool = True):
    """Before a take is paid for: what in its quoted lines is likely to come out wrong (free, nothing is sent)."""
    return {"warnings": speechcheck.preflight(prompt, seconds, audio)}


@app.post("/api/generate")
async def generate(req: GenReq):
    task = "image_to_video" if req.image else "text_to_video"
    route = None
    try:
        if req.provider in ("", "auto"):
            route = _route(req, task)
            o = route["pick"]
            prov, duration, ratio, audio = PROVIDERS[o["provider"]], o["seconds"], o["ratio"], o["audio"]
        else:
            prov = pick(task, req.provider)
            duration, ratio, audio = req.duration, req.ratio, True if req.audio is None else req.audio
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    board = boards.get(req.board) if req.board else None
    text = boards.apply(req.prompt, board)
    if req.brand:
        text = text.rstrip(". ") + ". " + listing.brand_prompt(brand(), short=True)
    params = {"prompt": text[:1000], "brand": req.brand, "duration": duration, "camera": req.camera,
              **({"used": req.used} if req.used else {}), **({"sweep": True} if req.sweep else {}),
              "ratio": ratio, "audio": audio, "board": board["name"] if board else None}
    if route:
        params["route"] = {"why": route["why"], "priority": req.priority,
                           "runner_up": (route["runner_up"] or {}).get("provider")}
    try:
        prov.check(task, params)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    inputs = {}
    if req.image:
        a = assets.get(req.image)
        if a["kind"] != "image":
            raise HTTPException(400, "The first frame must be a photo.")
        inputs = {"image": a["path"], "character_url": a["url"], "character_type": "image", "asset": a["id"]}
    est = prov.estimate(task, params, inputs)
    if req.quote:
        return {"credits": _times(est.credits, req.takes), "usd": _times(est.usd, req.takes), "provider": prov.name, "note": est.note,
                "speech": speechcheck.preflight(text, duration, bool(audio))}
    first = _launch(req.takes, task_type=task, provider=prov.id, model=prov.model, params=params, inputs=inputs,
                    est_seconds=est.seconds, est_credits=est.credits, est_usd=est.usd,
                    project_code=req.project_code or None)
    alt = (route or {}).get("runner_up")
    if req.compare and alt:            # the same shot on the runner-up, to see the difference side by side
        ap = PROVIDERS[alt["provider"]]
        aparams = {**params, "duration": alt["seconds"], "ratio": alt["ratio"], "audio": alt["audio"],
                   "route": {**params["route"], "compare_of": first["id"]}}
        ae = ap.estimate(task, aparams, inputs)
        first["compare"] = _launch(1, task_type=task, provider=ap.id, model=ap.model, params=aparams, inputs=inputs,
                                   est_seconds=ae.seconds, est_credits=ae.credits, est_usd=ae.usd,
                                   project_code=req.project_code or None)["id"]
    return first


def _times(v, n):
    """A price for n of them; an unknown price stays unknown, never 0."""
    return None if v is None else v * n


def _launch(takes: int, **fields) -> dict:
    """Create one job per take (same inputs, the model varies each run) and start them."""
    group = "grp_" + uuid.uuid4().hex[:8] if takes > 1 else None
    first = None
    for i in range(takes):
        job = store.create_job(**fields, group_id=group, take=(i + 1) if group else None)
        asyncio.create_task(worker.submit(job))
        first = first or job
    return first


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
    board = boards.get(req.board) if req.board else None
    params = {"prompt": boards.apply(req.prompt, board)[:1000], "board": board["name"] if board else None}
    est = prov.estimate("video_edit", params, inputs)
    return _launch(req.takes, task_type="video_edit", provider=prov.id, model=prov.model, params=params,
                   inputs=inputs, est_seconds=est.seconds, est_credits=est.credits, est_usd=est.usd,
                   project_code=req.project_code or None)


@app.get("/api/jobs")
def jobs():
    return store.list_jobs()


@app.get("/api/jobs/{jid}")
def job(jid: str):
    j = store.get_job(jid)
    if not j:
        raise HTTPException(404, "No such job.")
    return j


class MotionReq(BaseModel):
    box: list[float] | None = Field(None, min_length=4, max_length=4)


@app.post("/api/jobs/{jid}/motion-check")
async def job_motion_check(jid: str, req: MotionReq):
    """Run the motion check again (free), e.g. after marking the product on the first frame."""
    j = store.get_job(jid)
    if not j or j["status"] != "succeeded" or j["task_type"] not in ("image_to_video", "text_to_video"):
        raise HTTPException(400, "Only finished generated clips can be checked.")
    raw = OUTPUTS / (j["inputs"].get("raw") or j["output_path"])
    inputs = dict(j["inputs"])
    if req.box is not None:
        x0, y0, x1, y1 = req.box
        if (abs(x1 - x0) * abs(y1 - y0)) < 0.005:
            raise HTTPException(400, "Draw a box around the whole product.")
        inputs["vcheck_box"] = [min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)]
    j2 = {**j, "inputs": inputs}
    inputs.update(await asyncio.to_thread(worker.motion_check, j2, raw))
    store.update_job(jid, inputs=json.dumps(inputs))
    return store.get_job(jid)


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


@app.post("/api/structure")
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


@app.get("/api/direction/presets")
def direction_presets():
    return direction.presets()


@app.post("/api/direction/fill")
def direction_fill(req: DirFillReq):
    """A preset's shots and look, filled with this product and its distinctive part. Free."""
    try:
        return direction.fill(req.preset, req.product_name, products.get(req.product_card) if req.product_card else None, req.place)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@app.post("/api/direction/check")
def direction_check(req: DirCheckReq):
    """Direction notes for shots being written, before any still is made. Free."""
    try:
        shots = recipes.parse_shots(req.shots)
    except ValueError as e:
        return {"notes": [{"level": "warn", "shot": None, "text": str(e), "fix": ""}]}
    return {"notes": direction.check(shots, None, req.look)}


class VoiceDesignReq(BaseModel):
    name: str = Field(min_length=3, max_length=100)
    prompt: str = Field(min_length=20, max_length=1000)
    quote_only: bool = False


@app.get("/api/voices")
def designed_voices():
    return {"voices": voices.all_(), "design_credits": MEASURED_CREDITS["voice_design"]["credits"]}


@app.post("/api/voices/design")
async def design_voice(req: VoiceDesignReq):
    """Design a narrator from a description (accent, age, tone). Runway doesn't publish the price; it was measured
    at 50 credits (2026-12-08). The voice is kept and then costs only normal speech."""
    cost = MEASURED_CREDITS["voice_design"]["credits"]
    if req.quote_only:
        return {"credits": cost, "note": "Measured price (Runway doesn't publish one); the voice is kept for reuse."}
    from .providers.runway import RunwayProvider
    rp = RunwayProvider()
    ok, why = rp.available()
    if not ok:
        raise HTTPException(400, why)
    recipes._check_credits(cost)
    async with rp._client() as c:
        r = await c.post("/v1/voices", json={"name": req.name, "from": {"type": "text", "prompt": req.prompt, "model": "eleven_ttv_v3"}})
        if r.status_code >= 400:
            raise HTTPException(400, f"Runway {r.status_code}: {r.text[:300]}")
        vid = r.json()["id"]
    v = voices.add(req.name, vid, req.prompt, status="PROCESSING")

    async def wait():
        for _ in range(120):
            await asyncio.sleep(5)
            try:
                async with rp._client() as c:
                    d = (await c.get(f"/v1/voices/{vid}")).json()
            except Exception:  # noqa: BLE001
                continue
            if d.get("status") in ("READY", "FAILED"):
                voices.update(vid, status=d["status"], preview=d.get("previewUrl"))
                return
    asyncio.create_task(wait())
    return v


class ClipVerdictReq(BaseModel):
    ok: bool
    note: str = Field("", max_length=300)


@app.post("/api/jobs/{jid}/verdict")
def job_verdict(jid: str, req: ClipVerdictReq):
    """A person's word on a clip ("the key sticks to the fingers"). It beats the motion check in what the studio
    learns, so model choice follows what people actually reject. Free."""
    j = store.get_job(jid)
    if not j or j["status"] != "succeeded" or j["task_type"] not in ("image_to_video", "text_to_video"):
        raise HTTPException(400, "Only finished generated clips can be judged.")
    inputs = dict(j["inputs"], person_verdict={"ok": req.ok, "note": req.note.strip(), "at": store.now()})
    store.update_job(jid, inputs=json.dumps(inputs))
    return store.get_job(jid)


@app.post("/api/jobs/{jid}/motion-review")
async def job_motion_review(jid: str):
    """Claude looks at the clip's sampled frames against the first frame and the lessons (about $0.08)."""
    j = store.get_job(jid)
    if not j or not (j["inputs"].get("vcheck_sheet")):
        raise HTTPException(400, "Run the motion check first.")
    if not picreview.available():
        raise HTTPException(400, "Frame review needs Claude: run `ant auth login` or set ANTHROPIC_API_KEY, then restart.")
    sheet = assets.register(OUTPUTS / j["inputs"]["vcheck_sheet"], origin=jid)
    what = ("a contact sheet of moments from one video clip, in time order left to right, top to bottom, labelled with "
            f"seconds; the clip was asked to show: {j['params'].get('prompt', '')[:300]}")
    try:
        r = await asyncio.to_thread(picreview.review, sheet["id"], j["inputs"].get("asset"), None, None, what, None, True)
    except RuntimeError as e:
        raise HTTPException(400, str(e))
    inputs = dict(j["inputs"], vreview=r)
    store.update_job(jid, inputs=json.dumps(inputs))
    return store.get_job(jid)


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
    w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    w.writeheader()
    w.writerows({k: recipes.cell(v) for k, v in dict(r).items()} for r in rows)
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
    month = time.strftime("%Y-%m", time.gmtime())
    mrows = [r for r in rows if (r["created_at"] or "").startswith(month)]
    paid_ok = sum(1 for r in rows if r["status"] == "succeeded" and (r["cost_usd"] or 0) > 0)
    # work done on this computer at no cost (edits, renders, face hiding, imports): the "editing is free" in numbers
    local = [j for j in store.list_jobs(5000) if j.get("provider") == "local" and j["status"] == "succeeded"]
    return {
        "month": {"key": month, "usd": round(sum(r["cost_usd"] or 0 for r in mrows), 2), "jobs": len(mrows),
                  "wasted_usd": round(sum(r["cost_usd"] or 0 for r in mrows if r["status"] != "succeeded"), 2)},
        "per_result_usd": round(total / paid_ok, 2) if paid_ok else None,
        "free": {"jobs": len(local), "seconds": round(sum(j.get("est_seconds") or 0 for j in local), 1)},
        "by_person": group(lambda r: r["user_name"]),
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



# ---------- brand kit ----------
BRAND_FILE = DATA / "brand.json"


STUDIO_NAMES = {"Aurum", "Studio Desk"}     # the platform's own names, now and before 2026-12-08


def studio() -> dict:
    """The platform itself: its name in the app and in a file's "made with" record, and the app's own colours."""
    return {"name": BRAND["name"], "tagline": BRAND["tagline"], "primary": BRAND["primary"], "accent": BRAND["accent"]}


KITS_FILE = DATA / "brands.json"     # the other brand kits: {"active": id, "kits": {id: kit}}; brand.json is the one in use
_kits_lock = threading.Lock()


def _kits() -> dict:
    try:
        d = json.loads(KITS_FILE.read_text())
    except (FileNotFoundError, ValueError):
        d = {}
    d.setdefault("active", "bk_main")
    d.setdefault("kits", {})
    return d


def _kit_data(kit: str | None = None) -> dict:
    """A kit's own settings: the one in use from brand.json, any other from brands.json."""
    d = _kits()
    if not kit or kit == d["active"]:
        return json.loads(BRAND_FILE.read_text()) if BRAND_FILE.exists() else {}
    if kit not in d["kits"]:
        raise HTTPException(404, "No such brand kit.")
    return dict(d["kits"][kit])


def brand(kit: str | None = None) -> dict:
    """A brand kit: a client brand the films are made for (name, logo, colours, fonts, people, pronunciations); the
    one in use unless kit names another. It used to hold the platform's name too, so a kit with Thorne & Vale's
    logo was named "Aurum", and naming it Thorne & Vale would have renamed the app (2026-12-09). The platform is
    studio(); a kit never takes its name. An agency has many clients, so there are many kits and each run keeps
    the one it was made with."""
    b = {k: v for k, v in BRAND.items() if k in ("primary", "accent")}
    b.update({"name": "", "end_card_text": "", "disclosure_text": "AI-generated", "logo": None})
    b.update({k: v for k, v in _kit_data(kit).items() if v is not None})
    b["id"] = kit or _kits()["active"]
    for k in ("name", "end_card_text"):           # the platform's name left in a kit was a default, not a brand
        if b.get(k) in STUDIO_NAMES:
            b[k] = ""
    b.pop("tagline", None)
    b["end_card_text"] = b.get("end_card_text") or b.get("name") or ""
    return b


WORDS_MAX = 200


def learn_words(kit: str | None, words: list[str]) -> list[str]:
    """Words a caption correction taught, kept on the brand kit for speech recognition to hear next time."""
    with _kits_lock:
        d = _kits()
        cur = _kit_data(kit)
        got = list(dict.fromkeys((cur.get("words") or []) + [w for w in words if w]))[-WORDS_MAX:]
        if not kit or kit == d["active"]:
            BRAND_FILE.write_text(json.dumps({**cur, "words": got}))
        else:
            d["kits"][kit] = {**cur, "words": got}
            KITS_FILE.write_text(json.dumps(d))
    return got


@app.get("/api/brand")
def get_brand(kit: str | None = None):
    b = brand(kit)
    if b.get("logo"):
        try:
            b["logo_url"] = assets.get(b["logo"])["url"]
        except HTTPException:
            b["logo"] = None
    for k in ("font_display", "font_text"):
        if b.get(k):
            try:
                b[k + "_name"] = assets.get(b[k]).get("family")
            except HTTPException:
                b[k] = None
    b["people_summary"] = listing.people_summary(b)
    b["people_prompt"] = listing.people_prompt(b)
    b["brand_prompt"] = listing.brand_prompt(b)
    b["brand_prompt_short"] = listing.brand_prompt(b, short=True)
    b["default_look"] = listing.DEFAULT_LOOK
    b["review_available"] = picreview.available()
    return b


@app.put("/api/brand")
def put_brand(req: BrandReq):
    cur = json.loads(BRAND_FILE.read_text()) if BRAND_FILE.exists() else {}
    upd = req.model_dump(exclude_none=True)
    if upd.get("logo"):
        if assets.get(upd["logo"])["kind"] != "image":
            raise HTTPException(400, "The logo must be an image (PNG with transparency works best).")
    elif "logo" in upd:
        upd["logo"] = None
    for k in ("font_display", "font_text"):
        if upd.get(k) and assets.get(upd[k])["kind"] != "font":
            raise HTTPException(400, "Fonts must be .ttf or .otf files.")
    BRAND_FILE.write_text(json.dumps({**cur, **upd}))
    return get_brand()


class KitReq(BaseModel):
    name: str = Field(min_length=1, max_length=60)


def _kit_list() -> dict:
    d = _kits()
    ids = [d["active"]] + [k for k in d["kits"] if k != d["active"]]
    out = []
    for k in ids:
        b = brand(k)
        out.append({"id": k, "name": b.get("name") or "No brand set up yet", "logo": b.get("logo")})
    return {"active": d["active"], "kits": out}


def _brand_and_logo(kit: str | None = None) -> tuple[dict, Path | None]:
    """A run's brand kit and logo file; a kit removed since falls back to the one in use."""
    try:
        b = brand(kit)
    except HTTPException:
        b = brand()
    try:
        return b, (Path(assets.get(b["logo"])["path"]) if b.get("logo") else None)
    except HTTPException:
        return b, None


@app.get("/api/brands")
def list_kits():
    """Every client brand kit, the one in use first."""
    return _kit_list()


def _use_kit(kit: str) -> None:
    """Make a kit the one in use: brand.json holds it, the one before goes back to brands.json."""
    with _kits_lock:
        d = _kits()
        if kit == d["active"]:
            return
        if kit not in d["kits"]:
            raise HTTPException(404, "No such brand kit.")
        d["kits"][d["active"]] = json.loads(BRAND_FILE.read_text()) if BRAND_FILE.exists() else {}
        BRAND_FILE.write_text(json.dumps(d["kits"].pop(kit)))
        d["active"] = kit
        KITS_FILE.write_text(json.dumps(d))


@app.post("/api/brands")
def new_kit(req: KitReq):
    """A new client brand kit, in use from now on. People and look start from the kit in use."""
    cur = _kit_data()
    keep = {k: v for k, v in cur.items() if k.startswith("people_") or k in ("scene_look", "auto_review")}
    kid = "bk_" + uuid.uuid4().hex[:10]
    with _kits_lock:
        d = _kits()
        d["kits"][kid] = {**keep, "name": req.name.strip()}
        KITS_FILE.write_text(json.dumps(d))
    _use_kit(kid)
    return _kit_list()


@app.post("/api/brands/{kit}/use")
def use_kit(kit: str):
    _use_kit(kit)
    return _kit_list()


@app.delete("/api/brands/{kit}")
def delete_kit(kit: str):
    """Remove a kit that isn't in use (runs made with it keep their outputs; later steps use the kit in use)."""
    with _kits_lock:
        d = _kits()
        if kit == d["active"]:
            raise HTTPException(400, "Switch to another brand before removing this one.")
        if d["kits"].pop(kit, None) is None:
            raise HTTPException(404, "No such brand kit.")
        KITS_FILE.write_text(json.dumps(d))
    return _kit_list()


# ---------- review ----------
@app.patch("/api/jobs/{jid}/review")
def review(jid: str, req: ReviewReq):
    if not store.get_job(jid):
        raise HTTPException(404, "No such job.")
    upd = req.model_dump(exclude_none=True)
    if "starred" in upd:
        upd["starred"] = int(upd["starred"])
    store.update_job(jid, **upd)
    return store.get_job(jid)


def _video_of(jid: str) -> tuple[dict, Path]:
    j = store.get_job(jid)
    if not j or j["status"] != "succeeded" or j["task_type"] == "photo_edit":
        raise HTTPException(400, "Pick a finished video.")
    return j, OUTPUTS / j["output_path"]


# ---------- delivery ----------
@app.post("/api/jobs/{jid}/deliver")
async def deliver(jid: str, req: DeliverReq):
    j, src = _video_of(jid)
    bad = [f for f in req.formats if f not in finishing.FORMATS]
    if bad or not req.formats:
        raise HTTPException(400, f"Formats must be from {', '.join(finishing.FORMATS)}.")
    b = brand()
    logo = Path(assets.get(b["logo"])["path"]) if b.get("logo") else None
    out_dir = OUTPUTS / "deliver" / jid
    base = store.get_job(j["params"]["base"]) if j["task_type"] == "mix" and j["params"].get("base") else j
    speaker = (base or {}).get("task_type") == "talking_video"      # a person speaking: shapes follow the face
    if req.fit == "follow":       # each shape made to follow the product first, then labelled and carded as usual
        track = (j["inputs"].get("vcheck") or {}).get("track") or []
        path = [(x["t"], x["box"], x.get("prev")) for x in track if x.get("box")] or None
        files, notes = [], []
        out_dir.mkdir(parents=True, exist_ok=True)
        for fmt in req.formats:
            tmp = out_dir / f"_shape_{fmt.replace(':', 'x').replace(' ', '')}.mp4"
            p = await asyncio.to_thread(reframe.render_face, src, tmp, finishing.FORMATS[fmt]) if speaker \
                else await asyncio.to_thread(reframe.render, src, tmp, finishing.FORMATS[fmt], path)
            got = await asyncio.to_thread(finishing.deliver, tmp, j, b, [fmt], "crop", req.label,
                                          req.card_seconds if req.end_card else 0, logo, out_dir)
            for f in got:
                if f["format"] == fmt:
                    f["how"] = p["why"]
            files += [f for f in got if f["format"] != "provenance" or not any(x["format"] == "provenance" for x in files)]
            tmp.unlink(missing_ok=True)
    else:
        files = await asyncio.to_thread(finishing.deliver, src, j, b, req.formats, req.fit, req.label,
                                        req.card_seconds if req.end_card else 0, logo, out_dir)
    for f in files:
        f["url"] = f"/files/outputs/deliver/{jid}/{f['file']}"
    store.update_job(jid, inputs=json.dumps({**j["inputs"], "deliveries": files}))
    return {"files": files}


# ---------- continue a shot from its last frame ----------
@app.post("/api/jobs/{jid}/continue")
async def continue_shot(jid: str, req: ContinueReq):
    j, src = _video_of(jid)
    tmp = OUTPUTS / f"{jid}_last.jpg"
    await asyncio.to_thread(finishing.last_frame, src, tmp)
    frame = assets.get(assets.register(tmp, origin=jid)["id"])
    try:
        prov = pick("image_to_video", req.provider)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    ratio = req.ratio or j["params"].get("ratio") or "720:1280"
    opts = prov.options().get("image_to_video", {})
    if opts.get("ratios") and ratio not in opts["ratios"]:
        ratio = opts["ratios"][0]
    params = {"prompt": req.prompt, "duration": req.duration, "ratio": ratio, "audio": req.audio}
    try:
        prov.check("image_to_video", params)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    inputs = {"image": frame["path"], "character_url": frame["url"], "character_type": "image", "continues": jid}
    est = prov.estimate("image_to_video", params, inputs)
    return _launch(req.takes, task_type="image_to_video", provider=prov.id, model=prov.model, params=params,
                   inputs=inputs, est_seconds=est.seconds, est_credits=est.credits, est_usd=est.usd,
                   project_code=j.get("project_code"), parent_id=jid)


# ---------- sequence (edit several clips into one) ----------
@app.post("/api/sequence")
async def make_sequence(req: SequenceReq):
    if req.format not in finishing.FORMATS:
        raise HTTPException(400, "Unknown format.")
    clips = [_video_of(c)[1] for c in req.clips]
    music = Path(assets.get(req.music)["path"]) if req.music else None
    job = store.create_job(task_type="sequence", provider="local", model="ffmpeg",
                           params={"clips": req.clips, "format": req.format, "crossfade": req.crossfade,
                                   "prompt": f"Edit of {len(clips)} clip{'s' if len(clips) != 1 else ''}"},
                           inputs={"music": req.music}, project_code=req.project_code or None)
    store.update_job(job["id"], status="running", progress=0.5)
    out = OUTPUTS / f"{job['id']}.mp4"
    try:
        secs = await asyncio.to_thread(finishing.sequence, clips, out, finishing.FORMATS[req.format],
                                       req.crossfade, music, req.keep_sound, req.lengths, req.fades)
    except RuntimeError as e:
        store.update_job(job["id"], status="failed", error=str(e)[:500])
        raise HTTPException(500, str(e)) from e
    thumb = OUTPUTS / f"{job['id']}_thumb.jpg"
    extra = {"music": req.music, "thumb": thumb.name} if await asyncio.to_thread(finishing.poster, out, thumb) else {"music": req.music}
    store.update_job(job["id"], status="succeeded", progress=1, output_path=out.name, est_seconds=secs,
                     inputs=json.dumps(extra))
    return store.get_job(job["id"])



# ---------- images ----------
@app.post("/api/images")
async def images(req: ImageReq):
    try:
        prov = pick("image_gen", req.provider)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    refs = []
    for r in req.refs:
        a = assets.get(r.asset)
        if a["kind"] != "image":
            raise HTTPException(400, "References must be images.")
        refs.append({"asset": a["id"], "path": a["path"], "url": a["url"], "tag": r.tag, "person": r.person})
    prompt = req.prompt
    board = boards.get(req.board) if req.board else None
    if board:
        room = prov.options().get("image_gen", {}).get("max_refs", 0) - len(refs)
        refs += boards.refs_for(board, room)
        prompt = boards.apply(prompt, board)[:3000]
    if req.brand:
        prompt = (prompt.rstrip(". ") + ". " + listing.brand_prompt(brand()))[:3000]
    params = {"prompt": prompt, "aspect": req.aspect, "quality": req.quality, "board": board["name"] if board else None,
              "refs": [{"tag": r["tag"], "person": r["person"], "url": r["url"]} for r in refs]}
    try:
        prov.check("image_gen", params)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    inputs = {"refs": refs, "character_url": refs[0]["url"] if refs else None}
    est = prov.estimate("image_gen", params, inputs)
    if req.quote:
        return {"credits": _times(est.credits, req.count), "usd": _times(est.usd, req.count), "provider": prov.name, "note": est.note}
    return _launch(req.count, task_type="image_gen", provider=prov.id, model=prov.model, params=params,
                   inputs=inputs, est_credits=est.credits, est_usd=est.usd,
                   project_code=req.project_code or None, parent_id=req.parent_id)


@app.post("/api/jobs/{jid}/upscale")
async def upscale(jid: str, req: UpscaleReq):
    j = store.get_job(jid)
    ra = (j or {}).get("inputs", {}).get("result_asset")
    if not j or j["status"] != "succeeded" or not ra:
        raise HTTPException(400, "Pick a finished image.")
    return upscale_asset(ra["id"], req.scale, project_code=j.get("project_code"), parent_id=jid)


def upscale_asset(aid: str, scale: int, quote: bool = False, project_code: str | None = None, parent_id: str | None = None) -> dict:
    a = assets.get(aid)
    if a["kind"] != "image":
        raise HTTPException(400, "Only pictures can be upscaled.")
    try:
        prov = pick("image_upscale")
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    params = {"scale": scale, "prompt": f"Upscale x{scale}"}
    inputs = {"image": a["path"], "width": a.get("width"), "height": a.get("height"), "character_url": a["url"]}
    est = prov.estimate("image_upscale", params, inputs)
    if quote:
        return {"credits": est.credits, "usd": est.usd, "provider": prov.name, "note": est.note}
    job = store.create_job(task_type="image_upscale", provider=prov.id, model=prov.model, params=params,
                           inputs=inputs, est_credits=est.credits, est_usd=est.usd,
                           project_code=project_code or None, parent_id=parent_id)
    asyncio.create_task(worker.submit(job))
    return job



# ---------- moodboards ----------
@app.get("/api/boards")
def list_boards():
    return boards.all_boards()


@app.post("/api/boards")
def new_board(req: BoardReq):
    if not req.name:
        raise HTTPException(400, "Give the board a name.")
    return boards.create(req.name, req.project_code or "", req.notes or "")


@app.put("/api/boards/{bid}")
def edit_board(bid: str, req: BoardReq):
    return boards.update(bid, **req.model_dump())


@app.delete("/api/boards/{bid}")
def remove_board(bid: str):
    boards.delete(bid)
    return {"ok": True}


@app.post("/api/boards/{bid}/items")
def add_to_board(bid: str, req: BoardAddReq):
    aid = req.asset
    if req.job:
        j = store.get_job(req.job)
        aid = ((j or {}).get("inputs", {}).get("result_asset") or {}).get("id")
        if not aid and j and j["status"] == "succeeded" and j.get("inputs", {}).get("thumb"):
            # a video: keep its poster frame as the reference
            src = OUTPUTS / j["inputs"]["thumb"]
            copy = OUTPUTS / f"board_{uuid.uuid4().hex[:8]}.jpg"
            copy.write_bytes(src.read_bytes())
            aid = assets.register(copy, origin=req.job)["id"]
    if not aid:
        raise HTTPException(400, "Nothing to add.")
    return boards.add_item(bid, aid, req.role)



# ---------- a person speaking ----------
class TalkingReq(BaseModel):
    photo: str
    text: str = Field("", max_length=5000)
    voice: str = "victoria"
    audio: str | None = None          # a recording (asset) to say instead of the script
    image_processing: str | None = Field(None, pattern="^(optimize|none)$")   # Runway's photo preparation; None: its default
    keep_set: bool = False            # put the talking head back on the photo, so its own background stays
    project_code: str = ""
    quote: bool = False


def talking_job(req: TalkingReq) -> dict:
    """The person in the photo says the script (or the recording). The person is set up once per photo."""
    a = assets.get(req.photo)
    if a["kind"] != "image":
        raise HTTPException(400, "The person must be a photo.")
    try:
        prov = pick("talking_video")
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    params = {"text": req.text.strip(), "voice": req.voice.lower(), "has_audio": bool(req.audio),
              **({"image_processing": req.image_processing} if req.image_processing else {}),
              **({"keep_set": True} if req.keep_set else {}), "prompt": (req.text.strip() or "Recording")[:120]}
    inputs = {"asset": a["id"], "image": a["path"], "character_url": a["url"], "character_type": "image"}
    if req.audio:
        au = assets.get(req.audio)
        if au["kind"] not in ("audio", "video"):
            raise HTTPException(400, "The recording must be a sound.")
        inputs.update(audio=au["path"], audio_seconds=au.get("seconds"))
    try:
        from .providers.avatar import validate
        validate(params)
        prov.check("talking_video", params)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    est = prov.estimate("talking_video", params, inputs)
    if req.quote:
        return {"credits": est.credits, "usd": est.usd, "seconds": est.seconds, "provider": prov.name, "note": est.note}
    job = store.create_job(task_type="talking_video", provider=prov.id, model=prov.model, params=params, inputs=inputs,
                           est_seconds=est.seconds, est_credits=est.credits, est_usd=est.usd, project_code=req.project_code or None)
    asyncio.create_task(worker.submit(job))
    return job


@app.post("/api/talking")
async def talking(req: TalkingReq):
    return talking_job(req)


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
            urls[src] = f"/files/outputs/{store.get_job(src)['output_path']}" if src.startswith("job_") else assets.get(src)["url"]
        except (ValueError, KeyError, TypeError, HTTPException):
            pass
    # and where each clip plays from: the preview opened black when a clip wasn't in the library list yet
    return {**t, "lengths": lens, "urls": urls}


@app.get("/api/timelines")
def list_timelines():
    return timeline.all_timelines()


@app.post("/api/timelines")
def new_timeline(req: TimelineNew):
    return timeline.create(req.name)


@app.get("/api/timelines/{tid}")
def get_timeline(tid: str):
    return _with_lengths(_timeline(tid))


@app.put("/api/timelines/{tid}")
def save_timeline(tid: str, req: TimelineSave):
    _timeline(tid)
    try:
        return timeline.save(tid, req.name, req.doc, req.rev)
    except ValueError as e:
        raise HTTPException(409, str(e)) from e


class TimelineClip(BaseModel):
    source: str = Field(..., max_length=80)
    label: str = Field("", max_length=80)


@app.post("/api/timelines/{tid}/clips")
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


@app.delete("/api/timelines/{tid}")
def delete_timeline(tid: str):
    _timeline(tid)
    timeline.delete(tid)
    return {"ok": True}


@app.get("/api/timeline-media")
def timeline_media():
    """What can go on the timeline: finished videos and sounds from the library, newest first."""
    from .providers.image_edit import IMAGE_TASKS
    vids, sounds = [], []
    for j in store.list_jobs(400):
        if j["status"] != "succeeded":
            continue
        ra = (j.get("inputs") or {}).get("result_asset")
        if j["task_type"] in ("tts", "music", "sfx") and ra:
            sounds.append({"asset": ra["id"], "url": ra["url"], "kind": {"tts": "voice"}.get(j["task_type"], j["task_type"]),
                           "label": (j.get("params") or {}).get("prompt") or j["task_type"], "seconds": ra.get("seconds")})
        elif j["task_type"] not in IMAGE_TASKS and j.get("output_path") and str(j["output_path"]).endswith(".mp4"):
            vids.append({"source": j["id"], "url": f"/files/outputs/{j['output_path']}",
                         "thumb": f"/files/outputs/{j['inputs']['thumb']}" if (j.get("inputs") or {}).get("thumb") else None,
                         "label": (j.get("params") or {}).get("prompt") or j["task_type"],
                         "seconds": timeline.real_seconds(OUTPUTS / j["output_path"]) or j.get("est_seconds")})
    return {"videos": vids[:80], "sounds": sounds[:80]}


@app.get("/api/timeline-peaks/{aid}")
async def timeline_peaks(aid: str):
    """A sound's waveform for its block on the timeline (free, measured on this computer once)."""
    a = assets.get(aid)
    if a.get("kind") not in ("audio", "video"):
        raise HTTPException(400, "Only sounds have a waveform.")
    try:
        return await asyncio.to_thread(timeline.peaks, Path(a["path"]))
    except subprocess.CalledProcessError:
        raise HTTPException(400, "This sound couldn't be read.") from None


@app.post("/api/timelines/{tid}/render")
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


# ---------- canvas ----------
class CanvasNew(BaseModel):
    name: str = Field("", max_length=60)


class CanvasSave(BaseModel):
    rev: int
    doc: dict


class CanvasRun(BaseModel):
    quote: bool = False
    project_code: str = ""


def _canvas(cid: str) -> dict:
    try:
        return canvas.get(cid)
    except KeyError:
        raise HTTPException(404, "No such canvas.") from None


@app.get("/api/canvases")
def list_canvases():
    return canvas.all_canvases()


@app.post("/api/canvases")
def new_canvas(req: CanvasNew):
    return canvas.create(req.name)


@app.get("/api/canvases/{cid}")
def get_canvas(cid: str):
    return canvas.live(_canvas(cid))


@app.put("/api/canvases/{cid}")
def save_canvas(cid: str, req: CanvasSave):
    _canvas(cid)
    try:
        return canvas.live(canvas.save(cid, req.doc, req.rev))
    except ValueError as e:
        raise HTTPException(409, str(e)) from e


@app.delete("/api/canvases/{cid}")
def delete_canvas(cid: str):
    _canvas(cid)
    canvas.delete(cid)
    return {"ok": True}


@app.post("/api/canvases/{cid}/nodes/{nid}/run")
async def run_canvas_node(cid: str, nid: str, req: CanvasRun):
    """Generate from one card with what is joined into it. With quote, only the cost; nothing starts."""
    c = _canvas(cid)
    n = next((n for n in c["nodes"] if n["id"] == nid), None)
    if not n or n["type"] not in canvas.RUNS:
        raise HTTPException(400, "Only a generation card can run.")
    got = canvas.inputs(c, nid)
    if any(w["busy"] for w in got["waiting"]):
        raise HTTPException(400, "Still generating: " + ", ".join(w["card"] for w in got["waiting"] if w["busy"]) + ". Run this card when it has finished.")
    if got["waiting"]:
        raise HTTPException(400, "Nothing made yet in: " + ", ".join(w["card"] for w in got["waiting"]) + ". Run that card first.")
    if len(got["prompt"]) < 3 and n["type"] not in ("upscale", "sound_mix", "ad_set") \
            and not (n["type"] == "talking" and got["sounds"]):
        raise HTTPException(400, "Write what to make, on the card or in a joined text card.")
    d, kind, pics = n["data"], n["type"], got["pictures"]
    if kind == "gen_image":
        r = ImageReq(prompt=got["prompt"][:3000], aspect=d.get("aspect") or "1:1", count=int(d.get("count") or 2),
                     refs=[ImageRef(asset=a) for a in pics[:16]], project_code=req.project_code, quote=req.quote)
        out = await images(r)
    elif kind == "gen_video":
        if len(pics) > 1:
            raise HTTPException(400, "A video starts from one picture: join only one.")
        r = GenReq(prompt=got["prompt"][:1000], image=(pics or [None])[0], duration=int(d.get("duration") or 5),
                   ratio=d.get("ratio") or "720:1280", project_code=req.project_code, quote=req.quote)
        out = await generate(r)
    elif kind == "edit_image":                     # the first joined picture is changed; more are references to copy
        if not pics:
            raise HTTPException(400, "Join the picture to change into this card.")
        out = photo_edit_job(pics[0], got["prompt"][:1000], None, pics[1:4], quote_only=req.quote)
    elif kind == "upscale":
        if len(pics) != 1:
            raise HTTPException(400, "Join one picture into this card." if not pics else "This card takes one picture: join only one.")
        out = upscale_asset(pics[0], int(d.get("scale") or 2), quote=req.quote, project_code=req.project_code)
    elif kind in ("voice", "music", "sfx"):
        if kind == "voice":
            ar = AudioReq(kind="tts", text=got["prompt"][:5000], voice=d.get("voice") or "Maya", project_code=req.project_code, quote=req.quote)
        else:
            ar = AudioReq(kind=kind, prompt=got["prompt"][:4000], duration=float(d.get("duration") or (30 if kind == "music" else 4)),
                          instrumental=True if kind == "music" else None, project_code=req.project_code, quote=req.quote)
        out = await make_audio(ar)
    elif kind == "talking":                        # the joined picture speaks the joined words, or a joined voiceover
        if len(pics) != 1:
            raise HTTPException(400, "Join one photo of the person into this card." if not pics else "This card takes one picture: join only one.")
        rec = next((x["asset"] for x in got["sounds"] if x["kind"] == "voice"), None)
        out = talking_job(TalkingReq(photo=pics[0], text=got["prompt"][:5000], voice=d.get("voice") or "victoria", audio=rec,
                                     keep_set=(d.get("background") or "keep") == "keep",
                                     project_code=req.project_code, quote=req.quote))
    elif kind == "ad_set":                         # a template run: words checked, three sizes laid out here
        if not pics:
            raise HTTPException(400, "Join a picture into this card: a product photo, a generated scene, or both.")
        photo = next((a for a in pics if a not in got["made"]), None)        # a real photo is the product reference
        # the scene: a generated picture, else the last photo joined. One photo alone is both, so the ad shows it
        # whole: a photo brought in may be a scene, not a plain-backdrop packshot (2026-12-10)
        scene = next((a for a in reversed(pics) if a in got["made"]), None) or pics[-1]
        fields = {"product_photo": photo or scene, "scene_photo": scene, "product_name": (d.get("product_name") or "").strip(),
                  "ad_headline": (d.get("ad_headline") or got["prompt"]).strip()[:120], "ad_sub": (d.get("ad_sub") or "").strip(),
                  "ad_cta": d.get("ad_cta") or "Shop now", "ad_offer": (d.get("ad_offer") or "").strip(), "project_code": req.project_code}
        if req.quote:
            return {"credits": 0, "usd": 0.02 if scene and picreview.available() else 0, "provider": "this computer",
                    "note": "Laid out and checked on this computer; finding the product in the scene with Claude is about $0.02."
                    if scene and picreview.available() else "Laid out and checked on this computer: free."}
        out = await template_run("social_ads", RunReq(fields=fields))
    else:                                          # sound_mix: mixed on this computer
        if len(got["clips"]) != 1:
            raise HTTPException(400, "Join one video card into this card." if not got["clips"] else "This card takes one clip: join only one.")
        if not got["sounds"]:
            raise HTTPException(400, "Join a voiceover, music or sound effect card into this card.")
        if req.quote:
            return {"credits": 0, "usd": 0, "provider": "this computer", "note": "Mixing is done on this computer: free."}
        j, _ = _video_of(got["clips"][0])
        if j["task_type"] == "mix":
            j = store.get_job(j["params"]["base"])
        vol = {"voice": 1.0, "music": 0.35, "sfx": 0.8}
        try:
            out = await mixing.run_mix(j, [{"asset": x["asset"], "kind": x["kind"], "volume": vol[x["kind"]], "start": 0, "offset": 0}
                                           for x in got["sounds"]], 1.0, True)
        except RuntimeError as e:
            raise HTTPException(500, str(e)) from e
    if req.quote:
        return out
    ids = [j["id"] for j in store.list_jobs() if out.get("group_id") and j.get("group_id") == out["group_id"]] or [out["id"]]
    return canvas.live(canvas.add_jobs(cid, nid, sorted(set(ids), key=ids.index)))


# ---------- audio ----------
@app.post("/api/audio")
async def make_audio(req: AudioReq):
    try:
        prov = pick(req.kind, req.provider)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    if req.kind == "tts":
        if not (req.text or "").strip():
            raise HTTPException(400, "Write the voiceover script.")
        voices = prov.options().get("tts", {}).get("voices", [])
        if voices and req.voice not in voices:
            raise HTTPException(400, "Unknown voice.")
        spoken = voice.pronounce(req.text.strip(), _brand_and_logo(req.brand_kit)[0].get("pronunciations"))   # brand words said right
        params = {"text": spoken, "script": req.text.strip(), "voice": req.voice, "speed": req.speed, "language": req.language,
                  "prompt": req.text.strip()[:120], "stability": req.stability, "style": req.style}
    else:
        if not (req.prompt or "").strip():
            raise HTTPException(400, "Describe the sound.")
        params = {"prompt": req.prompt.strip(), "duration": req.duration, "loop": req.loop,
                  "instrumental": req.instrumental}
        if req.kind == "music" and not req.duration:
            params["duration"] = 30
    est = prov.estimate(req.kind, params, {})
    if req.quote:
        return {"credits": _times(est.credits, req.takes), "usd": _times(est.usd, req.takes), "provider": prov.name, "note": est.note,
                "speech": speechcheck.preflight(text, duration, bool(audio))}
    return _launch(req.takes, task_type=req.kind, provider=prov.id, model=prov.model, params=params, inputs={},
                   est_seconds=est.seconds, est_credits=est.credits, est_usd=est.usd, project_code=req.project_code or None)


@app.post("/api/jobs/{jid}/sound")
async def sound_for_video(jid: str, req: SoundReq):
    j, src = _video_of(jid)
    try:
        prov = pick("video_sfx")
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    secs = media.probe(src).get("seconds") or 5
    params = {"prompt": req.prompt or "", "preserve_speech": req.preserve_speech}
    inputs = {"video": str(src), "reference_seconds": secs, "reference_url": f"/files/outputs/{j['output_path']}"}
    est = prov.estimate("video_sfx", params, inputs)
    return _launch(req.takes, task_type="video_sfx", provider=prov.id, model=prov.model, params=params, inputs=inputs,
                   est_seconds=secs, est_credits=est.credits, est_usd=est.usd, project_code=j.get("project_code"),
                   parent_id=jid)


@app.post("/api/jobs/{jid}/dub")
async def dub(jid: str, req: DubReq):
    j, src = _video_of(jid)
    try:
        prov = pick("dub")
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    langs = prov.options().get("dub", {}).get("languages", {})
    if langs and req.lang not in langs:
        raise HTTPException(400, "Unsupported language.")
    if not media.probe(src).get("has_audio"):
        raise HTTPException(400, "This clip has no sound to dub.")
    audio_in = INPUTS / f"dub_{uuid.uuid4().hex[:10]}.m4a"
    if not await asyncio.to_thread(finishing.extract_audio_full, src, audio_in):
        raise HTTPException(500, "Could not read the clip's sound.")
    secs = media.probe(src).get("seconds") or 5
    params = {"lang": req.lang, "clone_voice": req.clone_voice, "prompt": f"Dub to {langs.get(req.lang, req.lang)}"}
    inputs = {"video": str(src), "audio_in": str(audio_in), "reference_seconds": secs,
              "reference_url": f"/files/outputs/{j['output_path']}"}
    est = prov.estimate("dub", params, inputs)
    job = store.create_job(task_type="dub", provider=prov.id, model=prov.model, params=params, inputs=inputs,
                           est_seconds=secs, est_credits=est.credits, est_usd=est.usd,
                           project_code=j.get("project_code"), parent_id=jid)
    asyncio.create_task(worker.submit(job))
    return job


@app.post("/api/jobs/{jid}/mix")
async def mix_audio(jid: str, req: MixReq):
    j, _ = _video_of(jid)
    if j["task_type"] == "mix":   # remixing a mix: start again from its picture
        j = store.get_job(j["params"]["base"])
    for l in req.layers:
        if assets.get(l.asset)["kind"] not in ("audio", "video"):
            raise HTTPException(400, "Mix layers must be audio.")
    try:
        return await mixing.run_mix(j, [l.model_dump() for l in req.layers], req.original, req.duck)
    except RuntimeError as e:
        raise HTTPException(500, str(e)) from e


class LocaliseReq(BaseModel):
    lang: str = Field(min_length=2, max_length=8)
    text: str = Field(min_length=1, max_length=5000)
    voice: str | None = None
    speed: float | None = Field(None, ge=0.7, le=1.2)


@app.post("/api/jobs/{jid}/localise")
async def localise(jid: str, req: LocaliseReq):
    """A language version of a mixed spot: new voiceover in that language, same music and effects."""
    j = store.get_job(jid)
    if not j or j["task_type"] != "mix" or j["status"] != "succeeded" or not j["params"].get("layers"):
        raise HTTPException(400, "Pick a finished sound mix that has a voiceover.")
    voice_layer = next((l for l in j["params"]["layers"] if l["kind"] == "voice"), None)
    if not voice_layer:
        raise HTTPException(400, "This mix has no voiceover to replace.")
    src_voice_job = next((x for x in store.list_jobs(500) if (x["inputs"].get("result_asset") or {}).get("id") == voice_layer["asset"]), None)
    voice = req.voice or (src_voice_job or {}).get("params", {}).get("voice") or "Maya"
    try:
        prov = pick("tts")
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    from .providers.audio import DUB_LANGS
    params = {"text": req.text.strip(), "voice": voice, "speed": req.speed, "language": req.lang,
              "prompt": f"{DUB_LANGS.get(req.lang, req.lang)} voiceover: {req.text.strip()[:80]}"}
    inputs = {"localise": {"mix_id": jid, "lang": req.lang, "lang_name": DUB_LANGS.get(req.lang, req.lang)}}
    est = prov.estimate("tts", params, inputs)
    job = store.create_job(task_type="tts", provider=prov.id, model=prov.model, params=params, inputs=inputs,
                           est_credits=est.credits, est_usd=est.usd, project_code=j.get("project_code"), parent_id=jid)
    asyncio.create_task(worker.submit(job))
    return job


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


@app.get("/api/jobs/{jid}/upscale-quote")
def upscale_quote(jid: str, resolution: str = "2k", fps: str = "60"):
    j, src = _video_of(jid)
    inputs = _video_inputs(j, src)
    up = pick("video_upscale").estimate("video_upscale", {"resolution": resolution}, inputs)
    fr = pick("frame_rate").estimate("frame_rate", {"fps": fps}, inputs)
    return {"seconds": inputs["reference_seconds"], "fps": inputs["fps"],
            "upscale": {"credits": up.credits, "usd": up.usd, "note": up.note},
            "frame_rate": {"credits": fr.credits, "usd": fr.usd, "note": fr.note}}


@app.post("/api/jobs/{jid}/upscale-video")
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


@app.post("/api/jobs/{jid}/framerate")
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



# ---------- templates (multi-step flows) ----------
async def _import_video(asset_id: str, project_code: str = "") -> dict:
    """A video the user brings in becomes a finished job, so every clip action works on it."""
    a = assets.get(asset_id)
    if a["kind"] != "video":
        raise HTTPException(400, "Choose a video.")
    job = store.create_job(task_type="import", provider="local", model="upload",
                           params={"prompt": "Imported video"}, inputs={}, project_code=project_code or None)
    out = OUTPUTS / f"{job['id']}{Path(a['path']).suffix}"
    out.write_bytes(Path(a["path"]).read_bytes())
    extra = {}
    thumb = OUTPUTS / f"{job['id']}_thumb.jpg"
    if await asyncio.to_thread(finishing.poster, out, thumb):
        extra["thumb"] = thumb.name
    store.update_job(job["id"], status="succeeded", progress=1, output_path=out.name,
                     est_seconds=media.probe(out).get("seconds"), inputs=json.dumps(extra))
    return store.get_job(job["id"])


def runway_balance():
    from .providers.runway import credit_balance
    return credit_balance()


recipes.bind({
    "generate": lambda prompt, image=None, duration=5, ratio="720:1280", project_code="", board=None, brand=False, camera=None,
                       provider="auto", audio=None, priority="balanced", used=None, sweep=False:
        generate(GenReq(prompt=prompt, image=image, duration=duration, ratio=ratio, project_code=project_code, board=board,
                        brand=brand, camera=camera, provider=provider, audio=audio, priority=priority, used=used, sweep=sweep)),
    "route": lambda text, camera, secs, ratio, priority="balanced", sound=None:
        router.choose(router.read_need(text, camera, secs, ratio, image=True, sound=sound, priority=priority), PROVIDERS),
    "video_model": lambda: pick("image_to_video").model,
    "audio": lambda kind, **kw: make_audio(AudioReq(kind=kind, **kw)),
    "sequence": lambda ids, fmt, xf, project="", lengths=None, fades=None:
        make_sequence(SequenceReq(clips=ids, format=fmt, crossfade=xf, project_code=project, lengths=lengths, fades=fades)),
    "mix": lambda jid, layers, original=1.0: mix_audio(jid, MixReq(original=original, layers=[MixLayer(**l) for l in layers])),
    "deliver": lambda jid, formats: deliver(jid, DeliverReq(formats=formats)),
    "localise": lambda jid, lang, text: localise(jid, LocaliseReq(lang=lang, text=text)),
    "dance": lambda photo, video, start, end, crop, test, project="":
        create_job(JobReq(character=photo, reference=video, start=start, end=end, crop=Crop(**crop),
                          test_seconds=test, project_code=project)),
    "images": lambda prompt, refs, aspect="4:5", project_code="", board=None, brand=False:
        images(ImageReq(prompt=prompt, refs=[ImageRef(**r) for r in refs], aspect=aspect, count=1,
                        project_code=project_code, board=board, brand=brand)),
    "upscale": lambda jid: upscale(jid, UpscaleReq()),
    "dub": lambda jid, lang: dub(jid, DubReq(lang=lang)),
    "import_video": _import_video,
    "audio_credits": lambda kind, params: pick(kind).estimate(kind, params, {}).credits or 0,
    "video_credits": lambda secs: pick("image_to_video").estimate("image_to_video", {"duration": secs}, {}).credits or 0,
    "credits": lambda: runway_balance(),
    "brand": lambda kit=None: _brand_and_logo(kit),
    "learn_words": learn_words,
    "talking": lambda photo, text, voice="victoria", project_code="": talking_job(TalkingReq(photo=photo, text=text, voice=voice, project_code=project_code)),
    "talking_quote": lambda photo, text, voice="victoria": talking_job(TalkingReq(photo=photo, text=text, voice=voice, quote=True)),
})


class CaptionFix(BaseModel):
    lines: list[dict] = Field(default_factory=list, max_length=2000)


@app.get("/api/runs/{rid}/captions")
def run_captions(rid: str):
    try:
        return {"lines": recipes.yt_captions(rid)}
    except KeyError as e:
        raise HTTPException(404, "No such run.") from e
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@app.put("/api/runs/{rid}/captions")
async def fix_captions(rid: str, req: CaptionFix):
    """Corrected captions: the SRT, the captioned video and the vertical clips made again, free."""
    try:
        return await recipes.yt_fix_captions(rid, req.lines)
    except KeyError as e:
        raise HTTPException(404, "No such run.") from e
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


class RunReq(BaseModel):
    fields: dict = Field(default_factory=dict)


def _quote(rid: str, f: dict) -> dict:
    """Rough total before running, from the same per-model prices the jobs use."""
    est = lambda task, params=None, inputs=None, prov="auto": pick(task, prov).estimate(task, params or {}, inputs or {})
    lines = []
    if rid == "product_launch":
        lines.append(("3 shots", 3 * est("image_to_video", {"duration": 5}).credits))
        lines.append(("Voiceover", est("tts", {"text": f.get("tagline", "")}).credits))
        lines.append(("Music 15 s", est("music", {"duration": 15}).credits))
        for lang, text in (f.get("languages") or {}).items():
            if text.strip():
                lines.append((f"{lang.upper()} voice", est("tts", {"text": text}).credits))
    elif rid == "presenter":
        if f.get("person_photo") and (f.get("script") or "").strip():
            q = talking_job(TalkingReq(photo=f["person_photo"], text=f["script"], voice=f.get("avatar_voice") or "victoria", quote=True))
            lines.append(("Person speaking", q["credits"]))
            for lang, text in (f.get("languages") or {}).items():
                if (text or "").strip():
                    lines.append((f"{lang.upper()} version", talking_job(TalkingReq(photo=f["person_photo"], text=text, voice=f.get("avatar_voice") or "victoria", quote=True))["credits"]))
        if f.get("mood") in recipes.MOODS:
            lines.append(("Music", est("music", {"duration": 30}).credits))
    elif rid == "social_3cut":
        n = len([x for x in (f.get("shot1"), f.get("shot2"), f.get("shot3")) if x and x.strip()]) or 3
        lines.append((f"{n} shots", n * est("text_to_video", {"duration": 4}).credits))
        lines.append(("Music", est("music", {"duration": 4 * n + 2}).credits))
    elif rid == "dance":
        secs = max(3.0, float(f.get("end") or 10) - float(f.get("start") or 0))
        lines.append(("3 s test", est("performance", {}, {"reference_seconds": 3}).credits))
        lines.append((f"Full {secs:.0f} s", est("performance", {}, {"reference_seconds": secs}).credits))
    elif rid == "amazon_listing":
        if f.get("generate_scenes"):
            life = f.get("make_lifestyle", True) is not False and not f.get("lifestyle_photo")
            steps = [x for x in (f.get("steps") or "").splitlines() if x.strip()][:3] if f.get("make_steps", True) is not False else []
            n = int(life) + len([i for i in range(len(steps)) if not f.get(f"step{i + 1}_photo")])
            if n:
                lines.append((f"{n} scenes", n * est("image_gen", {"refs": [{}]}).credits))
        lines.append(("Layouts and checks (local)", 0))
    elif rid == "amazon_aplus":
        lines.append(("Module images, copy sheet and checks (local)", 0))
    elif rid == "social_ads":
        if f.get("generate_scene") and not f.get("scene_photo"):
            lines.append(("1 scene", est("image_gen", {"refs": [{}]}).credits))
        if f.get("make_reel") and f.get("reel_music"):
            lines.append(("Reel music", est("music", {"duration": 12}).credits))
        lines.append(("Layouts, checks and reel (local)", 0))
    elif rid == "ad_batch":
        n = recipes.batch_size(f)
        lines.append((f"{n} ads, laid out and checked (local)", 0))
    elif rid == "youtube_edit":
        lines.append(("Cut, level, captions, chapters, thumbnails and Short (on this computer)", 0))
    elif rid == "lookbook":
        n = len([x for x in (f.get("scene1"), f.get("scene2"), f.get("scene3"), f.get("scene4")) if x and x.strip()]) or 4
        lines.append((f"{n} images", n * est("image_gen", {"refs": [{}]}).credits))
        if f.get("upscale"):
            lines.append(("Upscales", n * est("image_upscale", {"scale": 2}, {"width": 1000, "height": 1250}).credits))
    elif rid == "storyboard_film":       # it showed $0.00 while 4 stills cost 28 credits (2026-12-08)
        try:
            n = len(recipes.parse_shots(f.get("shots") or ""))
        except ValueError:
            n = 0
        if n:
            lines.append((f"{n} stills (video later, after you approve them)", n * recipes.SCENE_CREDITS))
    elif rid == "localise_talk":
        secs = 10.0
        if f.get("video"):
            try:
                secs = assets.get(f["video"]).get("seconds") or 10
            except HTTPException:
                pass
        n = len(f.get("langs") or []) or 1
        lines.append((f"{n} dub(s)", n * est("dub", {}, {"reference_seconds": secs}).credits))
    credits = sum(c or 0 for _, c in lines)
    # a price that isn't published stays unknown: summing it as 0 would show a total that is too low
    return {"lines": [{"label": l, "credits": c} for l, c in lines], "credits": credits,
            "usd": round(credits * RUNWAY["usd_per_credit"], 2), "unknown": [l for l, c in lines if c is None]}


@app.get("/api/templates")
def templates():
    return recipes.catalogue()


@app.post("/api/templates/{rid}/quote")
def template_quote(rid: str, req: RunReq):
    if rid not in recipes.RECIPES:
        raise HTTPException(404, "No such template.")
    try:
        return _quote(rid, req.fields)
    except (ValueError, HTTPException) as e:
        raise HTTPException(400, getattr(e, "detail", str(e))) from e


@app.post("/api/templates/{rid}/run")
async def template_run(rid: str, req: RunReq):
    r = recipes.RECIPES.get(rid)
    if not r:
        raise HTTPException(404, "No such template.")
    missing = recipes.missing(rid, req.fields)
    if missing:
        raise HTTPException(400, "Fill in: " + ", ".join(missing))
    short = [f["label"] for f in r["fields"] if f["type"] in ("text", "textarea")
             and req.fields.get(f["id"]) and len(str(req.fields[f["id"]]).strip()) < 3]
    if short:
        raise HTTPException(400, "Write a bit more for: " + ", ".join(short))
    fields = dict(req.fields)
    kits = _kits()
    if fields.get("brand_kit") and fields["brand_kit"] != kits["active"] and fields["brand_kit"] not in kits["kits"]:
        raise HTTPException(400, "That brand kit no longer exists.")
    fields["brand_kit"] = fields.get("brand_kit") or kits["active"]     # the run keeps the brand it was made for
    # every prompt says "the {product}": "a teal mug" typed as is made "the a teal mug" in stills, clips and presets
    if isinstance(fields.get("product_name"), str):
        fields["product_name"] = direction.bare(fields["product_name"])
    return recipes.start(rid, fields)


@app.get("/api/runs")
def runs():
    out = recipes.list_runs()
    for r in out:
        y = (r.get("fields") or {}).get("_yt")
        if y:                       # the transcript stays on the server: the list only needs to know there is one
            r["fields"]["_yt"] = {"captions": len(y.get("segs") or [])}
        a = approvals.view(r)
        r["approval"] = {"stage": a["stage"], "label": a["label"], "open_comments": a["open_comments"],
                         "changed": bool(a["changed_since_approval"])}
    return out


# ---------- who is signed in; what has gone to outside AI services, and the rules for it ----------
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


@app.get("/api/jobs/{jid}/faces")
async def video_faces(jid: str):
    """The faces in a finished video, each with a thumbnail, to pick which to hide. On this computer, free."""
    video = _finished_video(jid)
    try:
        found = await asyncio.to_thread(mosaic.people, video, OUTPUTS, jid, OUTPUTS / f"{jid}_faces.json")
    except (ValueError, RuntimeError) as e:
        raise HTTPException(400, str(e)) from e
    return [{**f, "thumb": f"/files/outputs/{f['thumb']}"} for f in found]


@app.get("/api/jobs/{jid}/still")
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


@app.post("/api/jobs/{jid}/hide-faces")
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


@app.get("/api/me")
def who_am_i(request: Request):
    return auth.me(request)


@app.get("/api/egress")
def egress_log(limit: int = 300):
    """Every request to an outside AI service: when, which, for what, which files, who; and the rules."""
    return {"policy": egress.policy(), "log": egress.log(max(1, min(limit, 2000)))}


class PolicyReq(BaseModel):
    external_generation: bool | None = None
    claude: bool | None = None
    faces_external: bool | None = None


@app.put("/api/policy")
def put_policy(req: PolicyReq, request: Request):
    auth.require(request, "admin")
    u = getattr(request.state, "user", None)
    return egress.set_policy(req.model_dump(exclude_none=True), (u or {}).get("email", ""))


@app.get("/api/budget")
def get_budget():
    """This month's spending against the studio's, each project's and each person's limit."""
    return budget.status()


class BudgetReq(BaseModel):
    monthly_usd: float | None = Field(None, ge=0, le=1_000_000)
    project_usd: float | None = Field(None, ge=0, le=1_000_000)
    person_usd: float | None = Field(None, ge=0, le=1_000_000)
    warn_at: float | None = Field(None, ge=0.1, le=1)
    projects: dict[str, float] | None = None


@app.put("/api/budget")
def put_budget(req: BudgetReq, request: Request):
    auth.require(request, "admin")
    u = getattr(request.state, "user", None)
    budget.save(req.model_dump(exclude_none=True), (u or {}).get("email", ""))
    return budget.status()


@app.get("/api/health")
def health():
    """For the server's monitoring: is the studio up, and does this machine have what it needs."""
    import shutil as sh
    from . import voice
    du = sh.disk_usage(DATA)
    try:
        probe = DATA / ".write-test"
        probe.write_text("ok")
        probe.unlink()
        writable = True
    except OSError:
        writable = False
    cjk = all(voice.caption_font(t, None, l)[0] is not None for t, l in (("한", "ko"), ("日本", "ja"), ("中文", "zh")))
    checks = {"ffmpeg": bool(sh.which("ffmpeg")), "data_writable": writable, "cjk_fonts": cjk,
              "disk_free_gb": round(du.free / 1e9, 1), "runway_key": bool(os.getenv("RUNWAYML_API_SECRET") or os.getenv("RUNWAY_KEY_FROM_PROXY")),
              "claude": picreview.available(), "sign_in": auth.mode()}
    ok = checks["ffmpeg"] and writable and du.free > 2e9
    return JSONResponse({"ok": ok, **checks}, status_code=200 if ok else 503)


@app.get("/api/setup-check")
def setup_check():
    """Every part this computer needs (and the optional ones), with what to do about what's missing."""
    from . import setupcheck
    return setupcheck.summary()


# ---------- agency sign-off ----------
def _approval_payload(run: dict, for_client: bool = False, request: Request | None = None) -> dict:
    run = recipes.refresh_guide(run)
    a = approvals.view(run)
    if for_client:
        a = approvals.client_view(a)
    elif auth.mode() != "off":
        # the client link goes out from the art director: a maker holding it could sign off in the client's name from
        # a private window (2026-12-11)
        u = getattr(request.state, "user", None) if request else None
        if not (u and "ad" in u["roles"]):
            a["token"] = None
    if a.get("token"):
        a["link_days"] = approvals.link_days()
    outs = [{"slot": approvals._key(o), "label": o.get("label", approvals._key(o)), "url": o["url"],
             "video": o["url"].lower().endswith(".mp4"), "before": a["before"].get(approvals._key(o))}
            for o in run["outputs"] if approvals._key(o) and (o.get("asset") or o.get("job"))]
    title = (run.get("fields") or {}).get("product_name") or run["recipe"]
    return {"run": run["id"], "recipe": run["recipe"], "title": title, "project_code": run.get("project_code"),
            "outputs": outs, "approval": a, "fingerprint": approvals.fingerprint(run)}


class ApprovalReq(BaseModel):
    action: str
    who: str = Field(max_length=60)
    role: str = Field(pattern="^(maker|ad|client)$")
    note: str = Field("", max_length=500)


class Pin(BaseModel):
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)


class CommentReq(BaseModel):
    who: str = Field(max_length=60)
    role: str = Field("maker", pattern="^(maker|ad|client)$")
    text: str = Field(max_length=500)
    slot: str | None = None
    at: float | None = Field(None, ge=0, le=36000)      # the second in a video
    pin: Pin | None = None                              # the spot on a picture


@app.get("/api/runs/{rid}/approval")
def approval_get(rid: str, request: Request):
    run = _run_or_404(rid)
    approvals.ensure(rid)
    return _approval_payload(run, request=request)


@app.post("/api/runs/{rid}/approval/link")
def approval_new_link(rid: str, request: Request):
    """A new client link (art director); the old one stops working."""
    run = _run_or_404(rid)
    auth.require(request, "ad")
    approvals.rotate(rid)
    return _approval_payload(run, request=request)


@app.post("/api/runs/{rid}/approval")
def approval_act(rid: str, req: ApprovalReq, request: Request):
    run = _run_or_404(rid)
    who, role = auth.acting(request, req.who, req.role)
    try:
        approvals.act(run, req.action, who, role, req.note)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return _approval_payload(run, request=request)


@app.post("/api/runs/{rid}/approval/comments")
def approval_comment(rid: str, req: CommentReq, request: Request):
    run = _run_or_404(rid)
    who, role = auth.acting(request, req.who, req.role)
    try:
        approvals.comment(run, who, role, req.text, req.slot, req.at, req.pin.model_dump() if req.pin else None)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return _approval_payload(run, request=request)


class ResolveReq(BaseModel):
    who: str = Field("", max_length=60)


@app.post("/api/runs/{rid}/approval/comments/{cid}/resolve")
def approval_resolve(rid: str, cid: str, req: ResolveReq, request: Request):
    run = _run_or_404(rid)
    try:
        approvals.resolve(run, cid, req.who)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return _approval_payload(run, request=request)


def _client_run(token: str) -> dict:
    rid = approvals.run_for_token(token)
    if not rid:
        raise HTTPException(404, "This review link is not valid.")
    return _run_or_404(rid)


@app.get("/review/{token}")
def client_page(token: str, request: Request):
    _client_run(token)
    r = FileResponse(ROOT / "static" / "review.html")
    # its pictures load without signing in (sign-in on): only while this link is valid
    https = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    r.set_cookie(auth.COOKIE, token, httponly=True, samesite="lax", path="/files", max_age=7 * 24 * 3600, secure=https)
    return r


@app.get("/api/review/{token}")
def client_get(token: str):
    return _approval_payload(_client_run(token), for_client=True)


class ClientActReq(BaseModel):
    action: str = Field(pattern="^(client_approve|request_changes)$")
    who: str = Field(max_length=60)
    note: str = Field("", max_length=500)
    seen: str | None = Field(None, max_length=64)      # the fingerprint of what the page showed


@app.post("/api/review/{token}")
def client_act(token: str, req: ClientActReq, request: Request):
    run = _client_run(token)
    # staff signed in can't sign off in the client's name: any maker could, with the link and a typed name (2026-12-11)
    if auth.mode() != "off" and getattr(request.state, "user", None):
        raise HTTPException(403, "Signed-in staff can't sign off for the client; the client uses their link.")
    if approvals.view(run)["stage"] != "client_review":
        raise HTTPException(400, "This isn't waiting for your review right now.")
    if req.seen and req.seen != approvals.fingerprint(run):
        raise HTTPException(409, "The work changed since you opened this page. Reload to see the new version.")
    try:
        via = f"{request.client.host if request.client else ''} · {request.headers.get('user-agent', '')[:120]}"
        approvals.act(run, req.action, req.who, "client", req.note, via=via)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return _approval_payload(run, for_client=True)


class ClientCommentReq(BaseModel):
    who: str = Field(max_length=60)
    text: str = Field(max_length=500)
    slot: str | None = None
    at: float | None = Field(None, ge=0, le=36000)
    pin: Pin | None = None


@app.post("/api/review/{token}/comments")
def client_comment(token: str, req: ClientCommentReq):
    run = _client_run(token)
    try:
        approvals.comment(run, req.who, "client", req.text, req.slot, req.at, req.pin.model_dump() if req.pin else None)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return _approval_payload(run, for_client=True)


# ---------- a single video to sign off: a timeline edit, a canvas result, a generated clip ----------
class ReviewReq(BaseModel):
    title: str = Field("", max_length=80)


@app.post("/api/jobs/{jid}/review")
def send_video_for_review(jid: str, req: ReviewReq, request: Request):
    """Put a finished video through sign-off. A newer cut of the same timeline edit becomes the next version of its
    review (the old one kept for before-and-after) instead of a second review."""
    j = store.get_job(jid)
    if not j or j["status"] != "succeeded" or not str(j.get("output_path") or "").endswith(".mp4"):
        raise HTTPException(400, "Only a finished video can be sent for review.")
    tid = (j.get("params") or {}).get("timeline")
    of = f"timeline:{tid}" if tid else f"job:{jid}"
    title = req.title.strip() or (j.get("params") or {}).get("prompt") or "Video"
    out = {"slot": "video", "label": "Video", "url": f"/files/outputs/{j['output_path']}", "job": jid}
    run = next((r for r in recipes.list_runs(500) if r["recipe"] == "review" and (r.get("fields") or {}).get("_review_of") == of), None)
    if run:
        run = recipes.get_run(run["id"])
        run["outputs"] = [out]
    else:
        now_ = store.now()
        run = {"id": "run_" + uuid.uuid4().hex[:10], "created_at": now_, "updated_at": now_, "recipe": "review",
               "status": "done", "fields": {"product_name": title[:80], "_review_of": of}, "steps": [], "outputs": [out],
               "error": None, "project_code": None}
    recipes._save(run)
    approvals.ensure(run["id"])
    return _approval_payload(run, request=request)


# ---------- listing review ----------
class SlotReq(BaseModel):
    changes: dict = Field(default_factory=dict)


class OrderReq(BaseModel):
    order: list[str]


def _run_or_404(rid: str) -> dict:
    try:
        return recipes.get_run(rid)
    except KeyError:
        raise HTTPException(404, "No such run.")


@app.get("/api/runs/{rid}")
def run_get(rid: str):
    return recipes.refresh_guide(_run_or_404(rid))


@app.post("/api/runs/{rid}/slots/{slot}")
async def run_recompose(rid: str, slot: str, req: SlotReq):
    _run_or_404(rid)
    try:
        return await asyncio.to_thread(recipes.recompose, rid, slot, req.changes)
    except ValueError as e:
        raise HTTPException(400, str(e))


class SceneReq(BaseModel):
    count: int = Field(1, ge=1, le=4)


class PickReq(BaseModel):
    asset: str


@app.post("/api/runs/{rid}/scenes/{key}")
async def run_new_scene(rid: str, key: str, req: SceneReq | None = None):
    _run_or_404(rid)
    try:
        return await recipes.regenerate_scene(rid, key, (req or SceneReq()).count)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/runs/{rid}/scenes/{key}/pick")
async def run_pick_scene(rid: str, key: str, req: PickReq):
    _run_or_404(rid)
    try:
        return recipes.pick_take(rid, key, req.asset)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/runs/{rid}/scenes/{key}/fix")
async def run_fix_scene(rid: str, key: str, req: FixReq):
    """Change only the painted part of one generated picture, then rebuild the image that uses it."""
    run = _run_or_404(rid)
    scene = (run["fields"].get("_scenes") or {}).get(key)
    if not scene:
        raise HTTPException(400, "This picture has nothing to fix yet.")
    if (run["fields"].get("_busy") or {}).get(key):
        raise HTTPException(409, "This picture is already being changed.")
    # the product card's part photos and facts go along unless the user gave a photo of the part
    card = products.get(run["fields"].get("product_card")) if req.is_product else None
    refs = req.refs or [r["asset"] for r in products.refs(card)]
    instruction = req.instruction.strip().rstrip(".") + (". " + products.prompt(card) if card else "")
    j = photo_edit_job(scene, instruction, req.mask, refs, quote_only=req.quote_only)
    if req.quote_only:
        return j
    try:
        return recipes.track_scene_job(rid, key, j["id"])
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/runs/{rid}/scenes/{key}/person")
async def run_person_ref(rid: str, key: str):
    """Use this scene's person (hands, watch, sleeves) for every new scene in the set; key 'none' clears it."""
    _run_or_404(rid)
    try:
        return recipes.set_person_ref(rid, None if key == "none" else key)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/runs/{rid}/scenes/{key}/undo")
async def run_undo_scene(rid: str, key: str):
    _run_or_404(rid)
    try:
        return recipes.undo_scene(rid, key)
    except ValueError as e:
        raise HTTPException(400, str(e))


class ProductPhoto(BaseModel):
    asset: str
    part: str = Field("", max_length=60)


class ProductReq(BaseModel):
    id: str | None = None
    name: str = Field(min_length=1, max_length=80)
    size: str = Field("", max_length=60)
    facts: list[str] = Field(default_factory=list, max_length=20)
    avoid: list[str] = Field(default_factory=list, max_length=20)
    photos: list[ProductPhoto] = Field(default_factory=list, max_length=6)
    colours: list[str] = Field(default_factory=list, max_length=8)    # "lid lining = #89817b"


@app.get("/api/products")
async def list_products():
    return products.all_cards()


@app.post("/api/products")
async def save_product(req: ProductReq):
    try:
        return products.save(req.model_dump())
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.delete("/api/products/{pid}")
async def delete_product(pid: str):
    products.delete(pid)
    return {"ok": True}


class ReportReq(BaseModel):
    asset: str
    problem: str = Field(min_length=3, max_length=300)
    avoid: str = Field("", max_length=300)          # optional: how the picture should look instead
    scope: str = Field("product", pattern="^(product|all)$")


class ReviewReq2(BaseModel):
    asset: str


@app.post("/api/runs/{rid}/scenes/{key}/report")
async def run_report_scene(rid: str, key: str, req: ReportReq):
    """A person says what is wrong with a picture: it is marked failed and becomes a lesson that later
    prompts avoid and later reviews check. Free."""
    run = _run_or_404(rid)
    pid = run["fields"].get("product_card")
    item = lessons.add(req.problem, f"Is the picture free of this problem: {req.problem}?",
                       guard=req.avoid or "", product=pid if req.scope == "product" else None)
    picreview.mark(req.asset, False, req.problem)
    metrics.log("reported", rid=rid, key=key, asset=req.asset, lesson=item["id"], problem=req.problem)
    return {"lesson": item, "run": recipes.get_run(rid)}


@app.post("/api/runs/{rid}/results")
async def batch_results(rid: str, file: UploadFile = File(...)):
    """Bring back an ad report (CSV) to see which headline, picture and format won. Free."""
    _run_or_404(rid)
    raw = await file.read()
    if len(raw) > 5_000_000:
        raise HTTPException(400, "That file is too big for an ad report.")
    encs = ("utf-16",) if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig", "cp949", "latin-1")
    text = None
    for enc in encs:          # Excel saves Korean CSV as cp949 or UTF-16
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:          # a broken UTF-16 file left text unset and the request failed with a server error
        raise HTTPException(400, "This file couldn't be read as a CSV ad report.")
    try:
        return recipes.import_results(rid, text)
    except ValueError as e:
        raise HTTPException(400, str(e))


class HoldReq(BaseModel):
    why: str = Field("", max_length=200)


@app.post("/api/runs/{rid}/batch/{slot}/use")
def batch_use(rid: str, slot: str):
    _run_or_404(rid)
    try:
        return recipes.ad_batch_use(rid, slot)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/runs/{rid}/batch/{slot}/hold")
def batch_hold(rid: str, slot: str, req: HoldReq):
    _run_or_404(rid)
    try:
        return recipes.ad_batch_hold(rid, slot, req.why)
    except ValueError as e:
        raise HTTPException(400, str(e))


class BoxReq(BaseModel):
    box: list[float] | None = Field(None, min_length=4, max_length=4)


@app.post("/api/assets/{aid}/box")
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


# ---------- voiceover finishing ----------
@app.get("/api/voice/fit")
def voice_fit(text: str, seconds: float):
    """How long a script takes to say against a film's length (free, before any voice is made)."""
    b = brand()
    return {**voice.fit(text, seconds), "spoken": voice.pronounce(text, b.get("pronunciations"))}


class TranslateReq(BaseModel):
    text: str = Field(min_length=2, max_length=2000)
    langs: list[str] = Field(min_length=1, max_length=5)
    seconds: float = Field(15, ge=1, le=600)


@app.post("/api/voice/translate")
async def voice_translate(req: TranslateReq):
    """Scripts in other languages written to be said in the same time (Claude, about $0.02)."""
    if not picreview.available():
        raise HTTPException(400, "Translation needs Claude: run `ant auth login` or set ANTHROPIC_API_KEY, then restart.")
    keep = [a for a, _ in voice.parse_dict(brand().get("pronunciations"))] + [brand().get("name") or ""]
    try:
        out = await asyncio.to_thread(voice.translate, req.text, req.langs, req.seconds, [k for k in keep if k])
    except (RuntimeError, ValueError) as e:
        raise HTTPException(400, str(e))
    return {"versions": [{**v, "fit": voice.fit(v["script"], req.seconds, v["lang"])} for v in out]}


class VersionReq(BaseModel):
    lang: str = Field(max_length=8)
    script: str = Field("", max_length=2000)


class FinishReq(BaseModel):
    script: str = Field("", max_length=2000)
    voice: str = "Serene"
    music: bool = True
    captions: bool = True
    versions: list[VersionReq] = Field(default_factory=list, max_length=5)
    shapes: list[str] = Field(default_factory=lambda: ["1:1", "16:9"], max_length=4)
    original: float | None = Field(None, ge=0, le=1)   # the video's own sound under the new one; None: decide
    effects: bool = False             # sound effects on cuts and actions (storyboard films)
    tone: dict | None = None          # voice tuning, done here for free: preset, warmth, air, speed, pitch, music...
    delivery: dict | None = None      # how the voice is spoken (paid with the voice): stability, style


class TuneReq(BaseModel):
    tone: dict = Field(default_factory=dict)


class QuoteReq(BaseModel):
    script: str = Field("", max_length=2000)
    music: bool = True
    effects: bool = False             # sound effects on cuts and actions (storyboard films)
    versions: list[VersionReq] = Field(default_factory=list, max_length=5)


@app.get("/api/runs/{rid}/finish/quote")
def finish_quote(rid: str, script: str = "", music: bool = True, effects: bool = False):
    _run_or_404(rid)
    try:
        return recipes.finish_quote(rid, script, music, None, "run", effects)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/runs/{rid}/finish/quote")
def finish_quote_versions(rid: str, req: QuoteReq):
    _run_or_404(rid)
    try:
        return recipes.finish_quote(rid, req.script, req.music, [v.model_dump() for v in req.versions], "run", req.effects)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/runs/{rid}/finish")
async def finish(rid: str, req: FinishReq):
    _run_or_404(rid)
    try:
        return await recipes.finish_film(rid, req.script, req.voice, req.music, req.captions, [v.model_dump() for v in req.versions],
                                         req.shapes, "run", req.original, req.tone, req.delivery, req.effects)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/voice/tuning")
def voice_tuning():
    """The voice settings, their ranges and the presets."""
    return {"ranges": {k: {"min": r[0], "max": r[1], "neutral": r[2]} for k, r in voice.TUNE_RANGE.items()},
            "presets": voice.TUNE_PRESETS}


@app.post("/api/runs/{rid}/finish/tune/preview")
def sb_tune_preview(rid: str, req: TuneReq):
    _run_or_404(rid)
    try:
        return {"url": recipes.tune_preview(rid, req.tone, "run")}
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/runs/{rid}/finish/tune")
async def sb_tune(rid: str, req: TuneReq):
    _run_or_404(rid)
    try:
        return await recipes.retune(rid, req.tone, "run")
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/jobs/{jid}/finish/tune/preview")
def job_tune_preview(jid: str, req: TuneReq):
    try:
        return {"url": recipes.tune_preview(jid, req.tone, "job")}
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/jobs/{jid}/finish/tune")
async def job_tune(jid: str, req: TuneReq):
    try:
        await recipes.retune(jid, req.tone, "job")
    except ValueError as e:
        raise HTTPException(400, str(e))
    return job_finish_get(jid)


# finishing any finished video (a launch film, a social cut, a single clip)
@app.get("/api/jobs/{jid}/finish")
def job_finish_get(jid: str):
    j = store.get_job(jid)
    if not j:
        raise HTTPException(404, "No such video.")
    return {"job": jid, "url": f"/files/outputs/{j['output_path']}" if j.get("output_path") else None,
            "finished": recipes.finished_view((j["inputs"] or {}).get("finish"))}


@app.post("/api/jobs/{jid}/finish/quote")
def job_finish_quote(jid: str, req: QuoteReq):
    try:
        return recipes.finish_quote(jid, req.script, req.music, [v.model_dump() for v in req.versions], "job")
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/jobs/{jid}/finish")
async def job_finish(jid: str, req: FinishReq):
    try:
        await recipes.finish_film(jid, req.script, req.voice, req.music, req.captions, [v.model_dump() for v in req.versions],
                                  req.shapes, "job", req.original, req.tone, req.delivery)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return job_finish_get(jid)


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


@app.post("/api/runs/{rid}/shots/{i}/keyframes")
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


@app.post("/api/runs/{rid}/shots/{i}/fix")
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


@app.post("/api/runs/{rid}/shots/{i}/find")
async def sb_find(rid: str, i: int):
    """Find the product in this shot's still with Claude (about $0.02)."""
    _run_or_404(rid)
    try:
        return await asyncio.to_thread(recipes.find_product, rid, i)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/runs/{rid}/shots/{i}")
def sb_shot(rid: str, i: int, req: ShotReq):
    _run_or_404(rid)
    try:
        return recipes.shot_update(rid, i, req.pick, req.approve, req.camera, req.video, req.text)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/runs/{rid}/animate/quote")
def sb_quote(rid: str, takes: int = 1, shot: int | None = None, compare: bool = False, priority: str | None = None):
    _run_or_404(rid)
    return recipes.animate_quote(rid, max(1, min(3, takes)), [shot] if shot is not None else None, compare, priority)


@app.post("/api/runs/{rid}/animate")
async def sb_animate(rid: str, req: AnimateReq):
    _run_or_404(rid)
    try:
        return await recipes.animate(rid, req.takes, req.shots, req.compare, req.priority)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/runs/{rid}/assemble")
async def sb_assemble(rid: str):
    _run_or_404(rid)
    try:
        return await recipes.assemble(rid)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/quality/backfill")
async def quality_backfill():
    """Run the motion check on generated clips made before it existed (local, free)."""
    done = 0
    with store.conn() as c:
        rows = c.execute("select id from jobs where status = 'succeeded' and task_type in ('image_to_video', 'text_to_video')").fetchall()
    for r in rows:
        j = store.get_job(r["id"])
        if (j["inputs"] or {}).get("vcheck"):
            continue
        raw = OUTPUTS / (j["inputs"].get("raw") or j["output_path"] or "")
        if not j["output_path"] or not raw.exists():
            continue
        inputs = {**j["inputs"], **(await asyncio.to_thread(worker.motion_check, j, raw))}
        store.update_job(j["id"], inputs=json.dumps(inputs))
        done += 1
    return {"checked": done}


class ColourReq(BaseModel):
    box: list[float] = Field(min_length=4, max_length=4)


@app.post("/api/assets/{aid}/colour")
def asset_colour(aid: str, req: ColourReq):
    """The real colour inside a box of a photo, with plain words for it (free)."""
    a = assets.get(aid)
    if a["kind"] != "image":
        raise HTTPException(400, "Pick a photo.")
    hx = products.sample_colour(a["path"], req.box)
    return {"hex": hx, "name": products.colour_name(hx)}


@app.get("/api/quality")
def quality():
    """How often pictures can be used as they come, what a usable one costs, the commonest mistakes."""
    return {"summary": metrics.summary(), "experiments": metrics.experiments(), "credits_per_picture": recipes.SCENE_CREDITS,
            "cameras": motion_stats.stats(),
            "balance": runway_balance()}


class ExperimentReq(BaseModel):
    rid: str
    keys: list[str] = Field(min_length=1, max_length=4)
    per_arm: int = Field(1, ge=1, le=4)


@app.post("/api/experiments")
async def experiment_start(req: ExperimentReq):
    """Make the same pictures the studio way and the plain way (about 7 credits each), to judge blind."""
    _run_or_404(req.rid)
    try:
        return await recipes.start_experiment(req.rid, req.keys, req.per_arm)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/experiments/{eid}")
def experiment_get(eid: str):
    exp = metrics.get_experiment(eid)
    if not exp:
        raise HTTPException(404, "No such experiment.")
    return metrics.view(exp)


class JudgeReq(BaseModel):
    n: int
    usable: bool
    why: str = Field("", max_length=200)


@app.post("/api/experiments/{eid}/judge")
def experiment_judge(eid: str, req: JudgeReq):
    try:
        return metrics.view(metrics.judge(eid, req.n, req.usable, req.why))
    except KeyError:
        raise HTTPException(404, "No such experiment.")
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/runs/{rid}/scenes/{key}/adscene")
async def run_ad_scene(rid: str, key: str, req: SceneReq | None = None):
    """Tall 9:16 ad versions of one checked scene, composed with room for words (about 7 credits each)."""
    _run_or_404(rid)
    try:
        return await recipes.make_ad_scene(rid, key, (req or SceneReq()).count)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/runs/{rid}/set-check")
async def run_set_check(rid: str):
    """Compare all pictures of a listing with each other (Claude, about $0.12)."""
    _run_or_404(rid)
    if not picreview.available():
        raise HTTPException(400, "The set check needs Claude: run `ant auth login` or set ANTHROPIC_API_KEY, then restart.")
    try:
        return await asyncio.to_thread(recipes.check_set, rid)
    except (RuntimeError, ValueError) as e:
        raise HTTPException(400, str(e))


@app.post("/api/runs/{rid}/scenes/{key}/review")
async def run_review_scene(rid: str, key: str, req: ReviewReq2):
    """Check one picture with Claude now (about $0.08)."""
    _run_or_404(rid)
    if not picreview.available():
        raise HTTPException(400, "Automatic review needs Claude: run `ant auth login` or set ANTHROPIC_API_KEY, then restart.")
    try:
        await asyncio.to_thread(recipes.review_scene, rid, key, req.asset)
    except (RuntimeError, ValueError) as e:
        raise HTTPException(400, str(e))
    return recipes.get_run(rid)


@app.get("/api/lessons")
async def list_lessons():
    return {"builtin": lessons.BUILTIN, "reported": lessons.reported(), "review_available": picreview.available(),
            "usd_per_review": picreview.USD_PER_REVIEW}


@app.delete("/api/lessons/{lid}")
async def delete_lesson(lid: str):
    lessons.remove(lid)
    return {"ok": True}


class SocialReq(BaseModel):
    changes: dict = Field(default_factory=dict)
    version: str = Field("a", pattern="^(a|b)$")
    scene: str | None = None          # "" = product on the brand colour; an asset id = that photo; None = keep


@app.post("/api/runs/{rid}/social")
async def run_social_update(rid: str, req: SocialReq):
    _run_or_404(rid)
    try:
        return await asyncio.to_thread(recipes.social_update, rid, req.changes, req.version, req.scene)
    except ValueError as e:
        raise HTTPException(400, str(e))


class LayoutReq(BaseModel):
    version: str = Field("a", pattern="^(a|b|en|ko|ja|zh|es|fr|de)$")
    fmt: str = ""
    adj: dict | None = None            # None or {} = the automatic layout
    all_sizes: bool = False


@app.post("/api/runs/{rid}/social/preview")
async def run_social_preview(rid: str, req: LayoutReq):
    """One ad with these layout changes, for the editor; nothing is saved."""
    _run_or_404(rid)
    try:
        return await asyncio.to_thread(recipes.social_preview, rid, req.version, req.fmt, req.adj)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/runs/{rid}/batch/{slot}/preview")
async def run_batch_preview(rid: str, slot: str, req: LayoutReq):
    _run_or_404(rid)
    try:
        return await asyncio.to_thread(recipes.batch_preview, rid, slot, req.adj)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/runs/{rid}/batch/{slot}/layout")
async def run_batch_layout(rid: str, slot: str, req: LayoutReq):
    _run_or_404(rid)
    try:
        return await asyncio.to_thread(recipes.batch_layout, rid, slot, req.adj, req.all_sizes)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/runs/{rid}/social/layout")
async def run_social_layout(rid: str, req: LayoutReq):
    """Keep a layout arranged by hand (one size, or the same on all) and remake the version's ads. Free."""
    _run_or_404(rid)
    try:
        return await asyncio.to_thread(recipes.social_layout, rid, req.version, req.fmt, req.adj, req.all_sizes)
    except ValueError as e:
        raise HTTPException(400, str(e))


class LangWordsReq(BaseModel):
    ad_headline: str = Field(max_length=200)
    ad_sub: str = Field("", max_length=200)
    ad_cta: str = Field("", max_length=60)
    ad_offer: str = Field("", max_length=120)


@app.put("/api/runs/{rid}/social/lang/{lang}")
async def run_social_lang(rid: str, lang: str, req: LangWordsReq):
    """A language version of the ad set: its words (typed or a translation someone has read), laid out. Free."""
    _run_or_404(rid)
    try:
        return await asyncio.to_thread(recipes.social_lang_save, rid, lang, req.model_dump())
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.delete("/api/runs/{rid}/social/lang/{lang}")
async def run_social_lang_drop(rid: str, lang: str):
    _run_or_404(rid)
    return recipes.social_lang_drop(rid, lang)


class TranslateReq(BaseModel):
    langs: list[str] = Field(min_length=1, max_length=7)


@app.post("/api/runs/{rid}/social/translate")
async def run_social_translate(rid: str, req: TranslateReq):
    """Suggested words in other languages from Claude (about $0.05, asked first on the page). Nothing is saved."""
    run0 = _run_or_404(rid)
    try:
        budget.check(translate.USD_PER_TRANSLATION, run0.get("project_code") or "")
    except budget.OverBudget as e:
        raise HTTPException(400, str(e))
    try:
        out = await asyncio.to_thread(recipes.social_translate, rid, req.langs)
    except RuntimeError as e:
        raise HTTPException(400, str(e))
    from .translate import USD_PER_TRANSLATION
    # in the cost panel like any paid step (an estimate: the call's own usage isn't read back)
    run = recipes.get_run(rid)
    store.add_usage({"id": "tr_" + uuid.uuid4().hex[:10], "provider": "claude", "model": picreview.MODEL, "task_type": "translate",
                     "project_code": run.get("project_code"), "est_seconds": 0}, 0, USD_PER_TRANSLATION, "succeeded")
    return {"words": out, "usd": USD_PER_TRANSLATION}


@app.delete("/api/runs/{rid}/social/b")
async def run_social_drop_b(rid: str):
    _run_or_404(rid)
    return recipes.social_drop_variant(rid)


@app.post("/api/runs/{rid}/social/reel")
async def run_social_reel(rid: str):
    _run_or_404(rid)
    try:
        return await asyncio.to_thread(recipes.social_reel, rid)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/scenes")
async def list_scenes():
    return recipes.recent_scenes()


class VideoReq(BaseModel):
    formats: list[str] = Field(default_factory=lambda: ["16:9", "1:1"])
    music: bool = True


@app.post("/api/runs/{rid}/video")
async def run_video(rid: str, req: VideoReq):
    _run_or_404(rid)
    try:
        return await recipes.make_video(rid, req.formats, req.music)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/runs/{rid}/video/quote")
def run_video_quote(rid: str):
    run = _run_or_404(rid)
    order, durs, opener = recipes.video_plan(run)
    secs = listing.video_seconds(durs, opener)
    music = pick("music", "auto").estimate("music", {"duration": round(secs + 1)}, {}).credits
    return {"seconds": round(secs, 1), "credits": music, "usd": round(music * RUNWAY["usd_per_credit"], 2)}


@app.post("/api/runs/{rid}/order")
def run_order(rid: str, req: OrderReq):
    _run_or_404(rid)
    try:
        return recipes.reorder(rid, req.order)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/runs/{rid}/zip")
def run_zip(rid: str):
    """Every slot image in the chosen order, named 01_main.jpg, 02_benefits.jpg ..."""
    import zipfile
    run = _run_or_404(rid)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
        n = 0
        for o in run["outputs"]:
            if o.get("slot") and o.get("asset"):
                n += 1
                src = Path(assets.get(o["asset"])["path"])
                z.write(src, recipes.batch_file(o) if run.get("recipe") == "ad_batch" and o["slot"].startswith("ad_")
                        else f"{n:02d}_{o['slot']}{src.suffix if src.suffix in ('.txt', '.png') else '.jpg'}")
        if run.get("recipe") == "ad_batch":
            z.writestr("ads.csv", recipes.ad_batch_manifest(run))
    buf.seek(0)
    name = (run.get("project_code") or "listing").replace(" ", "_")
    # a project code in Korean broke the download (the header takes Latin-1 only): ASCII name plus the real one
    from urllib.parse import quote
    plain = re.sub(r"[^A-Za-z0-9._-]", "_", name) or "listing"
    return StreamingResponse(buf, media_type="application/zip",
                             headers={"Content-Disposition": f'attachment; filename="{plain}_{rid}.zip"; '
                                                             f"filename*=UTF-8''{quote(name)}_{rid}.zip"})
