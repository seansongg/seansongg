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
    {"id": "hardware-shape", "needs": "hardware", "title": "Hardware drawn differently from the real part",
     "guard": "Hardware exactly as in the close-ups: nothing bent, curled or protruding.",
     "check": "Does every piece of hardware (latch, clasp, hinge) match the reference close-ups part by part: the same "
              "outline and bottom edge, the same thickness (as flat as the real one), the same left-right symmetry, the "
              "same number and place of knuckles, and no curved, protruding or tongue-like part the real one lacks?",
     "from": "A U-shaped latch bending toward the camera; a chrome lip sticking out under the thumb."},
    {"id": "hidden-fixings", "needs": "hardware", "title": "Screws or plates the real product hides",
     "guard": "Screws, rivets and mounting plates show only where the reference photos show them: fastened hardware hides its fixings.",
     "check": "Are screws, rivets, mounting plates and extra bands drawn only where the reference photos of this state "
              "show them (none on hardware that hides them when fastened)?",
     "from": "A fact naming the screws of the base plate (seen only with the lid open) put two screws and a square "
             "plate on the fastened latch in two close-ups (2026-12-09)."},
    {"id": "part-angle", "needs": "hardware", "title": "A part's unseen sides invented",
     "guard": "A part seen up close keeps the outline, thickness and symmetry of its reference close-up; nothing is added at its sides.",
     "check": "Seen up close, does each part keep its reference close-up's outline, thickness and left-right symmetry, "
              "with no hinge column, ledge or block added at a side the photo doesn't show?",
     "from": "A latch seen at an angle grew a hinge column on one side and stood out like a block; the only close-up "
             "was straight on (2026-12-09)."},
    {"id": "metal-finish", "needs": "metal", "title": "Polished metal drawn matte or painted",
     # about the metal parts only: "never turns matte" on a matte mug with a gold rim made the whole mug glossy (2026-12-11)
     "guard": "Polished metal parts are mirrors: they keep their real finish and show the light as crisp highlights, even in a dark scene; every other surface keeps its own finish.",
     "check": "Does polished metal (chrome, steel, brass) keep the real part's finish and reflect the scene's light "
              "consistently (bright where it faces a light, crisp highlights), never looking matte, painted or plastic?",
     "from": "In a low-key black studio, two shots drew the chrome latch as dull dark grey with soft shading, like black "
             "plastic, while the suede beside it was brightly lit from the front (2026-12-09)."},
    {"id": "matte-finish", "needs": "matte", "title": "Matte surfaces drawn glossy",
     # (said with as few shine words as it takes: "no gloss, sheen or wet-look reflections" named three)
     "guard": "Matte surfaces stay matte: they scatter the light softly and evenly, with no shine.",
     "check": "Do surfaces the product facts call matte (or satin, unglazed) stay matte, with no glossy or enamel-like shine?",
     "from": "A matte teal mug came out as a glossy enamel camping mug in 4 of 12 pictures (paid experiments, 2026-12-11)."},
    {"id": "open-state", "needs": "fastens", "title": "Hardware drawn wrong when the product is open",
     "guard": "Open, the hardware still looks like the real part: nothing stands up like a handle.",
     "check": "When the product is shown open, does its hardware still look like the real part (no loop or tab standing up like a handle, no invented pieces)?",
     "from": "An open lid with the latch loop standing upright like a handle."},
    {"id": "state-physics", "needs": "fastens", "title": "Physically impossible state",
     "guard": "Fastened latch: lid fully down, no gap or lining showing.",
     "check": "Is the product's state physically possible, e.g. no gap (and no inner lining showing) between lid and base while the latch is fastened or being fastened?",
     "from": "Latch fastened while the lid was visibly open."},
    {"id": "floating", "title": "Objects floating",
     "guard": "Nothing floats.",
     "check": "Does every object rest on a surface or inside the product, none floating or hovering?",
     "from": "A watch and a velvet tray that seemed to float above the box."},
    {"id": "background-sense", "title": "Background objects that make no sense",
     # the guard names no objects (a word in a prompt invites the thing); the check may, for the reviewer
     "guard": "Everything in the room is whole, placed where it would be used, and clear of its neighbours: nothing "
              "half-hidden behind or growing out of another object.",
     "check": "Does every background object make sense where it is: whole, placed or mounted where a person would use "
              "it, and not wedged against, half-hidden behind or growing out of another object (a hook jammed against a "
              "mirror's rim, a shelf ending inside a frame)?",
     "from": "An empty double coat hook mounted against the rim of a round mirror in a hallway listing picture, where "
             "nothing could hang from it (2026-12-12)."},
    {"id": "scale", "title": "Wrong size",
     "guard": "True real-world sizes.",
     "check": "Are all objects a believable real size next to the product and the hands (a watch, a key, a passport)?",
     "from": "A child-sized watch; a passport wallet far too small for the box."},
    {"id": "proportions", "title": "The product too tall, too flat or too deep",
     "guard": "The product keeps the proportions of the reference photo that shows it whole: the same width to depth "
              "to height.",
     "check": "Does the product have the proportions of the reference photo that shows it whole (its width against "
              "its height and its depth), neither taller nor flatter?",
     "from": "A box came out 11% too tall in every wide picture and in a film; sizes in centimetres in the prompt did "
             "not hold it (2026-12-12)."},
    {"id": "plain-face", "needs": "patterned", "title": "A face of the product drawn plain",
     "guard": "Every face of the product shows the material's own pattern and grain as in the reference photos, large "
              "evenly lit faces too.",
     "check": "Does every face of the product show the same surface pattern as the reference photos (the mottle of "
              "suede, the grain of wood or leather), with no large face smoothed flat so it looks like plastic?",
     "from": "A grey suede lid came out plain, like plastic, while the box's sides and the factory photo showed the "
             "mottle (2026-12-12)."},
    {"id": "materials", "title": "Material details that aren't real",
     "guard": None,
     "check": "Do the surfaces and materials match the product facts (e.g. no stitching on seamless suede, right colours)?",
     "from": "Stitching drawn on a seamless suede lid."},
    {"id": "hands", "title": "Hands",
     # ("One person: at most two hands" asked for a person in a room shot that has none, 2026-12-12)
     "guard": "Any hands in view: at most two, five fingers each.",
     "check": "Do the hands look anatomically right: no more than two hands, all belonging to one person (each "
              "joined to an arm that makes sense), five fingers each, natural joints, nothing merged?",
     "from": "Hands that read as the wrong person for the brand; three hands on one box (plain-prompt experiment)."},
    {"id": "grime", "title": "Worn or dirty props",
     "guard": "Spotless props.",
     "check": "Are props and surfaces clean and premium (no dust, scratches, dirty cars or worn tables)?",
     "from": "A grimy car and a worn table in a premium listing."},
    {"id": "stray-text", "title": "Stray text or logos",
     # the prompt sentence names no objects: a word in a prompt invites the thing (a car beside a mug, 2026-12-11)
     "guard": "Unbranded props: no logos or writing on anything in the scene.",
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


# what a built-in lesson is about, in words a product's name or card facts would use: a mug was told "Fastened latch:
# lid fully down" and about screws and rivets, which invites a model to draw a latch it doesn't have (2026-12-09)
NEEDS = {
    "hardware": r"latch|clasp|hinge|buckle|zip|zipper|screw|rivet|hardware|lock|button|snap|magnet|strap|hook|"
                r"clip|ring|chain|knob|metal|chrome|steel|brass",
    # a colour laid on as decoration (a mug's thin gold rim, silver lettering) is not a metal part: it switched on
    # "polished metal parts are mirrors ... crisp highlights" for a matte ceramic mug (read before paying, 2026-12-12)
    "metal": r"metal|chrome|steel|brass|aluminium|aluminum|titanium|polished|mirror|(?:silver|gold|copper)"
             r"(?![- ](?:\w+[- ])?(?:rim|trim|lines?|edge|edging|band|stripes?|print|lettering|letters|foil|leaf|accents?|"
             r"details?|logo|glaze|paint|ink|thread|stitching|colou?r|colou?red)\b)",
    # a surface with a pattern of its own: "every face shows the material's pattern and grain", learned on suede, went
    # to a smooth ceramic mug, where it asks for a texture the mug doesn't have (2026-12-12)
    "patterned": r"suede|nubuck|leather|wood|wooden|oak|walnut|bamboo|cork|rattan|marble|granite|stone|terrazzo|linen|"
                 r"tweed|wool|felt|velvet|canvas|denim|fabric|textile|woven|knit|knitted|grain|grained|speckled|mottled",
    "fastens": r"latch|clasp|lid|zip|zipper|buckle|snap|magnet|lock|closes|closed|opens|open",
    "matte": r"matte|matt|satin|unglazed|frosted|velvety|chalky",
}


def about(name: str | None, card: dict | None = None) -> str:
    """The words that say what a product is made of and how it works: its name (and, for a Korean name, its English
    words: the built-in lessons and rules read English), the card's name, facts and parts."""
    from . import products
    card = card or {}
    en = products.english_name(name)
    return " ".join([name or "", en if en != (name or "").strip() else "", card.get("name") or "", *(card.get("facts") or []),
                     *[p.get("part") or "" for p in card.get("photos") or []]]).lower()


def applicable(product: str | None, text: str | None = None) -> list[dict]:
    """Reported lessons for this product, then for everything, then the built-in ones: the most specific first, so a
    prompt short of room keeps them (see recipes._fit_prompt, which trims sentences from the end). With text (see
    about), a built-in lesson about hardware, metal or a closing lid is kept only for a product that has one."""
    rep = _load()
    import re
    fits = (lambda x: True) if text is None else \
        (lambda x: not x.get("needs") or re.search(rf"\b(?:{NEEDS[x['needs']]})\b", text) is not None)
    return ([x for x in rep if product and x.get("product") == product] + [x for x in rep if not x.get("product")]
            + [x for x in BUILTIN if fits(x)])


def guards(product: str | None, skip: tuple = (), text: str | None = None) -> str:
    """The lessons' prompt sentences; skip: lesson ids that can't apply to this picture (hands in a shot with no one
    in it), so the prompt keeps room for the ones that can; text: what the product is (see about)."""
    g = [x["guard"] for x in applicable(product, text) if x.get("guard") and x["id"] not in skip]
    if text is not None:
        # a lesson learned on another product can name its things ("the car key hung under the fingers"): it would
        # invite them into this product's pictures, so it is left out where this product has none of them (2026-12-11)
        from . import promptlint
        g = [x for x in g if not promptlint.check(x, text, product=text)]   # nor a sentence fighting the product
    return ("Known mistakes to avoid: " + " ".join(g)) if g else ""


def checks(product: str | None, card: dict | None = None, person_ref: bool = False, video: bool = False) -> list[dict]:
    """The questions every new picture must pass, the product card's own facts included."""
    out = [{"id": x["id"], "question": x["check"], "title": x["title"]}
           for x in applicable(product, about(None, card) if card else None)]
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
