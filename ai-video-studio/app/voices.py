"""Voices designed for the studio: a narrator described in words (accent, age, tone), made once and kept.

The preset voices are names only, with no accent listed, so a British narrator can't be chosen from them. A
designed voice ("a refined British man in his late thirties, Received Pronunciation, calm") is made once
through Runway's Voices API (measured 50 credits, 2026-12-08: it reads a ~107 s preview) and then used like
any preset voice, at the normal speech price.
"""
import json
import re

from .config import DATA

FILE = DATA / "voices.json"
UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def all_() -> list[dict]:
    try:
        return json.loads(FILE.read_text())
    except (FileNotFoundError, ValueError):
        return []


def names() -> list[str]:
    return [v["name"] for v in all_() if v.get("status", "READY") == "READY"]


def add(name: str, vid: str, prompt: str, preview: str | None = None, status: str = "READY") -> dict:
    vs = [v for v in all_() if v["id"] != vid and v["name"] != name]
    v = {"name": name.strip()[:100], "id": vid, "prompt": prompt.strip(), "preview": preview, "status": status}
    vs.append(v)
    FILE.parent.mkdir(parents=True, exist_ok=True)
    FILE.write_text(json.dumps(vs, indent=1))
    return v


def update(vid: str, **kw) -> None:
    vs = all_()
    for v in vs:
        if v["id"] == vid:
            v.update(kw)
    FILE.write_text(json.dumps(vs, indent=1))


def body(voice: str | None) -> dict:
    """The `voice` field for text to speech: a designed voice by its name or id, otherwise a preset."""
    voice = (voice or "Maya").strip()
    for v in all_():
        if voice in (v["name"], v["id"]):
            return {"type": "custom", "id": v["id"]}
    if UUID.match(voice):
        return {"type": "custom", "id": voice}
    return {"type": "runway-preset", "presetId": voice}
