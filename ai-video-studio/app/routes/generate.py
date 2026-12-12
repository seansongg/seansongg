"""Making new jobs: video from a photo, edits, photo edits, images, a person speaking, the model router."""
import asyncio
import uuid
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .. import assets, boards, router, listing, media, regions, store, worker
from .. import speechcheck
from .. import recipes
from ..config import INPUTS, OUTPUTS, RUNWAY
from ..providers import PROVIDERS, pick
from .models import GenReq, ImageReq
from .brand import brand

api = APIRouter()


class Crop(BaseModel):
    x: float = Field(0, ge=0, le=1)
    y: float = Field(0, ge=0, le=1)
    w: float = Field(1, gt=0, le=1)
    h: float = Field(1, gt=0, le=1)


class PhotoEditReq(BaseModel):
    asset: str
    instruction: str = Field(min_length=3, max_length=1000)
    provider: str = "auto"
    mask: str | None = None            # PNG data URL of the painted part; only that part may change
    refs: list[str] = Field(default_factory=list, max_length=3)   # photos of the real part to copy


class EditReq(BaseModel):
    provider: str = "auto"
    video: str
    start: float = Field(0, ge=0)
    end: float
    prompt: str = Field(min_length=3, max_length=1000)
    project_code: str = ""
    takes: int = Field(1, ge=1, le=4)
    board: str | None = None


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


@api.get("/api/estimate")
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


@api.post("/api/photo-edit")
async def photo_edit(req: PhotoEditReq):
    return photo_edit_job(req.asset, req.instruction, req.mask, req.refs, req.provider)


@api.post("/api/jobs")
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


def _main():
    """app.main, read when used: tests swap main._route, as they did when these routes were in main.py."""
    from .. import main
    return main


def _route(req: GenReq, task: str) -> dict:
    need = router.read_need(req.prompt, req.camera, req.duration, req.ratio, image=task == "image_to_video",
                            sound=req.audio, priority=req.priority)
    return router.choose(need, PROVIDERS)


@api.get("/api/route")
def route_preview(prompt: str = "", image: bool = True, duration: int = 5, ratio: str = "720:1280",
                  camera: str | None = None, audio: bool | None = None, priority: str = "balanced"):
    """Which model Auto would use for this shot, why, and the alternatives. Free."""
    req = GenReq(prompt=prompt if len(prompt) >= 3 else "a shot", duration=duration, ratio=ratio, camera=camera,
                 audio=audio, priority=priority)
    try:
        return _main()._route(req, "image_to_video" if image else "text_to_video")
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@api.get("/api/speech/preflight")
def speech_preflight(prompt: str = "", seconds: float = 8, audio: bool = True):
    """Before a take is paid for: what in its quoted lines is likely to come out wrong (free, nothing is sent)."""
    return {"warnings": speechcheck.preflight(prompt, seconds, audio)}


@api.post("/api/generate")
async def generate(req: GenReq):
    task = "image_to_video" if req.image else "text_to_video"
    route = None
    try:
        if req.provider in ("", "auto"):
            route = _main()._route(req, task)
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
    if prov.id != "still":                        # a camera move on a still is free
        recipes.precheck([text[:1000]], "clip")   # the text as sent, brand look and board notes included (in a run)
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


@api.post("/api/edit")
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



# ---------- images ----------
@api.post("/api/images")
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
    recipes.precheck([prompt])                    # the text as sent, brand look and board notes included (in a run)
    if not req.quote and not recipes.core.RUN.get():
        # outside a run too: New images had no prompt check, and a starter's "[product]" was sent as written (2026-12-11).
        # Everything here is the person's own text (prompt, board notes, brand look), so this catches blanks,
        # left-over placeholders and repeated sentences
        from .. import promptlint
        notes = promptlint.check(prompt, prompt)
        if notes:
            raise HTTPException(400, f"Nothing was sent: {notes[0]}")
    params = {"prompt": prompt, "aspect": req.aspect, "quality": req.quality, "board": board["name"] if board else None,
              "refs": [{"tag": r["tag"], "person": r["person"], "url": r["url"]} for r in refs],
              # what the person gave, apart from the board and brand text added above: Vary sends these again, so the
              # product reference isn't lost and the board's look isn't added a second time (2026-12-11)
              "user_prompt": req.prompt, "user_refs": [{"asset": r.asset, "tag": r.tag, "person": r.person} for r in req.refs],
              "board_id": req.board, "brand": req.brand}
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
        from ..providers.avatar import validate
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


@api.post("/api/talking")
async def talking(req: TalkingReq):
    return talking_job(req)
