"""One job: list and read, review, motion checks, cancel, deliver, continue, sequence, upscale."""
import asyncio
import json
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .. import assets, egress, filmreview, library, products, reframe, finishing, store, worker
from .. import review as picreview
from ..config import OUTPUTS
from ..providers import PROVIDERS, pick
from .generate import _launch
from .brand import brand

api = APIRouter()


class UpscaleReq(BaseModel):
    scale: int = Field(2, ge=2, le=4)
    quote: bool = False               # only say what it would cost (the button shows it before anything is spent)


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


@api.get("/api/jobs")
def jobs(limit: int = 50, before: str | None = None, q: str | None = None):
    """Newest first, each with a title a person can read (product · template · shot), not the model prompt."""
    return library.titled(store.list_jobs(max(1, min(200, limit)), before, q))


@api.get("/api/projects")
def projects():
    """Every project code used, for the library's filter (not only those among the newest jobs)."""
    return store.project_codes()


@api.get("/api/jobs/{jid}")
def job(jid: str):
    j = store.get_job(jid)
    if not j:
        raise HTTPException(404, "No such job.")
    return j


class MotionReq(BaseModel):
    box: list[float] | None = Field(None, min_length=4, max_length=4)


@api.post("/api/jobs/{jid}/motion-check")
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


class ClipVerdictReq(BaseModel):
    ok: bool
    note: str = Field("", max_length=300)


@api.post("/api/jobs/{jid}/verdict")
def job_verdict(jid: str, req: ClipVerdictReq):
    """A person's word on a clip ("the key sticks to the fingers"). It beats the motion check in what the studio
    learns, so model choice follows what people actually reject. Free."""
    j = store.get_job(jid)
    if not j or j["status"] != "succeeded" or j["task_type"] not in ("image_to_video", "text_to_video"):
        raise HTTPException(400, "Only finished generated clips can be judged.")
    inputs = dict(j["inputs"], person_verdict={"ok": req.ok, "note": req.note.strip(), "at": store.now()})
    store.update_job(jid, inputs=json.dumps(inputs))
    return store.get_job(jid)


@api.post("/api/jobs/{jid}/motion-review")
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


class FilmReviewReq(BaseModel):
    product: str | None = None        # the product card whose facts the video is checked against
    quote: bool = False
    lang: str = Field("en", pattern="^(en|ko|es)$")      # the language the findings are written in


@api.post("/api/jobs/{jid}/film-review")
async def job_film_review(jid: str, req: FilmReviewReq):
    """A finished video (a clip or a whole film) watched from start to end by an outside model, against the product
    card's facts and the studio's lessons. The video is sent to OpenAI and deleted there after it is read."""
    j = store.get_job(jid)
    if not j or j["status"] != "succeeded" or not str(j.get("output_path") or "").lower().endswith((".mp4", ".mov", ".webm")):
        raise HTTPException(400, "Pick a finished video.")
    ok, why = filmreview.available()
    if req.quote:
        return {"available": ok, "reason": why, "usd": None, "model": filmreview.MODEL,
                "note": "The price isn't known beforehand: OpenAI bills what the model reads of the video at "
                        f"${filmreview.USD_PER_MTOK['in']:g} per million tokens in and ${filmreview.USD_PER_MTOK['out']:g} out, "
                        "and publishes no figure per second of video. The result shows what the check cost."}
    if not ok:
        raise HTTPException(400, why)
    card = products.get(req.product) if req.product else None
    lengths = None
    if j["task_type"] == "sequence" and isinstance(j["params"].get("lengths"), list):
        lengths = j["params"]["lengths"]
    try:
        r = await asyncio.to_thread(filmreview.review, OUTPUTS / j["output_path"], card, (card or {}).get("id"), lengths, req.lang)
    except (RuntimeError, egress.Blocked) as e:
        raise HTTPException(400, str(e))
    r["at"] = store.now()
    r["product"] = (card or {}).get("name")
    if r.get("usd"):
        store.add_usage({"id": jid, "provider": "openai", "model": filmreview.MODEL, "task_type": "film_review",
                         "project_code": j.get("project_code"), "user_name": j.get("user_name"), "est_seconds": 0},
                        0, r["usd"], "succeeded")
    store.update_job(jid, inputs=json.dumps(dict(store.get_job(jid)["inputs"], freview=r)))
    return store.get_job(jid)


@api.post("/api/jobs/{jid}/cancel")
async def cancel(jid: str):
    j = store.get_job(jid)
    if not j:
        raise HTTPException(404, "No such job.")
    if j["status"] in ("queued", "running"):
        if j.get("provider_task_id"):
            await PROVIDERS[j["provider"]].cancel(j["provider_task_id"])
        store.update_job(jid, status="cancelled")
    return store.get_job(jid)


# ---------- review ----------
SIGN_OFF_ONLY = ("Approval goes through Sign-off (maker, art director, client): use Send for sign-off. "
                 "Here you can shortlist a picture or reject it.")


@api.patch("/api/jobs/{jid}/review")
def review(jid: str, req: ReviewReq):
    if not store.get_job(jid):
        raise HTTPException(404, "No such job.")
    upd = req.model_dump(exclude_none=True)
    # an "Approved" anyone could click was what delivered files carried, beside the real sign-off (2026-12-12)
    if upd.get("review_status") in ("review", "approved"):
        raise HTTPException(400, SIGN_OFF_ONLY)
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
@api.post("/api/jobs/{jid}/deliver")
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
@api.post("/api/jobs/{jid}/continue")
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
@api.post("/api/sequence")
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
    notes = products.made_before_change([_picture_time(c) for c in req.clips])
    if notes:
        extra["notes"] = notes
    store.update_job(job["id"], status="succeeded", progress=1, output_path=out.name, est_seconds=secs,
                     inputs=json.dumps(extra))
    return store.get_job(job["id"])


def _picture_time(jid: str) -> str | None:
    """When the picture a clip shows was made: the clip's own start, or its still's if that is older."""
    j = store.get_job(jid) or {}
    t = j.get("created_at")
    aid = (j.get("inputs") or {}).get("asset")
    try:
        from datetime import datetime, timezone
        from ..config import INPUTS
        made = datetime.fromtimestamp((INPUTS / f"{aid}.json").stat().st_mtime, timezone.utc).isoformat(timespec="seconds")
        t = min(t, made) if t else made
    except (OSError, TypeError):
        pass
    return t


@api.post("/api/jobs/{jid}/upscale")
async def upscale(jid: str, req: UpscaleReq):
    j = store.get_job(jid)
    ra = (j or {}).get("inputs", {}).get("result_asset")
    if not j or j["status"] != "succeeded" or not ra:
        raise HTTPException(400, "Pick a finished image.")
    return upscale_asset(ra["id"], req.scale, quote=req.quote, project_code=j.get("project_code"), parent_id=jid)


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
