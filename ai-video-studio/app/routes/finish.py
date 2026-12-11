"""Finishing: voiceover, music, captions and tuning, for a run's film or a single job."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .. import voice, recipes, store
from .runs import _run_or_404

api = APIRouter()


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


@api.get("/api/runs/{rid}/finish/quote")
def finish_quote(rid: str, script: str = "", music: bool = True, effects: bool = False):
    _run_or_404(rid)
    try:
        return recipes.finish_quote(rid, script, music, None, "run", effects)
    except ValueError as e:
        raise HTTPException(400, str(e))


@api.post("/api/runs/{rid}/finish/quote")
def finish_quote_versions(rid: str, req: QuoteReq):
    _run_or_404(rid)
    try:
        return recipes.finish_quote(rid, req.script, req.music, [v.model_dump() for v in req.versions], "run", req.effects)
    except ValueError as e:
        raise HTTPException(400, str(e))


@api.post("/api/runs/{rid}/finish")
async def finish(rid: str, req: FinishReq):
    _run_or_404(rid)
    try:
        return await recipes.finish_film(rid, req.script, req.voice, req.music, req.captions, [v.model_dump() for v in req.versions],
                                         req.shapes, "run", req.original, req.tone, req.delivery, req.effects)
    except ValueError as e:
        raise HTTPException(400, str(e))


@api.get("/api/voice/tuning")
def voice_tuning():
    """The voice settings, their ranges and the presets."""
    return {"ranges": {k: {"min": r[0], "max": r[1], "neutral": r[2]} for k, r in voice.TUNE_RANGE.items()},
            "presets": voice.TUNE_PRESETS}


@api.post("/api/runs/{rid}/finish/tune/preview")
def sb_tune_preview(rid: str, req: TuneReq):
    _run_or_404(rid)
    try:
        return {"url": recipes.tune_preview(rid, req.tone, "run")}
    except ValueError as e:
        raise HTTPException(400, str(e))


@api.post("/api/runs/{rid}/finish/tune")
async def sb_tune(rid: str, req: TuneReq):
    _run_or_404(rid)
    try:
        return await recipes.retune(rid, req.tone, "run")
    except ValueError as e:
        raise HTTPException(400, str(e))


@api.post("/api/jobs/{jid}/finish/tune/preview")
def job_tune_preview(jid: str, req: TuneReq):
    try:
        return {"url": recipes.tune_preview(jid, req.tone, "job")}
    except ValueError as e:
        raise HTTPException(400, str(e))


@api.post("/api/jobs/{jid}/finish/tune")
async def job_tune(jid: str, req: TuneReq):
    try:
        await recipes.retune(jid, req.tone, "job")
    except ValueError as e:
        raise HTTPException(400, str(e))
    return job_finish_get(jid)


# finishing any finished video (a launch film, a social cut, a single clip)
@api.get("/api/jobs/{jid}/finish")
def job_finish_get(jid: str):
    j = store.get_job(jid)
    if not j:
        raise HTTPException(404, "No such video.")
    return {"job": jid, "url": f"/files/outputs/{j['output_path']}" if j.get("output_path") else None,
            "finished": recipes.finished_view((j["inputs"] or {}).get("finish"))}


@api.post("/api/jobs/{jid}/finish/quote")
def job_finish_quote(jid: str, req: QuoteReq):
    try:
        return recipes.finish_quote(jid, req.script, req.music, [v.model_dump() for v in req.versions], "job")
    except ValueError as e:
        raise HTTPException(400, str(e))


@api.post("/api/jobs/{jid}/finish")
async def job_finish(jid: str, req: FinishReq):
    try:
        await recipes.finish_film(jid, req.script, req.voice, req.music, req.captions, [v.model_dump() for v in req.versions],
                                  req.shapes, "job", req.original, req.tone, req.delivery)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return job_finish_get(jid)
