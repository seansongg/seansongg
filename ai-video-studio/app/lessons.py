"""What went wrong before, so it doesn't happen again.

Every unintended result becomes a lesson with two halves:
  guard - a sentence added to generation prompts so the model avoids it up front
  check - a yes/no question the reviewer (AI or person) asks of every new picture before it is used

Built-in lessons come from real failures in this studio (see QUALITY.md). People add more with
"Report a problem" on a picture; those can apply to one product or to everything.
"""
import json
import threading
import time
import uuid

from .config import DATA

PATH = DATA / "lessons.json"
_lock = threading.Lock()

# id, title, guard (None = review only), check, what happened
BUILTIN = [
    {"id": "hardware-shape", "title": "Hardware drawn differently from the real part",
     "guard": "Hardware exactly as in the close-ups: nothing bent, curled or protruding.",
     "check": "Does every piece of hardware (latch, clasp, hinge) match the reference close-ups part by part: the same "
              "outline and bottom edge, the same thickness (as flat as the real one), the same left-right symmetry, the "
              "same number and place of knuckles, and no curved, protruding or tongue-like part the real one lacks?",
     "from": "A U-shaped latch bending toward the camera; a chrome lip sticking out under the thumb."},
    {"id": "hidden-fixings", "title": "Screws or plates the real product hides",
     "guard": "Screws, rivets and mounting plates show only where the reference photos show them: fastened hardware hides its fixings.",
     "check": "Are screws, rivets, mounting plates and extra bands drawn only where the reference photos of this state "
              "show them (none on hardware that hides them when fastened)?",
     "from": "A fact naming the screws of the base plate (seen only with the lid open) put two screws and a square "
             "plate on the fastened latch in two close-ups (2026-12-09)."},
    {"id": "part-angle", "title": "A part's unseen sides invented",
     "guard": "A part seen up close keeps the outline, thickness and symmetry of its reference close-up; nothing is added at its sides.",
     "check": "Seen up close, does each part keep its reference close-up's outline, thickness and left-right symmetry, "
              "with no hinge column, ledge or block added at a side the photo doesn't show?",
     "from": "A latch seen at an angle grew a hinge column on one side and stood out like a block; the only close-up "
             "was straight on (2026-12-09)."},
    {"id": "metal-finish", "title": "Polished metal drawn matte or painted",
     "guard": "Polished metal is a mirror: it keeps its real finish, shows the light as crisp highlights and never turns matte or painted, even in a dark scene.",
     "check": "Does polished metal (chrome, steel, brass) keep the real part's finish and reflect the scene's light "
              "consistently (bright where it faces a light, crisp highlights), never looking matte, painted or plastic?",
     "from": "In a low-key black studio, two shots drew the chrome latch as dull dark grey with soft shading, like black "
             "plastic, while the suede beside it was brightly lit from the front (2026-12-09)."},
    {"id": "open-state", "title": "Hardware drawn wrong when the product is open",
     "guard": "Open, the hardware still looks like the real part: nothing stands up like a handle.",
     "check": "When the product is shown open, does its hardware still look like the real part (no loop or tab standing up like a handle, no invented pieces)?",
     "from": "An open lid with the latch loop standing upright like a handle."},
    {"id": "state-physics", "title": "Physically impossible state",
     "guard": "Fastened latch: lid fully down, no gap or lining showing.",
     "check": "Is the product's state physically possible, e.g. no gap (and no inner lining showing) between lid and base while the latch is fastened or being fastened?",
     "from": "Latch fastened while the lid was visibly open."},
    {"id": "floating", "title": "Objects floating",
     "guard": "Nothing floats.",
     "check": "Does every object rest on a surface or inside the product, none floating or hovering?",
     "from": "A watch and a velvet tray that seemed to float above the box."},
    {"id": "scale", "title": "Wrong size",
     "guard": "True real-world sizes.",
     "check": "Are all objects a believable real size next to the product and the hands (a watch, a key, a passport)?",
     "from": "A child-sized watch; a passport wallet far too small for the box."},
    {"id": "materials", "title": "Material details that aren't real",
     "guard": None,
     "check": "Do the surfaces and materials match the product facts (e.g. no stitching on seamless suede, right colours)?",
     "from": "Stitching drawn on a seamless suede lid."},
    {"id": "hands", "title": "Hands",
     "guard": "One person: at most two hands, five fingers each.",
     "check": "Do the hands look anatomically right: no more than two hands, all belonging to one person (each "
              "joined to an arm that makes sense), five fingers each, natural joints, nothing merged?",
     "from": "Hands that read as the wrong person for the brand; three hands on one box (plain-prompt experiment)."},
    {"id": "grime", "title": "Worn or dirty props",
     "guard": "Spotless props.",
     "check": "Are props and surfaces clean and premium (no dust, scratches, dirty cars or worn tables)?",
     "from": "A grimy car and a worn table in a premium listing."},
    {"id": "stray-text", "title": "Stray text or logos",
     "guard": "Unbranded props: no logos on keys, watches, cars or phones.",
     "check": "Is the picture free of text, logos, watermarks and labels that shouldn't be there, including brand logos on car keys, watches, cars and phones?",
     "from": "Generated scenes can carry invented text; a car key came out with a logo like a real car maker's (2026-12-08)."},
    {"id": "pasted-look", "title": "Pasted-on look",
     "guard": None,
     "check": "Does everything look photographed together, with consistent light and no halos, patches or sticker look?",
     "from": "Drawn shadows and pasted cut-outs that looked fake."},
]


def _load() -> list[dict]:
    try:
        return json.loads(PATH.read_text())
    except (FileNotFoundError, ValueError):
        return []


def reported() -> list[dict]:
    return _load()


def add(title: str, check: str, guard: str = "", product: str | None = None, source: str = "report") -> dict:
    title = (title or "").strip()[:120]
    if not title:
        raise ValueError("Say what went wrong.")
    item = {"id": "ls_" + uuid.uuid4().hex[:10], "title": title,
            "check": (check or "").strip()[:300] or f"Is the picture free of this problem: {title}?",
            "guard": (guard or "").strip()[:300] or None, "product": product or None,
            "source": source, "created": int(time.time())}
    with _lock:
        items = _load()
        items.append(item)
        PATH.write_text(json.dumps(items, indent=1, ensure_ascii=False))
    return item


def remove(lid: str) -> None:
    with _lock:
        PATH.write_text(json.dumps([x for x in _load() if x["id"] != lid], indent=1, ensure_ascii=False))


def applicable(product: str | None) -> list[dict]:
    """Reported lessons for this product, then for everything, then the built-in ones: the most specific first, so a
    prompt short of room keeps them (see recipes._fit_prompt, which trims sentences from the end)."""
    rep = _load()
    return ([x for x in rep if product and x.get("product") == product] + [x for x in rep if not x.get("product")]
            + BUILTIN)


def guards(product: str | None, skip: tuple = ()) -> str:
    """The lessons' prompt sentences; skip: lesson ids that can't apply to this picture (hands in a shot with no one
    in it), so the prompt keeps room for the ones that can."""
    g = [x["guard"] for x in applicable(product) if x.get("guard") and x["id"] not in skip]
    return ("Known mistakes to avoid: " + " ".join(g)) if g else ""


def checks(product: str | None, card: dict | None = None, person_ref: bool = False, video: bool = False) -> list[dict]:
    """The questions every new picture must pass, the product card's own facts included."""
    out = [{"id": x["id"], "question": x["check"], "title": x["title"]} for x in applicable(product)]
    if video:
        out.insert(0, {"id": "morph", "title": "Product changes while it moves",
                       "question": "Across the moments in time order, does the product keep exactly the same shape, parts and "
                                   "details (nothing melting, stretching, merging, appearing or disappearing), and is there no "
                                   "sudden cut where the brief asked for one continuous move?"})
        out.insert(1, {"id": "physics", "title": "Actions that couldn't happen",
                       "question": "Does everything a hand does look physically real: a held object stays in the fingers until "
                                   "it is set down and never hangs under them, floats or sticks to the hand; hands and arms "
                                   "enter and leave from the frame edge instead of appearing or vanishing; and any hardware "
                                   "that moves (latch, clasp, lid) moves the way the product facts say, part by part, not as "
                                   "one sliding block?"})
    if person_ref:
        out.append({"id": "same-person", "title": "Same person and setting as the set",
                    "question": "Do the hands and arms belong to the same person as in the PERSON REFERENCE (skin, build, same "
                                "watch, same sleeves or bare arms, no different clothes), and, unless the step happens "
                                "elsewhere, the same room, table and light?"})
    for i, f in enumerate((card or {}).get("facts") or []):
        out.append({"id": f"fact-{i + 1}", "title": "Product fact", "question": f"Does the picture respect this fact: {f}?"})
    for i, a in enumerate((card or {}).get("avoid") or []):
        out.append({"id": f"avoid-{i + 1}", "title": "Never show", "question": f"Is the picture free of this: {a}?"})
    return out
