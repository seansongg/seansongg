"""Quality: the backfill, the numbers, experiments and lessons."""
import asyncio
import json

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from .. import audit, auth, motion_stats, lessons, metrics, recipes, store, worker
from .. import review as picreview
from ..config import OUTPUTS
from .runs import runway_balance, _run_or_404

api = APIRouter()


@api.post("/api/quality/backfill")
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


@api.get("/api/quality")
def quality():
    """How often pictures can be used as they come, what a usable one costs, the commonest mistakes."""
    return {"summary": metrics.summary(), "experiments": metrics.experiments(), "credits_per_picture": recipes.SCENE_CREDITS,
            "cameras": motion_stats.stats(),
            "balance": runway_balance()}


class ExperimentReq(BaseModel):
    rid: str
    keys: list[str] = Field(min_length=1, max_length=4)
    per_arm: int = Field(1, ge=1, le=4)
    force: bool = False          # send even though a prompt check found a problem (the person read it and accepts)
    arms: list[str] = Field(default_factory=lambda: ["studio", "plain"], max_length=2)   # one way alone costs half


class PreviewReq(BaseModel):
    rid: str
    keys: list[str] = Field(min_length=1, max_length=4)
    arms: list[str] = Field(default_factory=lambda: ["studio", "plain"], max_length=2)


@api.post("/api/experiments/preview")
def experiment_preview(req: PreviewReq):
    """The exact prompts an experiment would send, with what the prompt checks found. Free: nothing is sent."""
    _run_or_404(req.rid)
    try:
        return {"prompts": recipes.experiment_preview(req.rid, req.keys, tuple(req.arms))}
    except ValueError as e:
        raise HTTPException(400, str(e))


@api.post("/api/experiments")
async def experiment_start(req: ExperimentReq):
    """Make the same pictures the studio way and the plain way (about 7 credits each), to judge blind."""
    _run_or_404(req.rid)
    try:
        return await recipes.start_experiment(req.rid, req.keys, req.per_arm, req.force, tuple(req.arms))
    except ValueError as e:
        raise HTTPException(400, str(e))


@api.get("/api/experiments/{eid}")
def experiment_get(eid: str):
    exp = metrics.get_experiment(eid)
    if not exp:
        raise HTTPException(404, "No such experiment.")
    return metrics.view(exp)


class JudgeReq(BaseModel):
    n: int
    usable: bool
    why: str = Field("", max_length=200)


@api.post("/api/experiments/{eid}/judge")
def experiment_judge(eid: str, req: JudgeReq):
    try:
        return metrics.view(metrics.judge(eid, req.n, req.usable, req.why))
    except KeyError:
        raise HTTPException(404, "No such experiment.")
    except ValueError as e:
        raise HTTPException(400, str(e))


@api.get("/api/lessons")
async def list_lessons():
    return {"builtin": lessons.BUILTIN, "reported": lessons.reported(), "review_available": picreview.available(),
            "usd_per_review": picreview.USD_PER_REVIEW}


@api.delete("/api/lessons/{lid}")
async def delete_lesson(lid: str, request: Request):
    # a lesson guards every later picture: removing one is an art director's call, and written down (2026-12-12)
    auth.require(request, "ad")
    lessons.remove(lid)
    audit.log("lesson", f"Lesson removed: {lid}", audit.who_of(request))
    return {"ok": True}
