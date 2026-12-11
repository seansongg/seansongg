"""Social ads and the ad batch: layouts, languages, the reel, results, use or hold."""
import asyncio
import uuid

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from .. import recipes, store
from .. import review as picreview, translate, budget
from .runs import _run_or_404

api = APIRouter()


@api.post("/api/runs/{rid}/results")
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


@api.post("/api/runs/{rid}/batch/{slot}/use")
def batch_use(rid: str, slot: str):
    _run_or_404(rid)
    try:
        return recipes.ad_batch_use(rid, slot)
    except ValueError as e:
        raise HTTPException(400, str(e))


@api.post("/api/runs/{rid}/batch/{slot}/hold")
def batch_hold(rid: str, slot: str, req: HoldReq):
    _run_or_404(rid)
    try:
        return recipes.ad_batch_hold(rid, slot, req.why)
    except ValueError as e:
        raise HTTPException(400, str(e))


class SocialReq(BaseModel):
    changes: dict = Field(default_factory=dict)
    version: str = Field("a", pattern="^(a|b)$")
    scene: str | None = None          # "" = product on the brand colour; an asset id = that photo; None = keep


@api.post("/api/runs/{rid}/social")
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


@api.post("/api/runs/{rid}/social/preview")
async def run_social_preview(rid: str, req: LayoutReq):
    """One ad with these layout changes, for the editor; nothing is saved."""
    _run_or_404(rid)
    try:
        return await asyncio.to_thread(recipes.social_preview, rid, req.version, req.fmt, req.adj)
    except ValueError as e:
        raise HTTPException(400, str(e))


@api.post("/api/runs/{rid}/batch/{slot}/preview")
async def run_batch_preview(rid: str, slot: str, req: LayoutReq):
    _run_or_404(rid)
    try:
        return await asyncio.to_thread(recipes.batch_preview, rid, slot, req.adj)
    except ValueError as e:
        raise HTTPException(400, str(e))


@api.post("/api/runs/{rid}/batch/{slot}/layout")
async def run_batch_layout(rid: str, slot: str, req: LayoutReq):
    _run_or_404(rid)
    try:
        return await asyncio.to_thread(recipes.batch_layout, rid, slot, req.adj, req.all_sizes)
    except ValueError as e:
        raise HTTPException(400, str(e))


@api.post("/api/runs/{rid}/social/layout")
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


@api.put("/api/runs/{rid}/social/lang/{lang}")
async def run_social_lang(rid: str, lang: str, req: LangWordsReq):
    """A language version of the ad set: its words (typed or a translation someone has read), laid out. Free."""
    _run_or_404(rid)
    try:
        return await asyncio.to_thread(recipes.social_lang_save, rid, lang, req.model_dump())
    except ValueError as e:
        raise HTTPException(400, str(e))


@api.delete("/api/runs/{rid}/social/lang/{lang}")
async def run_social_lang_drop(rid: str, lang: str):
    _run_or_404(rid)
    return recipes.social_lang_drop(rid, lang)


class TranslateReq(BaseModel):
    langs: list[str] = Field(min_length=1, max_length=7)


@api.post("/api/runs/{rid}/social/translate")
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
    from ..translate import USD_PER_TRANSLATION
    # in the cost panel like any paid step (an estimate: the call's own usage isn't read back)
    run = recipes.get_run(rid)
    store.add_usage({"id": "tr_" + uuid.uuid4().hex[:10], "provider": "claude", "model": picreview.MODEL, "task_type": "translate",
                     "project_code": run.get("project_code"), "est_seconds": 0}, 0, USD_PER_TRANSLATION, "succeeded")
    return {"words": out, "usd": USD_PER_TRANSLATION}


@api.delete("/api/runs/{rid}/social/b")
async def run_social_drop_b(rid: str):
    _run_or_404(rid)
    return recipes.social_drop_variant(rid)


@api.post("/api/runs/{rid}/social/reel")
async def run_social_reel(rid: str):
    _run_or_404(rid)
    try:
        return await asyncio.to_thread(recipes.social_reel, rid)
    except ValueError as e:
        raise HTTPException(400, str(e))
