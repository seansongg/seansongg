"""Brand kits and product cards."""
import json
import threading
import uuid
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from .. import assets, audit, auth, erase, listing, logo, products, store
from .. import review as picreview
from ..config import BRAND, DATA

api = APIRouter()


class BrandReq(BaseModel):
    name: str | None = Field(None, max_length=60)
    tagline: str | None = Field(None, max_length=80)
    primary: str | None = Field(None, pattern="^#[0-9a-fA-F]{6}$")
    accent: str | None = Field(None, pattern="^#[0-9a-fA-F]{6}$")
    end_card_text: str | None = Field(None, max_length=80)
    disclosure_text: str | None = Field(None, max_length=40)
    listing_paper: str | None = Field(None, pattern="^#[0-9a-fA-F]{6}$")
    listing_ink: str | None = Field(None, pattern="^#[0-9a-fA-F]{6}$")
    listing_text: str | None = Field(None, pattern="^(phone|quiet)$")   # how bold listing images' text is
    font_display: str | None = None    # asset id of a .ttf/.otf; "" = bundled
    font_text: str | None = None
    people_gender: str | None = Field(None, pattern="^(any|men|women|mixed)$")
    people_age: str | None = Field(None, pattern="^(any|20s|30s-40s|50\\+)$")
    people_style: str | None = Field(None, pattern="^(|refined|casual|sporty|rugged|minimal)$")
    people_notes: str | None = Field(None, max_length=300)
    scene_look: str | None = Field(None, max_length=600)
    pronunciations: str | None = Field(None, max_length=2000)   # "Thorne & Vale = Thorn and Vale", one per line
    auto_review: bool | None = None   # check every new picture with Claude before it is used (costs a few cents each)
    auto_retry: bool | None = None    # when a new picture fails that check, make it once more (one more picture's credits)
    logo: str | None = None           # asset id; "" removes it
    # the brand guide every ad is checked against (all optional)
    guide_colors: str | None = Field(None, max_length=300)     # "#1f2123 #f6f6f4 #c9a24b"
    guide_banned: str | None = Field(None, max_length=1000)    # words never to use, one per line or comma
    guide_required: str | None = Field(None, max_length=80)    # a line every ad must carry
    guide_logo_min: float | None = Field(None, ge=0, le=50)    # % of the ad's width
    guide_logo_clear: float | None = Field(None, ge=0, le=50)  # % of the ad's width around the logo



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


@api.get("/api/brand")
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


@api.put("/api/brand")
def put_brand(req: BrandReq, request: Request):
    # brand rules and the AI label are an art director's: any maker could change them (2026-12-12)
    auth.require(request, "ad")
    cur = json.loads(BRAND_FILE.read_text()) if BRAND_FILE.exists() else {}
    upd = req.model_dump(exclude_none=True)
    if "disclosure_text" in upd:
        if not upd["disclosure_text"].strip():
            raise HTTPException(400, "The AI label can be changed but not left empty: Korea's AI Basic Act expects it on realistic AI pictures.")
        if upd["disclosure_text"].strip() != (cur.get("disclosure_text") or "AI-generated"):
            audit.log("AI label", f"AI label: “{cur.get('disclosure_text') or 'AI-generated'}” → “{upd['disclosure_text'].strip()}”", audit.who_of(request))
    if upd.get("logo"):
        if assets.get(upd["logo"])["kind"] != "image":
            raise HTTPException(400, "The logo must be an image (PNG with transparency works best).")
    elif "logo" in upd:
        upd["logo"] = None
    for k in ("font_display", "font_text"):
        if upd.get(k) and assets.get(upd[k])["kind"] != "font":
            raise HTTPException(400, "Fonts must be .ttf or .otf files.")
    BRAND_FILE.write_text(json.dumps({**cur, **upd}))
    changed = sorted(k for k in upd if k != "disclosure_text" and upd[k] != cur.get(k))
    if changed:
        audit.log("brand kit", f"Brand kit “{cur.get('name') or 'in use'}” changed: {', '.join(changed)[:200]}", audit.who_of(request))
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


@api.get("/api/brands")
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


@api.post("/api/brands")
def new_kit(req: KitReq, request: Request):
    """A new client brand kit, in use from now on. People and look start from the kit in use."""
    auth.require(request, "ad")
    audit.log("brand kit", f"New brand kit “{req.name.strip()}”", audit.who_of(request))
    cur = _kit_data()
    keep = {k: v for k, v in cur.items() if k.startswith("people_") or k in ("scene_look", "auto_review", "auto_retry")}
    kid = "bk_" + uuid.uuid4().hex[:10]
    with _kits_lock:
        d = _kits()
        d["kits"][kid] = {**keep, "name": req.name.strip()}
        KITS_FILE.write_text(json.dumps(d))
    _use_kit(kid)
    return _kit_list()


@api.post("/api/brands/{kit}/use")
def use_kit(kit: str, request: Request):
    auth.require(request, "ad")
    _use_kit(kit)
    audit.log("brand kit", f"Brand kit in use: {kit}", audit.who_of(request))
    return _kit_list()


@api.delete("/api/brands/{kit}")
def delete_kit(kit: str, request: Request):
    """Remove a kit that isn't in use (runs made with it keep their outputs; later steps use the kit in use)."""
    auth.require(request, "ad")
    with _kits_lock:
        d = _kits()
        if kit == d["active"]:
            raise HTTPException(400, "Switch to another brand before removing this one.")
        if d["kits"].pop(kit, None) is None:
            raise HTTPException(404, "No such brand kit.")
        KITS_FILE.write_text(json.dumps(d))
    audit.log("brand kit", f"Brand kit removed: {kit}", audit.who_of(request))
    return _kit_list()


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


@api.get("/api/products")
async def list_products():
    return products.all_cards()


@api.post("/api/products")
async def save_product(req: ProductReq, request: Request):
    try:
        out = products.save(req.model_dump())
    except ValueError as e:
        raise HTTPException(400, str(e))
    audit.log("product card", f"Product card saved: {req.name}", audit.who_of(request))
    return out


@api.delete("/api/products/{pid}")
async def delete_product(pid: str, request: Request):
    auth.require(request, "ad")
    products.delete(pid)
    audit.log("product card", f"Product card removed: {pid}", audit.who_of(request))
    return {"ok": True}



# ---------- the real logo: taken from a close-up of the product, laid onto pictures (free, local) ----------
class LogoReq(BaseModel):
    asset: str                                   # a sharp close-up of the real logo
    box: list[float] = Field(min_length=4, max_length=4)
    width_mm: float | None = Field(None, gt=0, le=2000)
    style: str = Field("auto", pattern="^(auto|dark|light)$")


@api.post("/api/products/{pid}/logo")
def set_logo(pid: str, req: LogoReq, request: Request):
    """The logo's letters from a close-up of the real product, kept on its card."""
    card = products.get(pid)
    if not card:
        raise HTTPException(404, "No such product card.")
    a = assets.get(req.asset)
    if a["kind"] != "image":
        raise HTTPException(400, "Use a photo of the logo.")
    try:
        got = logo.extract(Path(a["path"]), tuple(req.box), req.style)
    except ValueError as e:
        raise HTTPException(400, str(e))
    m = assets.register(got["mask"], origin=f"logo:{pid}")
    pat = assets.register(got["pattern"], origin=f"logo:{pid}")
    card["logo"] = {"mask": m["id"], "style": got["style"], "ratio": got["ratio"], "aspect": got["aspect"],
                    "width_mm": req.width_mm, "from": a["id"], "box": req.box,
                    "pattern": pat["id"], "pattern_per_logo": got["pattern_per_logo"]}
    out = products.save(card)
    audit.log("product card", f"Logo set on “{card['name']}” from a close-up", audit.who_of(request))
    return {**out, "logo_url": m["url"]}


@api.delete("/api/products/{pid}/logo")
def remove_logo(pid: str, request: Request):
    card = products.get(pid)
    if not card:
        raise HTTPException(404, "No such product card.")
    card["logo"] = None
    return products.save(card)


class EraseReq(BaseModel):
    asset: str
    box: list[float] = Field(min_length=4, max_length=4)        # shares x0, y0, x1, y1
    whole: bool = False                                         # redraw everything in the box, not just what stands out
    project_code: str = ""


@api.post("/api/erase")
def erase_thing(req: EraseReq):
    """Remove something from a picture (and its shadow), filled along the edge beside it: a new picture in the
    library. Free, on this computer."""
    a = assets.get(req.asset)
    if a["kind"] != "image":
        raise HTTPException(400, "Only pictures can have something removed.")
    job = store.create_job(task_type="erase", provider="local", model="studio",
                           params={"prompt": "Removed from the picture" + (" (box redrawn)" if req.whole else ""),
                                   "source_asset": a["id"], "box": req.box, "whole": req.whole},
                           inputs={}, est_seconds=0, est_credits=0, est_usd=0, project_code=req.project_code)
    try:
        out, info = erase.erase(Path(a["path"]), tuple(req.box), whole=req.whole)
    except ValueError as e:
        store.update_job(job["id"], status="failed", error=str(e)[:300])
        raise HTTPException(400, str(e)) from e
    except Exception as e:  # noqa: BLE001 - any failure ends the job
        store.update_job(job["id"], status="failed", error=str(e)[:300])
        raise HTTPException(400, "That couldn't be removed from this picture.") from e
    notes = []
    if info["outside_box"] > info["pixels"] * 0.05:
        notes.append("Its shadow beside it was removed too.")
    if info["how"] == "along" and not req.whole:
        notes.append("Filled along the edge beside it. If that edge still looks broken, mark the whole stretch and "
                     "choose to redraw everything in the box.")
    res = assets.register(out, origin=a["id"])
    store.update_job(job["id"], status="succeeded", progress=1, output_path=res["file"],
                     inputs=json.dumps({"result_asset": res, "source_asset": a["id"], "source_url": a["url"], "notes": notes,
                                        "erase": info}))
    return store.get_job(job["id"])


def _material_of(card: dict) -> str | None:
    """The card's material pattern; a logo set before patterns were kept gets it now, from the same close-up."""
    lg = card["logo"]
    if lg.get("pattern") or not (lg.get("from") and lg.get("box")):
        return lg.get("pattern")
    try:
        got = logo.extract(Path(assets.get(lg["from"])["path"]), tuple(lg["box"]), lg.get("style") or "auto")
        lg["pattern"] = assets.register(got["pattern"], origin=f"logo:{card['id']}")["id"]
        lg["pattern_per_logo"] = got["pattern_per_logo"]
        products.save(card)
    except Exception:  # noqa: BLE001 - the close-up is gone or unreadable: the logo still lays, without the material
        return None
    return lg["pattern"]


class LayReq(BaseModel):
    asset: str
    product: str
    quad: list[list[float]] = Field(min_length=4, max_length=4)    # front-left, front-right, back-right, back-left
    face: str = Field("top", pattern="^(top|front|side)$")       # top: the logo's surface; front, side: material only
    project_code: str = ""


class FitReq(BaseModel):
    asset: str
    product: str
    quad: list[list[float]] = Field(min_length=4, max_length=4)    # as marked: front-left, front-right, back-right, back-left
    below: list[list[float]] = Field(min_length=2, max_length=2)   # two points on the lower edge of the face under the front edge


@api.post("/api/logo-fit")
def fit_logo_surface(req: FitReq):
    """The corners of a surface the picture cuts off, worked out from the card's size: the edges that show are kept, the
    product's height is the ruler, and the corners nobody can see follow. Nothing is made or spent."""
    import re
    from PIL import Image
    card = products.get(req.product)
    if not card:
        raise HTTPException(400, "Choose the product first.")
    a = assets.get(req.asset)
    if a["kind"] != "image":
        raise HTTPException(400, "The logo goes on a picture.")
    nums = sorted((float(x) for x in re.findall(r"\d+(?:\.\d+)?", card.get("size") or "")[:3]), reverse=True)
    if len(nums) < 3 or min(nums) <= 0:
        raise HTTPException(400, "Add the product's three sizes to its card (for example 19 x 12 x 7 cm): the fit uses them.")
    pts = req.quad + req.below
    if any(len(p) != 2 or not all(-3 <= v <= 4 for v in p) for p in pts):
        raise HTTPException(400, "Mark the four corners of the surface the logo sits on.")
    with Image.open(a["path"]) as im:
        W, H = im.size
    got = logo.fit_surface(req.quad, W, H, nums[0] / nums[1], req.below, nums[2] / nums[1])
    if not got or any(not all(-3 <= v <= 4 for v in p) for p in got["quad"]):
        raise HTTPException(400, "Too little of the surface shows to work out the rest: line the outline up with at least two "
                                 "of its edges in the picture first.")
    return {**got, "size": card.get("size")}


@api.post("/api/logo-lay")
def lay_logo(req: LayReq):
    """The card's real logo laid onto the product in a picture, as a new picture in the library. Free."""
    card = products.get(req.product)
    if not card or not card.get("logo"):
        raise HTTPException(400, "Set the logo on the product card first (from a close-up photo).")
    a = assets.get(req.asset)
    if a["kind"] != "image":
        raise HTTPException(400, "The logo goes on a picture.")
    # corners may lie outside the picture: a surface cut off by the frame is marked where its corners would be
    if any(len(p) != 2 or not all(-3 <= v <= 4 for v in p) for p in req.quad):
        raise HTTPException(400, "Mark the four corners of the surface the logo sits on.")
    bare = req.face != "top"
    pat = _material_of(card)
    if bare and not pat:
        raise HTTPException(400, "Set the logo on the product card again: its close-up also gives the material's pattern.")
    job = store.create_job(task_type="logo_lay", provider="local", model="studio",
                           params={"prompt": f"{'Real material laid on a face of' if bare else 'Real logo laid on'}: {card['name']}",
                                   "source_asset": a["id"], "product": card["id"], "quad": req.quad, "face": req.face},
                           inputs={}, est_seconds=0, est_credits=0, est_usd=0, project_code=req.project_code)
    notes: list = []
    try:
        if bare:
            out = logo.material(Path(a["path"]), req.quad, card["logo"], Path(assets.get(card["logo"]["mask"])["path"]),
                                Path(assets.get(pat)["path"]), card.get("size", ""), req.face, notes=notes)
        else:
            out = logo.lay(Path(a["path"]), req.quad, card["logo"], Path(assets.get(card["logo"]["mask"])["path"]),
                           card.get("size", ""),
                           pattern=Path(assets.get(pat)["path"]) if pat else None, notes=notes)
    except ValueError as e:
        store.update_job(job["id"], status="failed", error=str(e)[:300])
        raise HTTPException(400, str(e)) from e
    except Exception as e:  # noqa: BLE001 - any failure ends the job
        store.update_job(job["id"], status="failed", error=str(e)[:300])
        raise HTTPException(400, "The logo could not be laid on this picture.") from e
    res = assets.register(out, origin=a["id"])
    store.update_job(job["id"], status="succeeded", progress=1, output_path=res["file"],
                     inputs=json.dumps({"result_asset": res, "source_asset": a["id"], "source_url": a["url"], "notes": notes}))
    return store.get_job(job["id"])
