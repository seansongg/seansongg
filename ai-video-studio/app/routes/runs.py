"""Templates and runs: start, quote, list, captions, listing scenes and takes, the run's video, order, zip."""
import asyncio
import re
import io
import json
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from .. import approvals, assets, direction, finishing, lessons, listing, media, metrics, products, recipes, store
from .. import review as picreview
from ..config import OUTPUTS, RUNWAY
from ..providers import pick
from .generate import photo_edit_job, TalkingReq, talking_job
from .brand import _kits

api = APIRouter()


class FixReq(BaseModel):
    instruction: str = Field(min_length=3, max_length=1000)
    mask: str
    refs: list[str] = Field(default_factory=list, max_length=3)
    quote_only: bool = False
    is_product: bool = True        # False when the painted part is not the product (a watch, a sleeve, a prop)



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
    from ..providers.runway import credit_balance
    return credit_balance()


class CaptionFix(BaseModel):
    lines: list[dict] = Field(default_factory=list, max_length=2000)


@api.get("/api/runs/{rid}/captions")
def run_captions(rid: str):
    try:
        return {"lines": recipes.yt_captions(rid)}
    except KeyError as e:
        raise HTTPException(404, "No such run.") from e
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@api.put("/api/runs/{rid}/captions")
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


@api.get("/api/templates")
def templates():
    return recipes.catalogue()


@api.post("/api/templates/{rid}/quote")
def template_quote(rid: str, req: RunReq):
    if rid not in recipes.RECIPES:
        raise HTTPException(404, "No such template.")
    try:
        return _quote(rid, req.fields)
    except (ValueError, HTTPException) as e:
        raise HTTPException(400, getattr(e, "detail", str(e))) from e


@api.post("/api/templates/{rid}/run")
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


@api.get("/api/runs")
def runs():
    out = recipes.list_runs()
    for r in out:
        y = (r.get("fields") or {}).get("_yt")
        if y:                       # the transcript stays on the server: the list only needs to know there is one
            r["fields"]["_yt"] = {"captions": len(y.get("segs") or [])}
        a = approvals.view(r)
        last = (a.get("history") or [None])[-1]
        # what happened last and what the client left open: the "Needs you" list is built from these
        r["approval"] = {"stage": a["stage"], "label": a["label"], "open_comments": a["open_comments"],
                         "changed": bool(a["changed_since_approval"]),
                         "last": {"action": last["action"], "t": last["t"], "role": last.get("role")} if last else None,
                         "client_open": sum(1 for c in a.get("comments") or [] if c.get("role") == "client" and not c.get("resolved"))}
    return out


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


@api.get("/api/runs/{rid}")
def run_get(rid: str):
    return recipes.refresh_guide(_run_or_404(rid))


@api.post("/api/runs/{rid}/slots/{slot}")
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


@api.post("/api/runs/{rid}/scenes/{key}")
async def run_new_scene(rid: str, key: str, req: SceneReq | None = None):
    _run_or_404(rid)
    try:
        return await recipes.regenerate_scene(rid, key, (req or SceneReq()).count)
    except ValueError as e:
        raise HTTPException(400, str(e))


@api.post("/api/runs/{rid}/scenes/{key}/pick")
async def run_pick_scene(rid: str, key: str, req: PickReq):
    _run_or_404(rid)
    try:
        return recipes.pick_take(rid, key, req.asset)
    except ValueError as e:
        raise HTTPException(400, str(e))


@api.post("/api/runs/{rid}/scenes/{key}/fix")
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


@api.post("/api/runs/{rid}/scenes/{key}/person")
async def run_person_ref(rid: str, key: str):
    """Use this scene's person (hands, watch, sleeves) for every new scene in the set; key 'none' clears it."""
    _run_or_404(rid)
    try:
        return recipes.set_person_ref(rid, None if key == "none" else key)
    except ValueError as e:
        raise HTTPException(400, str(e))


@api.post("/api/runs/{rid}/scenes/{key}/undo")
async def run_undo_scene(rid: str, key: str):
    _run_or_404(rid)
    try:
        return recipes.undo_scene(rid, key)
    except ValueError as e:
        raise HTTPException(400, str(e))


class ReportReq(BaseModel):
    asset: str
    problem: str = Field(min_length=3, max_length=300)
    avoid: str = Field("", max_length=300)          # optional: how the picture should look instead
    scope: str = Field("product", pattern="^(product|all)$")


class ReviewReq2(BaseModel):
    asset: str


@api.post("/api/runs/{rid}/scenes/{key}/report")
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


@api.post("/api/runs/{rid}/scenes/{key}/adscene")
async def run_ad_scene(rid: str, key: str, req: SceneReq | None = None):
    """Tall 9:16 ad versions of one checked scene, composed with room for words (about 7 credits each)."""
    _run_or_404(rid)
    try:
        return await recipes.make_ad_scene(rid, key, (req or SceneReq()).count)
    except ValueError as e:
        raise HTTPException(400, str(e))


@api.post("/api/runs/{rid}/set-check")
async def run_set_check(rid: str):
    """Compare all pictures of a listing with each other (Claude, about $0.12)."""
    _run_or_404(rid)
    if not picreview.available():
        raise HTTPException(400, "The set check needs Claude: run `ant auth login` or set ANTHROPIC_API_KEY, then restart.")
    try:
        return await asyncio.to_thread(recipes.check_set, rid)
    except (RuntimeError, ValueError) as e:
        raise HTTPException(400, str(e))


@api.post("/api/runs/{rid}/scenes/{key}/review")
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


@api.get("/api/scenes")
async def list_scenes(product: str | None = None, card: str | None = None, name: str | None = None):
    """Pictures to reuse as ad backgrounds; given the ad's product, each says whether it shows that product."""
    return recipes.recent_scenes(product=product, card=card, name=name)


class VideoReq(BaseModel):
    formats: list[str] = Field(default_factory=lambda: ["16:9", "1:1"])
    music: bool = True


@api.post("/api/runs/{rid}/video")
async def run_video(rid: str, req: VideoReq):
    _run_or_404(rid)
    try:
        return await recipes.make_video(rid, req.formats, req.music)
    except ValueError as e:
        raise HTTPException(400, str(e))


@api.get("/api/runs/{rid}/video/quote")
def run_video_quote(rid: str):
    run = _run_or_404(rid)
    order, durs, opener = recipes.video_plan(run)
    secs = listing.video_seconds(durs, opener)
    music = pick("music", "auto").estimate("music", {"duration": round(secs + 1)}, {}).credits
    return {"seconds": round(secs, 1), "credits": music, "usd": round(music * RUNWAY["usd_per_credit"], 2)}


@api.post("/api/runs/{rid}/order")
def run_order(rid: str, req: OrderReq):
    _run_or_404(rid)
    try:
        return recipes.reorder(rid, req.order)
    except ValueError as e:
        raise HTTPException(400, str(e))


@api.get("/api/runs/{rid}/zip")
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
                keep = (".txt", ".png", ".mp4", ".mov", ".webm", ".mp3", ".wav", ".m4a")
                z.write(src, recipes.batch_file(o) if run.get("recipe") == "ad_batch" and o["slot"].startswith("ad_")
                        else f"{n:02d}_{o['slot']}{src.suffix if src.suffix in keep else '.jpg'}")
        if run.get("recipe") == "ad_batch":
            z.writestr("ads.csv", recipes.ad_batch_manifest(run))
        # the sign-off record travels with the files, and a set not yet approved says so in its name (the ZIP was the
        # same at any stage, 2026-12-11)
        ap = approvals.view(run)
        z.writestr("sign-off.txt", approvals.record_text(run, ap))
    buf.seek(0)
    name, plain = zip_name(run, ap["stage"] == "approved")
    # a project code in Korean broke the download (the header takes Latin-1 only): ASCII name plus the real one
    from urllib.parse import quote
    return StreamingResponse(buf, media_type="application/zip",
                             headers={"Content-Disposition": f'attachment; filename="{plain}.zip"; '
                                                             f"filename*=UTF-8''{quote(name)}.zip"})


ZIP_KIND = {"amazon_listing": "listing", "amazon_aplus": "aplus", "social_ads": "social-ads", "ad_batch": "ad-batch",
            "storyboard_film": "storyboard"}


def zip_name(run: dict, approved: bool) -> tuple[str, str]:
    """'<project>_<product>_<template>_<end of the run id>', DRAFT_ first until the client approves: every download was
    'listing_run_ab12cd.zip', so a folder of them could not be told apart (2026-12-12). Returns the real name and
    an ASCII one for old browsers (the product's English name when it is written in Korean)."""
    f = run.get("fields") or {}
    product = re.sub(r"^(a|an|the)\s+", "", (f.get("product_name") or "").strip(), flags=re.I)
    kind = ZIP_KIND.get(run.get("recipe"), (run.get("recipe") or "set").replace("_", "-"))
    tidy = lambda x: re.sub(r"[\s_/\\:*?\"<>|]+", "-", x).strip("-.")[:40]
    parts = [tidy(run.get("project_code") or ""), tidy(product), kind, (run.get("id") or "")[-4:]]
    name = ("" if approved else "DRAFT_") + "_".join(x for x in parts if x)
    english = products.english_name(product) if re.search(r"[^\x00-\x7f]", product) else product
    ascii_parts = [re.sub(r"[^A-Za-z0-9.-]", "-", tidy(x)).strip("-") for x in (run.get("project_code") or "", english)]
    plain = ("" if approved else "DRAFT_") + "_".join(x for x in ascii_parts + [kind, parts[-1]] if x)
    return name, plain
