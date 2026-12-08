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
from .config import DATA

PATH = DATA / "reviews.json"
MODEL = os.getenv("STUDIO_REVIEW_MODEL", "claude-opus-5-5")
USD_PER_REVIEW = 0.08   # ~4 images at 1024 px + checks, Opus 5.5 at $4 / $20 per MTok, high effort (estimate)
_lock = threading.Lock()


def available() -> bool:
    if os.getenv("STUDIO_REVIEW", "") == "off":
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
           what: str = "") -> dict:
    """Run the automatic review (Claude) on one picture. Raises RuntimeError when it can't."""
    import anthropic   # only needed when reviews are on

    qs = lessons.checks(product_id, card)
    content = [{"type": "text", "text": "PICTURE TO CHECK:"}, _img_block(assets.get(asset_id)["path"])]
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
    client = anthropic.Anthropic(base_url=os.getenv("STUDIO_ANTHROPIC_BASE_URL", "https://api.anthropic.com"))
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


def checklist(product_id: str | None, card: dict | None) -> list[dict]:
    """The same checks, for a person to go through when automatic review is off."""
    return lessons.checks(product_id, card)
