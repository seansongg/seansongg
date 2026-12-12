"""Direction: shots that make a film, not three copies of one picture.

The first free film (2026-12-08) looked cheap for reasons no model fixes: three shots at the same distance and
angle of the same box, the product small in a tall frame with empty wall around it, flat light, a hand in only
the first shot, and dissolves between near-identical frames that read like mistakes. The assistant wrote those
shots. So a storyboard is now checked for direction before stills are made, presets give a sound structure to
start from, and shots are joined with cuts.

- shot size from the words: wide, medium, close, detail (macro), hero
- checks: sizes vary, no two neighbours look alike, a close-up of what makes the product special, the film
  ends on the product, the product is big enough in its still, people are consistent, light is directed
- presets: a shot list and a look, filled with the product's name and its distinctive part
"""
import re

SIZES = [   # order matters: the first match wins
    ("detail", r"\b(macro|detail|extreme close[- ]?up|texture|up close on)\b"),
    ("hero", r"\b(hero|packshot|pack shot|end (card|frame)|final shot)\b"),
    ("close", r"\b(close[- ]?up|close view|close shot|close on|tight shot)\b"),
    ("wide", r"\b(wide|establishing|full view|whole room|in (the|its) (room|setting))\b"),
    ("medium", r"\b(medium|mid[- ]?shot|waist)\b"),
]
LABEL = {"wide": "Wide", "medium": "Medium", "close": "Close-up", "detail": "Macro detail", "hero": "Hero"}
FRAMING = {
    "wide": "Wide framing: the product sits in its setting, about a third of the frame's width, with room around it.",
    "medium": "Medium framing: the product fills about half of the frame's width, the whole product in frame with space on every side.",
    "close": "Close framing: the product fills most of the frame, still whole, with a little space on every side.",
    "detail": "Macro framing: only the named part fills the frame, crisp, with a shallow depth of field.",
    "hero": "Hero framing: the product centred and large, about two-thirds of the frame's width, whole with space on every side, on a simple background.",
}
MIN_SHARE = {"medium": 0.15, "close": 0.30, "hero": 0.25, "detail": 0.30}   # product box area / frame
LIGHT = re.compile(r"\b(light|lit|lighting|shadow|sun|window|backlit|rim|glow|golden hour|softbox)\b", re.I)
PERSON = re.compile(r"\b(hands?|fingers?|arms?|man|woman|person|someone)\b", re.I)
PARTS = ("latch", "clasp", "zip", "zipper", "buckle", "stitching", "logo", "handle", "strap", "lid", "button", "cap",
         "hinge", "texture", "grain", "seam", "edge")


# Korean shot words and the English words the shot rules look for. A shot written in Korean skipped every learnt
# guard: framing, risky wording, hand physics, model choice and the open/closed reference photos (2026-12-11).
# Grouped so a verb comes before the part it acts on, as the rules read ("press ... latch").
KO_WORDS = [
    ("people", [(r"손가락", "fingers"), (r"손", "hand"), (r"팔", "arm"), (r"여성|여자", "woman"), (r"남성|남자", "man"),
                (r"사람|누군가|모델이", "person")]),
    ("verbs", [(r"누르|누른|눌러", "press"), (r"돌리|돌린|돌려|비틀", "turn"), (r"잠그|잠근|잠가|채우|채운|채워", "fasten"),
               (r"닫고|닫으며|닫는다|닫아", "closes the"), (r"떨어뜨|떨어트|떨군", "drops"), (r"던지|던진|던져", "throws"),
               (r"떨어지|떨어진다", "falls"), (r"내려놓|놓는|놓고|올려놓", "places"), (r"들어\s?올리|들어\s?올린", "lifts"),
               (r"집어|집는", "picks up"), (r"붓는|부어|따르", "pours"), (r"잡고|잡는|잡은|쥐고|쥔|들고", "holds"),
               (r"그리고\s|그\s?다음|(은|는|른|운|한|던|간|온|린|친|낸)\s?(뒤|다음)|후에|하고\s?나서|이어서", "then")]),
    ("parts", [(r"걸쇠", "latch"), (r"잠금장치", "lock"), (r"버클", "buckle"), (r"지퍼", "zip"), (r"단추|버튼", "button"),
               (r"경첩", "hinge"), (r"스위치", "switch"), (r"클라스프|잠금쇠", "clasp"), (r"뚜껑", "lid"), (r"손잡이", "handle"),
               (r"스트랩|끈", "strap"), (r"캡", "cap"), (r"테두리|림", "rim"), (r"로고", "logo"), (r"질감|텍스처", "texture")]),
    ("state", [(r"열린|열고|열리|열어|여는|열려", "open"), (r"안쪽|안에|속에|내부", "inside"), (r"닫힌|닫혀", "closed"),
               (r"잠긴|잠겨", "locked"), (r"매달린|늘어진|풀린|헐거운", "loose hanging")]),
    ("framing", [(r"매크로|디테일|접사|익스트림\s?클로즈업", "macro detail"), (r"히어로|패킷샷|팩샷|엔드\s?카드|마지막\s?컷", "hero packshot"),
                 (r"클로즈업|근접", "close-up"), (r"와이드|풀샷|전경|설정\s?샷", "wide"), (r"미디엄|미드\s?샷", "medium"),
                 (r"측면|옆모습|비스듬|사선|45도", "side view at an angle")]),
    ("light", [(r"빛|조명|그림자|햇빛|햇살|창문|역광|골든\s?아워", "light")]),
]
_HANGUL = re.compile(r"[가-힣]")


def en_hints(text: str) -> str:
    """The text with the English words the rules look for added after it, when it is written in Korean. Only for
    matching: what is sent to a model is the person's own text."""
    t = text or ""
    if not _HANGUL.search(t):
        return t
    found = [en for _, pairs in KO_WORDS for rx, en in pairs if re.search(rx, t)]
    return f"{t} ({' '.join(found)})" if found else t


def shot_size(text: str) -> str | None:
    t = en_hints(text)
    for name, rx in SIZES:
        if re.search(rx, t, re.I):
            return name
    return None


def framing(text: str) -> str:
    s = shot_size(text)
    return FRAMING[s] if s else ""


def check(shots: list[dict], boxes: list | None = None, look: str = "", stills: list | None = None) -> list[dict]:
    """Direction notes for a storyboard: [{level, shot (1-based or None), text, fix}]. shots: [{text, camera}];
    boxes: the product's marked box on each shot's still (fractions), where known."""
    out = []
    n = len(shots)
    sizes = [shot_size(s["text"]) or "medium" for s in shots]
    stated = [shot_size(s["text"]) for s in shots]
    if n >= 3 and len(set(sizes)) < 3:
        out.append({"level": "warn", "shot": None,
                    "text": f"The shots are nearly all the same distance ({', '.join(LABEL[s] for s in sizes)}). The same "
                            "picture repeated reads as a slideshow, not a film.",
                    "fix": "Vary the distance: open wide, go closer, show a macro detail, end on a hero shot. Start each "
                           "line with the size (\"Wide shot:\", \"Close-up:\", \"Macro detail:\", \"Hero shot:\")."})
    for i in range(1, n):
        if sizes[i] == sizes[i - 1] and shots[i]["camera"] == shots[i - 1]["camera"]:
            out.append({"level": "warn", "shot": i + 1,
                        "text": f"Shots {i} and {i + 1} are the same size with the same camera move: the cut between "
                                "them will look like a jump.",
                        "fix": "Change the distance or the angle of one of them (closer, lower, from the side)."})
    if n >= 3 and not {"close", "detail"} & set(sizes):
        out.append({"level": "warn", "shot": None,
                    "text": "No close-up of what makes the product special: premium films linger on material and "
                            "hardware.",
                    "fix": "Add a \"Macro detail:\" shot of the part that sells it (the latch, the suede, the stitching)."})
    if n >= 2 and sizes[-1] not in ("hero", "close", "detail"):
        out.append({"level": "check", "shot": n,
                    "text": "The film doesn't end on the product.",
                    "fix": "End with a \"Hero shot:\" of the product, large and centred, where the name or offer can go."})
    for i, b in enumerate(boxes or []):
        if not b or i >= n:
            continue
        share = (b[2] - b[0]) * (b[3] - b[1])
        if sizes[i] != "detail" and (b[0] < 0.015 or b[2] > 0.985 or b[1] < 0.015 or b[3] > 0.985):
            out.append({"level": "warn", "shot": i + 1,     # a medium shot's box ran into the right edge (2026-12-08)
                        "text": f"The product runs into the edge of the frame in shot {i + 1}: it looks cut off.",
                        "fix": "Make another still, or mark the product again if the mark is wrong."})
        want = MIN_SHARE.get(sizes[i])
        if want and share < want:
            out.append({"level": "warn", "shot": i + 1,
                        "text": f"The product takes only {share:.0%} of the frame in shot {i + 1} "
                                f"({LABEL[sizes[i]].lower()} shots need about {want:.0%} or more); the rest is background.",
                        "fix": "Make the still again closer, or say the size at the start of the line."})
    from . import regions
    for i in range(1, min(n, len(stills or []))):
        a, b = stills[i - 1], stills[i]
        try:
            same = bool(a and b and regions.near_copy(a, b, limit=4.0))
        except Exception:  # noqa: BLE001
            same = False
        if same:
            out.append({"level": "warn", "shot": i + 1,
                        "text": f"Shots {i} and {i + 1} came out as the same picture.",
                        "fix": f"Make another still for shot {i + 1}; its size and angle must differ."})
    people = [bool(PERSON.search(en_hints(s["text"]))) for s in shots]
    if n >= 3 and 0 < sum(people) < n and sum(people) == 1:
        k = people.index(True) + 1
        out.append({"level": "check", "shot": k,
                    "text": f"A person appears only in shot {k}; one shot with a hand among product-only shots looks "
                            "like a different film.",
                    "fix": "Keep the same person through several shots, or none at all."})
    if not LIGHT.search(en_hints(look or "")) and not any(LIGHT.search(en_hints(s["text"])) for s in shots):
        out.append({"level": "check", "shot": None,
                    "text": "Nothing says how the light falls; flat, even light is what makes a product look cheap.",
                    "fix": "Use a preset's look, or describe one directed light (\"soft window light from the side, "
                           "falling into shadow\")."})
    if not [s for s in stated if s]:
        out.append({"level": "info", "shot": None,
                    "text": "No shot says its size, so each is treated as a medium shot.",
                    "fix": "Start each line with its size, or start from a preset."})
    return out


PRESETS = {
    "premium": {
        "title": "Premium product (4 shots)",
        "what": "Wide in its place, medium with raking light, a macro of what makes it special, a hero shot to end on.",
        "look": ("Premium product film: one soft key light from the side falling off into gentle shadow, shallow depth "
                 "of field, clean uncluttered surfaces, a muted natural palette, nobody in the shot, no text."),
        "shots": [
            ("Wide shot: the {product} on {place}, soft window light from the side, calm and uncluttered", "Push in"),
            ("Medium shot: the {product} fills half of the frame, light raking across its surface", "Slide sideways"),
            ("Macro detail: extreme close-up of the {part}, its material and edges crisp, shallow depth of field", "Static"),
            ("Hero shot: the {product} centred and large, the background falling into soft shadow", "Pull back"),
        ],
    },
    "reveal": {
        "title": "Reveal (3 shots)",
        "what": "Close on the closed product, the inside revealed, a hero shot.",
        "look": ("Quiet reveal: low warm side light, deep soft shadows, the product glowing out of a dark background, "
                 "shallow depth of field, no text."),
        "shots": [
            ("Close-up: the {closed}{product} emerging from soft shadow, a line of warm light along its edge", "Push in"),
            ("{opened}", "Tilt up"),
            ("Hero shot: the {product} centred and large, warm light, dark background", "Pull back"),
        ],
    },
    # the watch ad copied on 2026-12-09, with what that film taught: hardware seen straight on, its texture macro with
    # the hardware out of frame, no angled view of the hardware, every shot lit out of black, ending on the logo
    "light_reveal": {
        "title": "Revealed by light (7 shots, watch-ad style)",
        "what": "Detail after detail lit out of black, then the whole product; ends on your logo. Dark studio, ambient music.",
        "look": ("Dark, moody low-key studio: pure black background, one hard light sweeping across the product, muted "
                 "palette, neutral white balance."),
        "shots": [
            ("Macro detail: the top edge of the {closed}{product}, a thin line of light along it, everything else pure "
             "black", "Push in"),
            ("Close-up: the {part}, seen straight on, lit from the side, the {product} around it in deep shadow",
             "Slide sideways"),
            ("Macro detail: extreme close-up of the surface of the {product}, raking light across it, any hardware "
             "out of frame", "Pull back"),
            ("Close-up: a front corner of the {closed}{product}, a soft highlight running down its edge, background "
             "pure black", "Push in"),
            ("Medium shot: the {closed}{product} from the front and a little low, mostly in shadow, one edge lit",
             "Static"),
            ("Macro detail: extreme close-up of the {part}, seen straight on, one crisp highlight on it", "Static"),
            ("Hero shot: the whole {closed}{product} front-on, centred and large on a black surface, soft top light",
             "Pull back"),
        ],
        "lengths": [1.1, 1.8, 1.3, 1.9, 1.8, 0.8, 3.8],
        "fades": ["both", "both", "both", "both", "in", "out", ""],
        "end_card": True,
    },
    "lifestyle": {
        "title": "In its place (4 shots)",
        "what": "The room, the product in use without fiddly hand actions, a detail, a hero shot.",
        "look": ("Lifestyle film: morning window light from the side, a tidy real home, natural colours, shallow depth "
                 "of field, no text."),
        "shots": [
            ("Wide shot: {place}, the {product} in its spot, morning light", "Push in"),
            ("Medium shot: a hand resting still on the {closed}{product}, the same person's sleeve and watch", "Static"),
            ("Macro detail: extreme close-up of the {part}, crisp, shallow depth of field", "Slide sideways"),
            ("Hero shot: the {product} centred and large, nobody in the shot", "Pull back"),
        ],
    },
}


def bare(product: str | None) -> str:
    """A product name without its own article, for sentences that say "the …": "a teal mug" made "the a teal mug"."""
    return re.sub(r"^(?:a|an|the)\s+", "", (product or "").strip(), flags=re.I) or "product"


# no place given: somewhere any product sits naturally (a hallway console came from the key box and suits few others)
DEFAULT_PLACE = "a clean surface in a bright, tidy room"
OPENS = ("lid", "latch", "clasp", "zip", "zipper", "hinge", "hinged", "box", "case", "bag", "drawer", "door", "opens",
         "closes", "closed", "open", "cabinet", "wallet", "purse", "jar", "tin", "chest", "pouch")


def opens(card: dict | None, product: str) -> bool:
    """Whether the product opens and shuts: only then can a shot say "the closed …" or show its inside."""
    text = (product + " " + " ".join((card or {}).get("facts") or [])).lower()
    return any(re.search(rf"\b{w}\b", text) for w in OPENS)


def part_of(card: dict | None, product: str = "product") -> str:
    """The part worth a macro shot, from the product card's facts; otherwise the product's own surface."""
    facts = " ".join((card or {}).get("facts") or []).lower()
    return next((p for p in PARTS if re.search(rf"\b{p}\b", facts)), f"surface of the {product}")


def fill(preset: str, product: str, card: dict | None = None, place: str = "") -> dict:
    p = PRESETS.get(preset)
    if not p:
        raise ValueError("Unknown preset.")
    # "a grey key box" goes into "the {product}": drop its own article, or the shot reads "the a grey key box"
    name = bare(product)
    shut = opens(card, name)
    vals = {"product": name, "part": part_of(card, name), "place": (place or DEFAULT_PLACE).strip(),
            "closed": "closed " if shut else "",
            "opened": (f"Medium shot: the {name} open, its inside lit softly from above" if shut else
                       f"Medium shot: the {name} turning slowly into the light, its form lit softly from above")}
    lines = [f"{t.format(**vals)} // {cam}" for t, cam in p["shots"]]
    # a preset can carry the film's timing too: each shot's length and its rise from / fall into black
    return {"shots": "\n".join(lines), "look": p["look"], "title": p["title"], "lengths": p.get("lengths"),
            "fades": p.get("fades"), "end_card": p.get("end_card")}


def presets() -> list[dict]:
    return [{"id": k, "title": v["title"], "what": v["what"]} for k, v in PRESETS.items()]
