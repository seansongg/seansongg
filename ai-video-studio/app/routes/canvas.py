"""Canvas: nodes that run studio actions."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .. import canvas, mixing, store
from .. import review as picreview
from .generate import photo_edit_job, generate, images, TalkingReq, talking_job
from .runs import RunReq, template_run
from .models import GenReq, ImageRef, ImageReq, AudioReq
from .audio import make_audio
from .jobs import _video_of, upscale_asset

api = APIRouter()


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


@api.get("/api/canvases")
def list_canvases():
    return canvas.all_canvases()


@api.post("/api/canvases")
def new_canvas(req: CanvasNew):
    return canvas.create(req.name)


@api.get("/api/canvases/{cid}")
def get_canvas(cid: str):
    return canvas.live(_canvas(cid))


@api.put("/api/canvases/{cid}")
def save_canvas(cid: str, req: CanvasSave):
    _canvas(cid)
    try:
        return canvas.live(canvas.save(cid, req.doc, req.rev))
    except ValueError as e:
        raise HTTPException(409, str(e)) from e


@api.delete("/api/canvases/{cid}")
def delete_canvas(cid: str):
    _canvas(cid)
    canvas.delete(cid)
    return {"ok": True}


@api.post("/api/canvases/{cid}/nodes/{nid}/run")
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
