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
         "facts": _clean_lines(card.get("facts")), "avoid": _clean_lines(card.get("avoid")), "photos": photos,
         "colours": parse_colours(card.get("colours"))}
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


INSIDE = re.compile(r"\b(lining|linings|inside|inner|interior)\b", re.I)
# hardware is on the outside: a fact naming it ("fastened, no lining visible") still applies to a closed shot
OUTSIDE = re.compile(r"\b(latch\w*|clasp\w*|buckle\w*|zip\w*|hinge\w*|handle\w*|strap\w*|button\w*|fasten\w*)\b", re.I)


def prompt(card: dict | None, with_refs: list[dict] | None = None, closed: bool = False) -> str:
    """Sentences for the generation prompt: the true facts, the part photos and what never to show. closed: the
    shot shows the product shut, so facts and colours only about its inside are left out; they filled the prompt
    and crowded out the lessons that apply (2026-12-09)."""
    if not card:
        return ""
    bits = []
    inside_only = lambda t: bool(closed and INSIDE.search(t) and not OUTSIDE.search(t))
    facts = [x for x in (card.get("facts") or []) if not inside_only(x)]
    if card.get("size"):
        facts.append(f"outer size {card['size']}")
    if facts:
        bits.append("Facts about the real product that the picture must respect: " + "; ".join(f.rstrip(".") for f in facts) + ".")
    colours = [c for c in (card.get("colours") or []) if not inside_only(c["part"])]
    if colours:
        bits.append("Exact colours, measured from the real product; match them and don't exaggerate them: "
                    + "; ".join(f"{c['part']} {c['hex']} ({c['name']})" for c in colours) + ".")
    if with_refs:
        bits.append("Close-up reference photos of the real parts, copy them exactly: "
                    + "; ".join(f"{r['tag']} = {r['part']}" for r in with_refs) + ".")
    if card.get("avoid"):
        # image models often ignore "never show X"; stating what IS there works better, so say both
        items = [a.rstrip(".") for a in card["avoid"]]
        bits.append("Before finishing, check the product: it has "      # stated once, as a check: "never show X" alone is ignored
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


def is_whole(part: str) -> bool:
    """Does a card photo show the whole product ('box closed, front') rather than one part ('latch, closed')?"""
    if re.search(r"\b(box|whole|full|entire|product|front view)\b", part, re.I):
        return True
    return not re.search(r"^\s*(latch|clasp|hinge|lining|detail|plate)|close-?up", part, re.I)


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
    shows_closed = any(re.search(r"\b(clos\w*|shut|fasten\w*|latch\w*)\b", st or "", re.I) for st in (steps or []))
    whole_closed = [p for p in card.get("photos", []) if re.search(r"\bclosed\b", p["part"], re.I) and is_whole(p["part"])]
    if shows_closed and not whole_closed:
        out.append("Some steps show the product closed, but the card has no photo of the whole product closed: add one "
                   "(label it 'box closed'), or pictures copy the open photo and show the inside where it should be hidden.")
    out += colour_warnings(card)
    return out


# ---------------------------------------------------------------- colours measured from the real photo

HEX = re.compile(r"#?([0-9a-fA-F]{6})\b")
LOUD = re.compile(r"\b(gold\w*|champagne|cream\w*|beige|ivory|amber|honey|tan|yellow\w*|bronze)\b", re.I)
HUES = [(15, "red"), (40, "orange"), (65, "yellow"), (160, "green"), (200, "teal"), (255, "blue"), (290, "purple"),
        (335, "pink"), (360, "red")]


def colour_name(hex_: str) -> str:
    """Plain words for a colour that don't overstate it: how light, how grey, which way it leans."""
    import colorsys
    r, g, b = (int(hex_.lstrip("#")[i:i + 2], 16) / 255 for i in (0, 2, 4))
    h, l, s_ = colorsys.rgb_to_hls(r, g, b)
    light = "very dark" if l < 0.18 else "dark" if l < 0.35 else "mid" if l < 0.6 else "light" if l < 0.82 else "very pale"
    hue = next(n for lim, n in HUES if h * 360 <= lim)
    if s_ < 0.04 or l > 0.97 or l < 0.05:
        return f"{light} neutral grey" if 0.05 <= l <= 0.97 else ("white" if l > 0.97 else "black")
    if s_ < 0.12:
        lean = "warm" if h * 360 < 70 or h * 360 > 330 else "cool"
        return f"{light} {lean} grey, almost no colour"      # no hue word: models overdo it
    if s_ < 0.3:
        return f"{light} muted {hue}-grey"
    return f"{light} {hue}"


def parse_colours(v) -> list[dict]:
    """Lines like 'lid lining = #89817b' -> [{part, hex, name}]."""
    out = []
    lines = v.splitlines() if isinstance(v, str) else [f"{c.get('part')} = {c.get('hex')}" if isinstance(c, dict) else str(c) for c in (v or [])]
    for line in lines[:8]:
        part, _, val = line.partition("=")
        m = HEX.search(val or part)
        if m and part.strip() and val:
            hx = "#" + m.group(1).lower()
            out.append({"part": part.strip()[:40], "hex": hx, "name": colour_name(hx)})
    return out


def sample_colour(path, box) -> str:
    """The average colour inside a box (fractions) of a photo, as #hex."""
    from PIL import Image
    im = Image.open(path).convert("RGB")
    W, H = im.size
    x0, y0, x1, y1 = box
    crop = im.crop((int(W * min(x0, x1)), int(H * min(y0, y1)), max(int(W * max(x0, x1)), int(W * min(x0, x1)) + 1),
                    max(int(H * max(y0, y1)), int(H * min(y0, y1)) + 1)))
    px = list(crop.get_flattened_data() if hasattr(crop, "get_flattened_data") else crop.getdata())   # getdata goes in Pillow 14
    r, g, b = (sum(p[i] for p in px) / len(px) for i in range(3))
    return "#" + "".join(f"{round(v):02x}" for v in (r, g, b))


def colour_warnings(card: dict | None) -> list[str]:
    """Colour words that image models overdo, used without a measured colour for that part."""
    if not card:
        return []
    measured = " ".join(c["part"].lower() for c in card.get("colours") or [])
    out = []
    for f in card.get("facts") or []:
        m = LOUD.search(f)
        if m and not any(w in measured for w in re.findall(r"[a-z]+", f.lower()) if len(w) > 3):
            out.append(f"\"{m.group(0)}\" in \"{f[:60]}\": words like gold, champagne or beige make image models paint "
                       "far too yellow (a warm-grey lining came out tan, 2026-12-08). Add the colour measured from the photo.")
    return out


# ---------------------------------------------------------------- facts read from the product's own name

FINISHES = [
    (r"\b(matte|matt|unglazed|chalky|velvety)\b", "Its surface is matte: soft, even light on it, no gloss, sheen or wet look."),
    (r"\bsatin\b", "Its surface has a soft satin sheen: neither mirror-glossy nor flat."),
    (r"\b(glossy|high-gloss|lacquered|lacquer|enamel(?:led)?)\b", "Its surface is glossy: crisp highlights from the light."),
    (r"\bbrushed\b", "Its metal is brushed: fine parallel lines and a soft sheen, not a mirror."),
    (r"\b(polished|mirror)\b", "Its metal is polished: it mirrors the light around it."),
    (r"\bfrosted\b", "Its glass is frosted: soft and translucent, not clear."),
]
COLOURS = (r"gold|golden|silver|black|white|red|blue|green|teal|navy|amber|brass|copper|chrome|rose gold|cream|grey|gray|"
           r"brown|tan|pink|yellow|orange|purple|beige|clear|wooden|wood|linen|leather|cork|bamboo|marble|glass|ceramic")
PARTS = (r"rim|handle|lid|cap|dropper|label|band|buckle|clasp|strap|straps|base|spout|knob|zip|zipper|pump|stopper|"
         r"cord|trim|edge|lining|sole|laces|frame|hinge|latch|ring|wick|cork|seal")
_PART_RX = re.compile(rf"\b(?:a |an |the )?(?:thin |thick |small |slim |wide |narrow )?((?:{COLOURS})(?: (?:{COLOURS}))?) ({PARTS})\b", re.I)


def from_name(name: str | None) -> str:
    """What the product's own name says about it, as plain rules for the picture: its finish, and which colour belongs
    to which part. Runs without a product card relied on the name alone; a "matte teal mug with a thin gold rim" came
    out glossy, and gold can spread from the rim to the body (paid experiments, 2026-12-11)."""
    n = (name or "").strip()
    if not n:
        return ""
    out = [why for rx, why in FINISHES if re.search(rx, n, re.I)][:2]
    for colour, part in _PART_RX.findall(n):
        c = colour.lower()
        if c in ("gold", "golden", "silver", "brass", "copper", "chrome", "rose gold"):
            out.append(f"{c.capitalize()} only on the {part.lower()}; nowhere else on the product.")
        else:
            out.append(f"The {part.lower()} is {c}.")
    return ("From the product's name: " + " ".join(out)) if out else ""


def facts_for(card: dict | None, name: str | None, **kw) -> str:
    """The card's sentences when there is a card, plus what the name says about the finish when the card doesn't;
    the name's facts alone when there is no card."""
    if not card:
        return from_name(name)
    text = prompt(card, **kw)
    said = " ".join(str(x) for x in (card.get("facts") or []))
    if not any(re.search(rx, said, re.I) for rx, _ in FINISHES):
        finish = [why for rx, why in FINISHES if re.search(rx, name or "", re.I)][:1]
        if finish:
            text = (text + " " + finish[0]).strip()
    return text
