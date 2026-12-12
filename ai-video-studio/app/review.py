"""Picture review: every new picture is checked against the lessons and the product card before it
is used, so a picture with a known mistake never replaces a good one on its own.

With Claude available (ANTHROPIC_API_KEY, or `ant auth login` on this computer) the check is automatic:
Claude looks at the new picture next to the product photo and the part close-ups and answers each
check. Without it the same checks are shown as a checklist for a person.

Each review costs a few cents of Claude usage (shown before it runs). Results are kept per picture.
"""
import base64
import io
import json
import os
import threading
from pathlib import Path

from PIL import Image

from . import assets, lessons
from . import egress
from .config import DATA

PATH = DATA / "reviews.json"
MODEL = os.getenv("STUDIO_REVIEW_MODEL", "claude-opus-5-5")
USD_PER_REVIEW = 0.08   # ~4 images at 1024 px + checks, Opus 5.5 at $4 / $20 per MTok, high effort (estimate)
_lock = threading.Lock()


def available() -> bool:
    if os.getenv("STUDIO_REVIEW", "") == "off" or not egress.claude_allowed():   # off in the studio's rules: as if not set up
        return False
    if os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN"):
        return True
    return (Path.home() / ".config" / "anthropic").exists()   # `ant auth login` profile


def _load() -> dict:
    try:
        return json.loads(PATH.read_text())
    except (FileNotFoundError, ValueError):
        return {}


def get(asset_id: str) -> dict | None:
    return _load().get(asset_id)


def _store(asset_id: str, result: dict) -> dict:
    with _lock:
        d = _load()
        d[asset_id] = result
        PATH.write_text(json.dumps(d, indent=1, ensure_ascii=False))
    return result


def mark(asset_id: str, ok: bool, note: str, by: str = "person") -> dict:
    """A person's verdict (e.g. from Report a problem) overrides the automatic one."""
    r = get(asset_id) or {"checks": []}
    r.update({"verdict": "pass" if ok else "fail", "by": by, "summary": note[:300]})
    return _store(asset_id, r)


def _img_block(path: str, side: int = 1024) -> dict:
    egress.attach(path)
    im = Image.open(path).convert("RGB")
    im.thumbnail((side, side))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=88)
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                        "data": base64.standard_b64encode(buf.getvalue()).decode()}}


SCHEMA = {
    "type": "object",
    "properties": {
        "checks": {"type": "array", "items": {
            "type": "object",
            "properties": {"id": {"type": "string"}, "ok": {"type": "boolean"}, "note": {"type": "string"}},
            "required": ["id", "ok", "note"], "additionalProperties": False}},
        "summary": {"type": "string"},
    },
    "required": ["checks", "summary"],
    "additionalProperties": False,
}


def review(asset_id: str, product_photo: str | None, card: dict | None, product_id: str | None,
           what: str = "", person_ref: str | None = None, video: bool = False) -> dict:
    """Run the automatic review (Claude) on one picture. Raises RuntimeError when it can't."""
    import anthropic   # only needed when reviews are on

    qs = lessons.checks(product_id, card, person_ref=bool(person_ref and person_ref != asset_id), video=video)
    content = [{"type": "text", "text": "PICTURE TO CHECK:"}, _img_block(assets.get(asset_id)["path"])]
    if person_ref and person_ref != asset_id:
        content += [{"type": "text", "text": "PERSON REFERENCE (the same person and setting must appear):"},
                    _img_block(assets.get(person_ref)["path"], 768)]
    if product_photo:
        content += [{"type": "text", "text": "REAL PRODUCT PHOTO (ground truth):"}, _img_block(assets.get(product_photo)["path"], 768)]
    for p in (card or {}).get("photos", [])[:3]:
        content += [{"type": "text", "text": f"REAL PART CLOSE-UP ({p['part']}):"}, _img_block(assets.get(p["asset"])["path"], 512)]
    facts = "; ".join((card or {}).get("facts") or []) or "none given"
    content.append({"type": "text", "text": (
        f"You are the quality reviewer for product marketing pictures. The picture was generated to show: {what or 'the product in use'}. "
        f"Product facts: {facts}. Compare the picture with the real photos above. Be strict: a buyer who receives the real "
        "product must not feel misled, and nothing may be physically impossible. Look closely at small hardware and edges. "
        "Answer every check below with ok true or false and one short concrete note (what and where). Checks:\n"
        + "\n".join(f"- {q['id']}: {q['question']}" for q in qs)
        + "\nThen give a one-sentence summary of the most important problem, or 'No problems found.'")})
    # base_url is set explicitly so a host's ANTHROPIC_BASE_URL meant for something else is never used
    client = egress.claude("picture check", usd=USD_PER_REVIEW)
    try:
        resp = client.beta.messages.create(
            model=MODEL, max_tokens=16000,
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",
            output_config={"effort": "high", "format": {"type": "json_schema", "schema": SCHEMA}},
            messages=[{"role": "user", "content": content}],
        )
    except anthropic.APIError as e:
        raise RuntimeError(f"Review failed: {e}") from e
    if resp.stop_reason == "refusal":
        raise RuntimeError("The reviewer declined to check this picture.")
    text = next((b.text for b in resp.content if b.type == "text"), "")
    data = json.loads(text)
    titles = {q["id"]: q["title"] for q in qs}
    checks = [{**c, "title": titles.get(c["id"], c["id"])} for c in data.get("checks", [])]
    failed = [c for c in checks if not c["ok"]]
    return _store(asset_id, {"verdict": "fail" if failed else "pass", "by": "claude", "model": resp.model,
                             "checks": checks, "summary": data.get("summary", "")})


SET_THINGS = ["person (skin tone, build)", "watch", "sleeves or bare arms", "table or surface", "room and light",
              "product colour, lining colour and hardware"]
USD_PER_SET = 0.12   # 5-6 pictures at 768 px in one call (estimate)
SET_SCHEMA = {
    "type": "object",
    "properties": {
        "pictures": {"type": "array", "items": {
            "type": "object",
            "properties": {"label": {"type": "string"}, "same": {"type": "boolean"},
                           "differences": {"type": "array", "items": {"type": "string"}}},
            "required": ["label", "same", "differences"], "additionalProperties": False}},
        "summary": {"type": "string"},
    },
    "required": ["pictures", "summary"],
    "additionalProperties": False,
}


def compare_set(items: list[tuple[str, str, str]], person_ref: str | None, card: dict | None) -> dict:
    """Compare the pictures of one set with each other (and with the person reference): do they look like
    one shoot? items: (label, asset_id, what it shows). Returns {pictures: [{label, same, differences}], summary}."""
    import anthropic

    content = []
    if person_ref:
        content += [{"type": "text", "text": "PERSON AND SETTING REFERENCE (the set should match this):"}, _img_block(assets.get(person_ref)["path"], 768)]
    for label, aid, what in items:
        content += [{"type": "text", "text": f"PICTURE {label} ({what}):"}, _img_block(assets.get(aid)["path"], 768)]
    facts = "; ".join((card or {}).get("facts") or []) or "none given"
    content.append({"type": "text", "text": (
        "These pictures are one product listing and must look like one photo shoot of the same person with the same "
        f"product. Product facts: {facts}. For every picture, compare: " + ", ".join(SET_THINGS) + ". "
        "A step that clearly happens somewhere else (outdoors, at a car) may have a different room, table and light, "
        "but the person, watch, clothing and product must still match. For each picture give same true or false and "
        "short concrete differences (what differs and from which picture). Then one sentence on what to fix first, "
        "or 'The set is consistent.'")})
    client = egress.claude("set check", usd=USD_PER_SET)
    try:
        resp = client.beta.messages.create(
            model=MODEL, max_tokens=16000,
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",
            output_config={"effort": "high", "format": {"type": "json_schema", "schema": SET_SCHEMA}},
            messages=[{"role": "user", "content": content}],
        )
    except anthropic.APIError as e:
        raise RuntimeError(f"Set check failed: {e}") from e
    if resp.stop_reason == "refusal":
        raise RuntimeError("The reviewer declined to check this set.")
    data = json.loads(next((b.text for b in resp.content if b.type == "text"), "{}"))
    labels = [x[0] for x in items]
    pics = [p for p in data.get("pictures", []) if p.get("label") in labels]
    return {"pictures": pics, "summary": data.get("summary", ""), "model": resp.model, "by": "claude"}


def checklist(product_id: str | None, card: dict | None) -> list[dict]:
    """The same checks, for a person to go through when automatic review is off."""
    return lessons.checks(product_id, card)


BOXES = DATA / "boxes.json"


def marked_box(asset_id: str | None) -> tuple | None:
    """The product's box a person marked on this picture (fractions x0, y0, x1, y1), if any."""
    if not asset_id:
        return None
    try:
        b = json.loads(BOXES.read_text()).get(asset_id)
    except (FileNotFoundError, ValueError):
        return None
    return tuple(b) if b else None


BOX_BY = DATA / "boxes_by.json"


def box_source(asset_id: str | None) -> str | None:
    """Who marked the product: 'person', 'auto-local' or 'auto-claude' (None when unmarked)."""
    if not asset_id or not marked_box(asset_id):
        return None
    try:
        return json.loads(BOX_BY.read_text()).get(asset_id, "person")
    except (FileNotFoundError, ValueError):
        return "person"


def mark_box(asset_id: str, box: list[float] | None, by: str = "person") -> tuple | None:
    """Save (or clear) where the product is in a picture. A person's mark beats any automatic one."""
    if by != "person" and box_source(asset_id) == "person":
        return marked_box(asset_id)
    if box is not None:
        x0, y0, x1, y1 = (min(1.0, max(0.0, float(v))) for v in box)
        x0, x1 = sorted((x0, x1))
        y0, y1 = sorted((y0, y1))
        if (x1 - x0) * (y1 - y0) < 0.01:
            raise ValueError("Draw a box around the whole product.")
        box = [round(v, 4) for v in (x0, y0, x1, y1)]
    with _lock:
        try:
            d = json.loads(BOXES.read_text())
        except (FileNotFoundError, ValueError):
            d = {}
        if box is None:
            d.pop(asset_id, None)
        else:
            d[asset_id] = box
        BOXES.write_text(json.dumps(d, indent=1))
        try:
            src = json.loads(BOX_BY.read_text())
        except (FileNotFoundError, ValueError):
            src = {}
        src[asset_id] = by
        BOX_BY.write_text(json.dumps(src, indent=1))
    return tuple(box) if box else None


BOX_SCHEMA = {
    "type": "object",
    "properties": {"found": {"type": "boolean"}, "x0": {"type": "integer"}, "y0": {"type": "integer"},
                   "x1": {"type": "integer"}, "y1": {"type": "integer"}},
    "required": ["found", "x0", "y0", "x1", "y1"],
    "additionalProperties": False,
}
USD_PER_LOCATE = 0.02


def locate(scene: Path, product_photo: Path, name: str) -> tuple[float, float, float, float] | None:
    """The product's bounding box in a scene, as fractions (x0, y0, x1, y1), from Claude. Cached per file.
    None when Claude isn't set up or the product isn't found; layouts then never crop the photo."""
    if not available():
        return None
    key = f"box:{scene.name}:{int(scene.stat().st_mtime)}"
    hit = _load().get(key)
    if hit is not None:
        return tuple(hit["box"]) if hit.get("box") else None
    import anthropic

    egress.attach(scene)        # the scene may show a person: the face rule and the log must see it (2026-12-11)
    im = Image.open(scene).convert("RGB")
    im.thumbnail((1024, 1024))                       # small enough that Claude does not resize it
    W, H = im.size
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=88)
    scene_block = {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                               "data": base64.standard_b64encode(buf.getvalue()).decode()}}
    content = [{"type": "text", "text": "SCENE:"}, scene_block,
               {"type": "text", "text": "THE PRODUCT (reference photo):"}, _img_block(str(product_photo), 512),
               {"type": "text", "text": (
                   f"Find {name} (the product in the reference photo) in the SCENE, which is {W} x {H} pixels. "
                   "Give the tightest box around the whole product, including an open lid or any part held by a hand, "
                   "as absolute pixel coordinates in the SCENE: x0, y0 (top left) and x1, y1 (bottom right). "
                   "If it is not in the scene, set found to false.")}]
    try:
        client = egress.claude("find the product in a scene", usd=USD_PER_LOCATE)
    except egress.Blocked:                           # a face that may not leave: the photo is shown whole, never cropped
        return None
    try:
        resp = client.beta.messages.create(
            model=MODEL, max_tokens=4000,
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",
            output_config={"effort": "medium", "format": {"type": "json_schema", "schema": BOX_SCHEMA}},
            messages=[{"role": "user", "content": content}],
        )
    except anthropic.APIError:
        return None
    if resp.stop_reason == "refusal":
        return None
    d = json.loads(next((b.text for b in resp.content if b.type == "text"), "{}"))
    box = None
    if d.get("found"):
        x0, x1 = sorted((min(max(d["x0"], 0), W), min(max(d["x1"], 0), W)))
        y0, y1 = sorted((min(max(d["y0"], 0), H), min(max(d["y1"], 0), H)))
        if (x1 - x0) * (y1 - y0) > 0.01 * W * H:
            box = (x0 / W, y0 / H, x1 / W, y1 / H)
    with _lock:
        all_ = _load()
        all_[key] = {"box": box}
        PATH.write_text(json.dumps(all_, indent=1, ensure_ascii=False))
    return box
