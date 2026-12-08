"""Product cards: what the real product looks like, remembered once and used everywhere.

A card holds close-up photos of the real parts (a closed latch, the lining), facts that must stay true
("two layers of shielding", "19 x 12 x 7 cm") and things the pictures must never show ("a curved
U-shaped latch"). Generated scenes and partial fixes get the photos as references and the facts in the
prompt; the wording check flags copy that contradicts a fact (e.g. "3 layers" on a two-layer box).
"""
import json
import re
import threading
import uuid

from . import assets
from .config import DATA

PATH = DATA / "products.json"
_lock = threading.Lock()
MAX_PHOTOS = 6
MAX_REFS = 3   # photos sent with one generation, on top of the main product photo


def _load() -> list[dict]:
    try:
        return json.loads(PATH.read_text())
    except (FileNotFoundError, ValueError):
        return []


def all_cards() -> list[dict]:
    out = []
    for c in _load():
        c = dict(c)
        c["photos"] = [{**p, "url": _url(p["asset"])} for p in c.get("photos", [])]
        out.append(c)
    return out


def _url(aid: str) -> str | None:
    try:
        return assets.get(aid)["url"]
    except Exception:  # noqa: BLE001 - a deleted photo just shows as missing
        return None


def get(pid: str | None) -> dict | None:
    if not pid:
        return None
    return next((c for c in _load() if c["id"] == pid), None)


def _clean_lines(v) -> list[str]:
    if isinstance(v, str):
        v = v.splitlines()
    return [x.strip()[:300] for x in (v or []) if x and x.strip()][:20]


def save(card: dict) -> dict:
    name = (card.get("name") or "").strip()[:80]
    if not name:
        raise ValueError("Give the product a name.")
    photos = []
    for p in (card.get("photos") or [])[:MAX_PHOTOS]:
        a = assets.get(p["asset"])
        if a["kind"] != "image":
            raise ValueError("Product photos must be images.")
        photos.append({"asset": a["id"], "part": (p.get("part") or "").strip()[:60] or "detail"})
    c = {"id": card.get("id") or "pc_" + uuid.uuid4().hex[:10], "name": name,
         "size": (card.get("size") or "").strip()[:60],
         "facts": _clean_lines(card.get("facts")), "avoid": _clean_lines(card.get("avoid")), "photos": photos}
    with _lock:
        cards = [x for x in _load() if x["id"] != c["id"]]
        cards.append(c)
        PATH.write_text(json.dumps(cards, indent=1, ensure_ascii=False))
    return c


def delete(pid: str) -> None:
    with _lock:
        PATH.write_text(json.dumps([x for x in _load() if x["id"] != pid], indent=1, ensure_ascii=False))


# ---------------------------------------------------------------- use in generation

def refs(card: dict | None, limit: int = MAX_REFS) -> list[dict]:
    """The card's part photos as reference images (tag part1, part2, ...)."""
    out = []
    for i, p in enumerate((card or {}).get("photos", [])[:limit]):
        try:
            a = assets.get(p["asset"])
        except Exception:  # noqa: BLE001
            continue
        out.append({"asset": a["id"], "path": a["path"], "tag": f"part{i + 1}", "part": p["part"], "person": False})
    return out


def prompt(card: dict | None, with_refs: list[dict] | None = None) -> str:
    """Sentences for the generation prompt: the true facts, the part photos and what never to show."""
    if not card:
        return ""
    bits = []
    facts = list(card.get("facts") or [])
    if card.get("size"):
        facts.append(f"outer size {card['size']}")
    if facts:
        bits.append("Facts about the real product that the picture must respect: " + "; ".join(f.rstrip(".") for f in facts) + ".")
    if with_refs:
        bits.append("Close-up reference photos of the real parts, copy them exactly: "
                    + "; ".join(f"{r['tag']} = {r['part']}" for r in with_refs) + ".")
    if card.get("avoid"):
        # image models often ignore "never show X"; stating what IS there works better, so say both
        items = [a.rstrip(".") for a in card["avoid"]]
        bits.append("Never show: " + "; ".join(items) + ". Before finishing, check the product: it has "
                    + "; ".join("no " + _strip_article(a) for a in items)
                    + ", and every surface and edge looks exactly like the facts and reference photos above.")
    return " ".join(bits)


def _strip_article(s: str) -> str:
    s = s.strip()
    low = s.lower()
    for a in ("a ", "an ", "the ", "any "):
        if low.startswith(a):
            return s[len(a):]
    return s[:1].lower() + s[1:]


# ---------------------------------------------------------------- wording check

NUM = {"one": 1, "single": 1, "two": 2, "double": 2, "dual": 2, "three": 3, "triple": 3, "four": 4}
LAYER = re.compile(r"\b(\d+|one|single|two|double|dual|three|triple|four)[- ]?(?:layers?|ply)\b|(\d+)\s*겹", re.I)
DIMS = re.compile(r"(\d+(?:\.\d+)?)\s*(?:cm)?\s*[x×]\s*(\d+(?:\.\d+)?)\s*(?:cm)?\s*[x×]\s*(\d+(?:\.\d+)?)", re.I)


def _layers(text: str) -> set[int]:
    out = set()
    for m in LAYER.finditer(text):
        w = (m.group(1) or m.group(2) or "").lower()
        out.add(int(w) if w.isdigit() else NUM[w])
    return out


def _dims(text: str) -> set[tuple]:
    return {tuple(sorted(float(x) for x in m.groups())) for m in DIMS.finditer(text)}


def fact_checks(texts: list[str], card: dict | None) -> list[dict]:
    """Copy that contradicts the product card. Same shape as listing.text_checks results."""
    if not card:
        return []
    truth = " ".join(card.get("facts") or [])
    out = []
    want = _layers(truth)
    if want:
        for t in texts:
            bad = _layers(t or "") - want
            if bad:
                out.append({"level": "warn", "text": f"\"{t.strip()[:80]}\" says {sorted(bad)[0]} layer(s), but the product card says "
                            f"{sorted(want)[0]}."})
    size = _dims(card.get("size") or "")
    if size:
        for t in texts:
            bad = _dims(t or "") - size
            if bad:
                out.append({"level": "warn", "text": f"\"{t.strip()[:80]}\" gives a size that doesn't match the product card "
                            f"({card['size']})."})
    return out


OPEN_WORDS = ("open", "inside", "put", "place", "insert", "take out", "remove")
COLOUR_WORDS = ("colour", "color", "tone", "grey", "gray", "black", "white", "gold", "beige", "champagne", "silver",
                "navy", "brown", "cream", "tan", "green", "blue", "red", "pink")


def gaps(card: dict | None, steps: list[str] | None = None) -> list[str]:
    """What the card is missing that generated pictures will otherwise guess at."""
    if not card:
        return ["No product card: pictures will guess at hardware, colours and inside details."]
    out = []
    parts = " ".join(p["part"].lower() for p in card.get("photos", []))
    facts = " ".join(card.get("facts", [])).lower()
    if not card.get("photos"):
        out.append("No close-up photos of real parts.")
    shows_open = any(w in (s or "").lower() for s in (steps or []) for w in OPEN_WORDS)
    if shows_open and "open" not in parts:
        out.append("Some steps show the product open, but the card has no photo of it open: add one so open-state "
                   "hardware and the inside are drawn right.")
    if not any(w in facts for w in ("inside", "interior", "lining", "lined")):
        out.append("No fact about the inside (lining colour, material): pictures may invent it.")
    elif not any(c in facts for c in COLOUR_WORDS):
        out.append("No colours in the facts: say the colour of each visible surface (outside, inside, hardware).")
    if not card.get("size"):
        out.append("No outer size: things placed with the product may come out the wrong scale.")
    return out
