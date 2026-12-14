"""A whole video watched by an outside model before it goes out (OpenAI GPT-6.3 Astra, the video_read tool).

The studio's own motion check finds glitches inside one clip, and the frame check looks at a sheet of stills. Neither
sees a film as a viewer does: two films went out with a latch near black in one shot and bright in the next, a stitch
line on a seamless box and a logo that read as a smudge, all found by a second reviewer on a phone (2026-12-13). A
model that watches the whole file, shot after shot, is asked exactly those questions.

The video leaves this computer for OpenAI, so it is off until an admin turns it on under Data sent out, it needs
OPENAI_API_KEY, every request is logged, and the uploaded file is deleted again once it has been read. The price is
not known beforehand: OpenAI bills the frames and sound the model chooses to read at its input rate and publishes no
figure per second of video, so the result carries what the call really cost.
"""
import json
import os
import re
from pathlib import Path

import httpx

from . import egress, lessons

MODEL = os.getenv("STUDIO_FILM_REVIEW_MODEL", "gpt-6.3-astra")
BASE = os.getenv("STUDIO_OPENAI_BASE_URL", "https://api.openai.com/v1")
USD_PER_MTOK = {"in": 8.0, "out": 40.0}     # OpenAI's published standard rates for gpt-6.3-astra (read 2026-12-13)
MAX_BYTES = 512 * 1024 * 1024               # the Files API's limit for one file
TIMEOUT = 600.0

FILM_CHECKS = [
    ("same", "The product changes between shots",
     "Is every part of the product (its hardware, logo, edges, colour, material) the same in every shot? Name each shot "
     "where a part looks different from the other shots (for example a latch that is bright in one and near black in "
     "another)."),
    ("letters", "Lettering that doesn't read",
     "Is every piece of lettering on the product either clearly readable or not there at all? Report any that reads "
     "as a smudge, a stain or a broken line."),
    ("seams", "A seam, stitch or line the product doesn't have",
     "Does any shot show stitching, a seam, a screw, a plate or a line on the product that the product facts say it "
     "does not have?"),
    ("edges", "Something at the edge of the frame",
     "Does any shot show a band, a strip or a patch along an edge of the frame that does not belong to the scene?"),
]


def _key() -> str:
    """The key from OPENAI_API_KEY, or a placeholder when OPENAI_KEY_FROM_PROXY=1: a network proxy then puts the real
    key on the request (as in a Claude Code cloud environment), so the key never sits on this computer."""
    return os.getenv("OPENAI_API_KEY") or ("from-proxy" if os.getenv("OPENAI_KEY_FROM_PROXY") == "1" else "")


def available() -> tuple[bool, str]:
    if not _key():
        return False, "Needs an OpenAI key on this computer (OPENAI_API_KEY)."
    if not egress.policy().get("openai"):
        return False, "OpenAI is turned off in the studio's rules. An admin can turn it on under Data sent out."
    return True, ""


LANGS = {"en": "English", "ko": "Korean", "es": "Spanish"}


def question(card: dict | None, product_id: str | None = None, lengths: list | None = None, lang: str = "en") -> str:
    """What the watcher is asked: the product's own facts, the studio's lessons for video and the film-wide checks."""
    card = card or {}
    checks = [(q["id"], q["question"]) for q in lessons.checks(product_id, card or None, video=True)]
    checks += [(i, q) for i, _, q in FILM_CHECKS]
    cuts = ""
    if lengths:
        t, marks = 0.0, []
        for i, n in enumerate(lengths, 1):
            marks.append(f"shot {i}: {t:.1f}-{t + float(n):.1f} s")
            t += float(n)
        cuts = " The shots: " + "; ".join(marks) + "."
    facts = "; ".join(card.get("facts") or []) or "none given"
    avoid = "; ".join(card.get("avoid") or []) or "none given"
    return (
        "You are the last quality check on a product film before it is published. Watch the whole video, every shot, "
        "as a viewer would on a phone at full screen." + cuts +
        f" The product: {card.get('name') or 'the product shown'}"
        + (f", {card['size']}" if card.get("size") else "") +
        f". Product facts (ground truth): {facts}. It must never show: {avoid}. "
        "Be strict and concrete: a buyer who receives the real product must not feel misled. Report only what you can "
        "see; do not guess at what is off screen. Checks:\n"
        + "\n".join(f"- {i}: {q}" for i, q in checks) +
        "\nAnswer with JSON only, no other text: {\"findings\": [{\"check\": \"<check id>\", \"at\": <seconds into the "
        "video>, \"shot\": <shot number or null>, \"what\": \"<one short sentence: what is wrong and where in the "
        "frame>\"}], \"summary\": \"<the most important problem in one sentence, or 'No problems found.'>\"}"
        + (f" Write every 'what' and the summary in {LANGS[lang]}." if lang in LANGS and lang != "en" else ""))


def _client() -> httpx.Client:
    return httpx.Client(base_url=BASE, timeout=TIMEOUT, headers={"Authorization": f"Bearer {_key()}"})


def _text(data: dict) -> str:
    if isinstance(data.get("output_text"), str) and data["output_text"]:
        return data["output_text"]
    out = []
    for item in data.get("output") or []:
        for c in (item.get("content") or []) if isinstance(item, dict) else []:
            if isinstance(c, dict) and c.get("type") in ("output_text", "text") and c.get("text"):
                out.append(c["text"])
    return "\n".join(out)


def _parse(text: str) -> dict:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise RuntimeError("The watcher's answer could not be read.")
    try:
        d = json.loads(m.group(0))
    except json.JSONDecodeError as e:
        raise RuntimeError("The watcher's answer could not be read.") from e
    titles = {i: t for i, t, _ in FILM_CHECKS} | {x["id"]: x["title"] for x in lessons.checks(None, None, video=True)}
    found = []
    for f in d.get("findings") or []:
        if not isinstance(f, dict) or not str(f.get("what") or "").strip():
            continue
        try:
            at = max(0.0, float(f.get("at")))
        except (TypeError, ValueError):
            at = None
        shot = f.get("shot") if isinstance(f.get("shot"), int) else None
        cid = str(f.get("check") or "")[:40]
        found.append({"check": cid, "title": titles.get(cid, "Something to look at"), "at": at, "shot": shot,
                      "what": str(f["what"]).strip()[:300]})
    return {"findings": found[:40], "summary": str(d.get("summary") or "").strip()[:300]}


def review(video: Path, card: dict | None = None, product_id: str | None = None, lengths: list | None = None,
           lang: str = "en") -> dict:
    """Send one finished video to be watched and return what was found. Raises RuntimeError when it can't, and
    egress.Blocked when the studio's rules keep it in-house."""
    ok, why = available()
    video = Path(video)
    if not ok:
        if _key():
            egress.record("openai", "video check", blocked=True, note=why)
            raise egress.Blocked(why)
        raise RuntimeError(why)
    if not video.exists() or video.stat().st_size > MAX_BYTES:
        raise RuntimeError("This video is too large to send (512 MB at most).")
    described = egress.check_file(video, "openai")
    q = question(card, product_id, lengths, lang)
    egress.record("openai", "video check", [described], len(q))
    fid = None
    with _client() as c:
        try:
            with video.open("rb") as fh:
                up = c.post("/files", data={"purpose": "user_data"}, files={"file": (video.name, fh, "video/mp4")})
            if up.status_code >= 400:
                raise RuntimeError(f"The video could not be uploaded for checking ({up.status_code}).")
            fid = up.json()["id"]
            r = c.post("/responses", json={
                "model": MODEL, "store": False, "include": ["reasoning.encrypted_content"],
                "tools": [{"type": "video_read", "execution": "server"}],
                "input": [{"role": "user", "content": [
                    {"type": "input_video_reference", "execution": "server", "file_id": fid},
                    {"type": "input_text", "text": q}]}]})
            if r.status_code >= 400:
                raise RuntimeError(f"The video check failed ({r.status_code}): {r.text[:200]}")
            data = r.json()
        except httpx.HTTPError as e:
            raise RuntimeError(f"The video check could not reach OpenAI: {e}") from e
        finally:
            if fid:                                   # nothing of the film stays behind once it has been read
                try:
                    c.delete(f"/files/{fid}")
                except httpx.HTTPError:
                    pass
    got = _parse(_text(data))
    u = data.get("usage") or {}
    tin, tout = int(u.get("input_tokens") or 0), int(u.get("output_tokens") or 0)
    usd = round((tin * USD_PER_MTOK["in"] + tout * USD_PER_MTOK["out"]) / 1e6, 4) if (tin or tout) else None
    return {"verdict": "fail" if got["findings"] else "pass", "by": MODEL, **got,
            "tokens": {"in": tin, "out": tout}, "usd": usd}
