"""Moodboards: a named set of reference images plus look notes, usually one per project.

Picking a board when generating keeps a campaign on-look without re-uploading references:
- images: the board's images are sent as references (product, person, location, style), up to
  what the chosen model accepts, and the look notes are added to the prompt;
- video: the look notes are added to the prompt (the video models used here take a first frame,
  not a style set).
Stored as one JSON file next to the database; images are ordinary assets.
"""
import json
import uuid

from fastapi import HTTPException

from . import assets
from .config import DATA

FILE = DATA / "boards.json"
ROLES = ("style", "product", "person", "location")


def _load() -> list[dict]:
    return json.loads(FILE.read_text()) if FILE.exists() else []


def _save(boards: list[dict]) -> None:
    FILE.write_text(json.dumps(boards, indent=1))


def _public(b: dict) -> dict:
    items = []
    for it in b.get("items", []):
        try:
            a = assets.get(it["asset"])
        except HTTPException:
            continue  # file was removed; drop it quietly
        items.append({**it, "url": a["url"]})
    return {**b, "items": items}


def all_boards() -> list[dict]:
    return [_public(b) for b in _load()]


def get(bid: str) -> dict:
    for b in _load():
        if b["id"] == bid:
            return _public(b)
    raise HTTPException(404, "No such board.")


def create(name: str, project_code: str = "", notes: str = "") -> dict:
    boards = _load()
    b = {"id": "bd_" + uuid.uuid4().hex[:10], "name": name.strip(), "project_code": project_code.strip(),
         "notes": notes.strip(), "items": []}
    boards.append(b)
    _save(boards)
    return _public(b)


def update(bid: str, **fields) -> dict:
    boards = _load()
    for b in boards:
        if b["id"] == bid:
            for k in ("name", "project_code", "notes"):
                if fields.get(k) is not None:
                    b[k] = fields[k].strip()
            if fields.get("items") is not None:
                clean = []
                for it in fields["items"][:24]:
                    a = assets.get(it["asset"])
                    if a["kind"] != "image":
                        raise HTTPException(400, "Boards hold images only.")
                    role = it.get("role") if it.get("role") in ROLES else "style"
                    clean.append({"asset": a["id"], "role": role})
                b["items"] = clean
            _save(boards)
            return _public(b)
    raise HTTPException(404, "No such board.")


def add_item(bid: str, asset_id: str, role: str = "style") -> dict:
    b = get(bid)
    items = [{"asset": i["asset"], "role": i["role"]} for i in b["items"] if i["asset"] != asset_id]
    return update(bid, items=items + [{"asset": asset_id, "role": role}])


def delete(bid: str) -> None:
    boards = [b for b in _load() if b["id"] != bid]
    _save(boards)


def apply(prompt: str, b: dict | None) -> str:
    """The prompt with the board's look notes as a closing sentence."""
    if not b or not b.get("notes"):
        return prompt
    p = prompt.rstrip()
    if p and p[-1] not in ".!?":
        p += "."
    return f"{p} Look: {b['notes'].rstrip('.')}."


def refs_for(b: dict, room: int) -> list[dict]:
    """Board images as references, most specific roles first (people and products keep identity;
    style and location matter less if the model's reference limit cuts the list)."""
    order = {"person": 0, "product": 1, "location": 2, "style": 3}
    picked = sorted(b["items"], key=lambda i: order.get(i["role"], 9))[:max(0, room)]
    out = []
    for n, it in enumerate(picked, 1):
        a = assets.get(it["asset"])
        out.append({"asset": a["id"], "path": a["path"], "url": a["url"],
                    "tag": f"{it['role']}{n}", "person": it["role"] == "person", "role": it["role"]})
    return out
