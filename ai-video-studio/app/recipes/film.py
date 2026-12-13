"""Storyboard film: shots, keyframes first, then clips, and assembling the film."""
import asyncio
import re
import time
from pathlib import Path

from .. import (
    assets, depth, finishing, router, direction, locate, motion_stats, lessons, listing, products, regions, review,
    store, metrics,
)
from ..config import OUTPUTS
from .. import recipes  # the package: names other parts or tests may swap are read from it when used
from .core import ACT, _tasks, _save, list_runs, Ctx, _run_lock, _once, get_run, precheck
from .amazon import _about, _lines, LISTING_LOOK, _fit_prompt, SCENE_CREDITS, _check_credits


# ---------------------------------------------------------------- storyboard film (keyframes first)

CAMERA = {
    "Static": "The camera stays still on a tripod; only small natural movement in the scene.",
    "Push in": "The camera pushes in slowly and smoothly toward the product, one continuous move, no cuts.",
    "Pull back": "The camera pulls back slowly and smoothly to reveal more of the scene, one continuous move, no cuts.",
    "Orbit left": "The camera arcs slowly to the left around the product, keeping it centred, one continuous move.",
    "Orbit right": "The camera arcs slowly to the right around the product, keeping it centred, one continuous move.",
    "Tilt up": "The camera tilts up slowly and smoothly, one continuous move.",
    "Slide sideways": "The camera slides sideways slowly on a dolly, parallel to the product, one continuous move.",
    "Handheld": "Gentle handheld camera, slight natural sway, following the action, no cuts.",
}
# how people write camera moves, in English and Korean, mapped to the studio's moves: "푸시 인", "zoom in" and
# "dolly in" were refused as unknown, though Korean mode shows 푸시 인 in the shot list itself (2026-12-12)
CAMERA_WORDS = {
    "Static": ["static", "still", "locked", "locked off", "tripod", "fixed", "no move", "no movement",
               "고정", "정지", "스태틱", "픽스", "고정 샷", "삼각대"],
    "Push in": ["push in", "push", "dolly in", "zoom in", "move in", "track in", "push forward",
                "푸시 인", "푸쉬 인", "줌 인", "달리 인", "트랙 인", "다가가기", "밀고 들어가기"],
    "Pull back": ["pull back", "pull out", "dolly out", "zoom out", "move out", "track out", "back out", "reveal",
                  "풀 백", "풀 아웃", "줌 아웃", "달리 아웃", "트랙 아웃", "멀어지기", "물러나기"],
    "Orbit left": ["orbit left", "arc left", "circle left", "rotate left", "왼쪽 오빗", "왼쪽 오비트", "왼쪽으로 돌기",
                   "좌측 오빗", "왼쪽 회전", "왼쪽으로 회전"],
    "Orbit right": ["orbit right", "arc right", "circle right", "rotate right", "오른쪽 오빗", "오른쪽 오비트",
                    "오른쪽으로 돌기", "우측 오빗", "오른쪽 회전", "오른쪽으로 회전"],
    "Tilt up": ["tilt up", "tilt", "pedestal up", "틸트 업", "틸트", "위로 틸트", "올려보기", "올려다보기"],
    "Slide sideways": ["slide sideways", "slide", "sideways", "truck", "truck left", "truck right", "dolly left",
                       "dolly right", "track left", "track right", "tracking", "pan", "pan left", "pan right",
                       "옆으로 슬라이드", "슬라이드", "옆으로", "트래킹", "트럭", "좌우 이동", "패닝", "팬"],
    "Handheld": ["handheld", "hand held", "shaky", "핸드헬드", "핸드 헬드", "들고 찍기", "손으로 들고"],
}
CAMERA_ASK = {"orbit": "Orbit which way: Orbit left or Orbit right?", "오빗": "Orbit which way: Orbit left or Orbit right?",
              "오비트": "Orbit which way: Orbit left or Orbit right?", "회전": "Orbit which way: Orbit left or Orbit right?",
              "돌기": "Orbit which way: Orbit left or Orbit right?"}
FAST_WORDS = ("fast", "quick", "quickly", "rapid", "snappy", "빠른", "빠르게", "빨리", "재빨리")
SLOW_WORDS = ("slow", "slowly", "gentle", "gently", "smooth", "smoothly", "느린", "느리게", "천천히", "부드럽게", "살짝")


def _cam_key(s: str) -> str:
    """'Push-In', 'pushin' and '푸시인' all read the same."""
    return re.sub(r"[\s\-_.·]+", "", s.lower())


_CAM_INDEX = {_cam_key(w): k for k, words in CAMERA_WORDS.items() for w in [k] + words}


def read_camera(words: str) -> tuple[str, str | None]:
    """(move, speed) from what a person typed after '//': the studio's names, common English and Korean names, with
    a speed word or not ('slow push in', '천천히 줌인', 'fast dolly in'). Raises with the closest move on a miss."""
    import difflib
    raw = words.strip()
    if not raw:
        return "Push in", None
    low = raw.lower()
    speed = None
    for w in FAST_WORDS + SLOW_WORDS:
        if re.search(rf"(?<![a-z가-힣]){re.escape(w)}(?![a-z])", low):
            speed = "fast" if w in FAST_WORDS else speed
            low = re.sub(rf"(?<![a-z가-힣]){re.escape(w)}(?![a-z])", " ", low)
    key = _cam_key(low)
    if key in _CAM_INDEX:
        return _CAM_INDEX[key], speed
    if key in CAMERA_ASK:
        raise ValueError(CAMERA_ASK[key])
    near = difflib.get_close_matches(key, list(_CAM_INDEX), n=1, cutoff=0.75)
    hint = f" Did you mean {_CAM_INDEX[near[0]]}?" if near else ""
    raise ValueError(f"Unknown camera move \"{raw[:30]}\".{hint} Use one of: {', '.join(CAMERA)}.")


def camera_line(sh: dict) -> str:
    """The camera sentence for the video model, at the shot's speed."""
    line = CAMERA[sh["camera"]]
    if sh.get("speed") == "fast":
        line = line.replace("slowly and smoothly", "quickly").replace(" slowly", " quickly").replace("Gentle handheld", "Energetic handheld")
    return line


SHOT_RATIOS = {"Vertical 9:16": ("720:1280", "9:16"), "Square 1:1": ("960:960", "1:1"), "Wide 16:9": ("1280:720", "16:9")}
HOLD_STILL = ("The product keeps exactly its shape, parts, colours and proportions in every frame: nothing bends, melts, "
              "stretches, merges, appears or disappears. Hands keep five fingers.")


SHOT_RULES = [
    (r"\b(hang\w*|dangl\w*|undone|unfastened|loose)\b",
     "Describing loose or hanging hardware makes the model invent it (a hanging U-shaped loop, 2026-12-08). Say what "
     "happens and let the open-product photo show the hardware."),
    # the verb only: "close-up of the latch" and "closed, latch fastened" describe one moment (2026-12-08)
    (r"\b(closes|closing|close (the|its|it))\b.{0,40}\b(fasten\w*|lock\w*|latch\w*|clasp\w*)\b",
     "One still can't both close and fasten: it shows a half-closed lid with the latch done up. Make the still the "
     "closed lid, the latch already fastened, the hand resting on it (a clip can't animate the press either)."),
    # camera angle words only: "lit from the side" is light, not where the camera stands. Any shot size: a medium
    # "side view" showed the latch at an angle and it grew a hinge column too (2026-12-09)
    (r"\b(three-quarter|3/4|at an angle|angled|side view|in profile|oblique)\b",
     "Seen from an angle, hardware known only from straight-on photos gets invented sides: a latch seen at an angle "
     "grew a hinge column, twice (2026-12-09). Show the hardware straight on, or turn it out of view (the plain side "
     "of the product)."),
    (r"\b(then|after that|and then|before)\b",
     "A still shows one moment. Split a sequence of actions into separate shots."),
    (r"\b(press\w*|push\w*|snap\w*|click\w*|turn\w*|twist\w*|clip\w*|unclip\w*|fasten\w*|unfasten\w*|flip\w*)\b.{0,40}"
     r"\b(latch\w*|clasp\w*|buckle\w*|zip\w*|button\w*|lock|hinge\w*|switch\w*)\b",
     "AI video can't work small mechanisms: a hand 'pressing the latch' slid the whole latch as one block "
     "(2026-12-08). Let the hand rest still on the fastened latch, or cut from open to closed; don't ask the clip "
     "to move the hardware."),
    # the action words only: "drop\w*" also took "the dropper" (a serum bottle's part) and "tips" took "brush tips"
    # (2026-12-11)
    (r"\b(drop|drops|dropped|dropping|toss|tosses|tossed|tossing|throw|throws|threw|thrown|throwing|lets? go|"
     r"falls?|fell|tips over|tipped over|tipping over)\b",
     "Dropped or tossed small objects stick to the fingers or float in AI video: a car key hung under the fingers "
     "(2026-12-08). Start with the object already in place, or have the hand lower it all the way down and set it "
     "down before letting go."),
]
# shot words that put a hand at work in the clip: the motion check can't judge physics, so a person must watch it
HAND_ACTION = re.compile(r"\b(hands?|fingers?|arms?|man|woman|person|someone)\b", re.I)
VIDEO_PHYSICS = ("Real-world physics: anything held stays in the fingers until it is set down on a surface; nothing "
                 "floats, hovers or sticks to a hand. Hands and arms enter and leave from the edge of the frame and "
                 "never appear, vanish or multiply. The product's hardware stays exactly as in the first frame unless "
                 "the shot says it moves.")
CARD_PARTS = ("latch", "clasp", "lid", "lining", "hinge", "zip", "strap", "handle", "button", "buckle", "cap", "drawer")


def _video_prompt(sh: dict, f: dict) -> str:
    """What the video model gets for one shot: the action, the camera, shape and physics rules, and the card's facts
    about the parts the shot names (the latch's two halves were never sent to the video model, 2026-12-08)."""
    name = direction.bare(f["product_name"])
    card = products.get(f.get("product_card"))
    said = direction.en_hints(sh["text"]).lower()
    facts = [x.rstrip(".") for x in (card or {}).get("facts") or [] if any(p in said and p in x.lower() for p in CARD_PARTS)]
    bits = [f"{sh['text']} The {name}.", camera_line(sh), HOLD_STILL]
    if HAND_ACTION.search(direction.en_hints(sh["text"])):
        bits.append(VIDEO_PHYSICS)
    # within the video model's limit: longer card facts made the prompt 1000+ characters and every clip of a
    # storyboard was refused (2026-12-09). The facts go last first, the action, camera and shape rules never
    while facts and len(" ".join(bits + ["The real product: " + "; ".join(facts) + "."])) > VIDEO_PROMPT_MAX:
        facts.pop()
    if facts:
        bits.append("The real product: " + "; ".join(facts) + ".")
    # what the name says (a matte body, gold only on the rim), when there is room: a clip can drift too
    named = products.from_name(f.get("product_name"))
    if named and len(" ".join(bits + [named])) <= VIDEO_PROMPT_MAX:
        bits.append(named)
    return " ".join(bits)[:VIDEO_PROMPT_MAX]


VIDEO_PROMPT_MAX = 980     # the video models take 1000 characters; keep a margin


OPEN_RX = re.compile(r"\b(open\w*|inside|into the|drops?|puts?|places?|takes? out|lid (stands|is) up)\b", re.I)
CLOSED_RX = re.compile(r"\b(closed|shut|fasten\w*|latch\w*|locks?|locked|clasp\w*)\b", re.I)


def shot_state(text: str) -> str | None:
    """'open', 'closed' or None, from what the shot says happens."""
    text = direction.en_hints(text)
    o, c = bool(OPEN_RX.search(text)), bool(CLOSED_RX.search(text))
    if o and not re.search(r"\b(closed|shut)\b", text, re.I):
        return "open"
    if c:
        return "closed"
    return None


def _state_photos(card: dict | None, state: str) -> list[dict]:
    """The card's close-ups of the product in this state ('box closed', 'latch, closed'...)."""
    return [p for p in (card or {}).get("photos", []) if re.search(rf"\b{state}\b", p["part"], re.I)]


def _shot_state(text: str, card: dict | None) -> str | None:
    """A shot that doesn't say the product is open shows it closed, when the card has closed photos. A lid macro that
    said neither was sent the open-box photo, whose lid clasp faces up, and came back with a second latch on the lid
    (2026-12-09)."""
    return shot_state(text) or ("closed" if _state_photos(card, "closed") else None)


PLACE_LIT = 0.25       # share of a still's pixels brighter than black: below it there is no room to copy


def _place(i: int, f: dict) -> str | None:
    """The first still as the place reference (room, table, light) for shot i, if it shows a place. A near-black
    first still (light catching only the lid's edge) was sent as the place, and the model invented a wooden table and
    a grey wall for two of the black-studio shots (2026-12-09)."""
    if i <= 0:
        return None
    key = (f["_shots"][0] or {}).get("key")
    path = _asset_path(key)
    if not path:
        return key
    try:
        import numpy as np
        from PIL import Image
        g = np.asarray(Image.open(path).convert("L").resize((96, 96)))
        return key if float((g > 40).mean()) >= PLACE_LIT else None
    except Exception:  # noqa: BLE001 - an unreadable still is still a reference
        return key


def shot_warnings(text: str) -> list[str]:
    """Wording that makes still pictures go wrong, learnt from real failures."""
    t = direction.en_hints(text)
    return [why for rx, why in SHOT_RULES if re.search(rx, t, re.I)]


def parse_shots(text: str) -> list[dict]:
    """One shot per line: 'what happens // camera move'. The camera move is optional (default Push in)."""
    out = []
    for line in _lines(text)[:8]:
        what, _, cam = line.partition("//")
        try:
            cam, speed = read_camera(cam)
        except ValueError as e:
            raise ValueError(f"{e} (in \"{line.strip()[:60]}\")") from e
        if what.strip():
            sh = {"text": what.strip(), "camera": cam, "warnings": shot_warnings(what)}
            if speed:
                sh["speed"] = speed
            out.append(sh)
    return out


# how a film is cut means nothing to a still picture; an ad's copied structure put it in the look (2026-12-09)
PACE = re.compile(r"[;,]?\s*\b(fast|steady|slow)\b[^;]*?\b(cutting|shots)\b[^;]*", re.I)


def _keyframe_prompt(i: int, f: dict, brand: dict) -> str:
    sh = f["_shots"][i]
    name = direction.bare(f["product_name"])         # "It shows the a teal mug" (2026-12-09)
    people = listing.people_prompt(brand) if not f.get("people") else f["people"].strip().rstrip(".") + "."
    look = (f.get("look") or brand.get("scene_look") or LISTING_LOOK).strip().rstrip(".") + "."
    card = products.get(f.get("product_card"))
    head = (f"The opening frame of a film shot, one single photograph, no text: {sh['text']} It shows the {name}, "
            f"exactly the product in the reference, composed so the camera can move ({sh['camera'].lower()}).")
    if fr := direction.framing(sh["text"]):      # without a size every still came out the same mid-shot (2026-12-08)
        head += " " + fr
    if card and card.get("photos") and direction.shot_size(sh["text"]) in ("close", "detail"):
        # the model only knows a part from its close-up: seen from another angle it invented a hinge column and a
        # block-thick latch (2026-12-09)
        head += (" Show any part that has a close-up reference photo from that photo's straight-on angle, so its shape "
                 "is copied, not imagined.")
    state = _shot_state(sh["text"], card)
    main_open = f.get("product_photo") in {p["asset"] for p in _state_photos(card, "open")}
    if state == "closed":
        # in general words: "the latch is fastened" asked a jar or a zipped bag for a latch it doesn't have
        head += (" In this shot the product is fully closed, exactly as in the closed product photos: no gap where it "
                 "opens, nothing of the inside shows, and any fastening is done up as in those photos."
                 + (" The main product photo shows it open; do not copy its open state." if main_open else ""))
    elif state == "open":
        head += " In this shot the product is open, exactly as in the open product photo; its hardware stays as in that photo."
    pr = f.get("person_ref") and f.get("person_ref") != sh.get("key")    # never a shot's own still as its reference
    person = ("Any hands or arms belong to the same person as in the person reference photo: same skin and sleeves "
              "(or bare forearm), wearing exactly what they wear there." if pr else "")
    place = _place(i, f)
    if place:
        person += (" Unless this shot clearly happens somewhere else, it is the same room, the same table "
                   "surface and the same light as the place reference photo. Take only the room, surface and light from "
                   "it: this shot has its own camera distance and angle, never the place photo's framing.")
    # with a person reference the photo shows who it is, so the written people line goes first when space runs out
    # the look is what the person asked for: never dropped for length. It was ranked below the lessons and dropped
    # from all 8 stills of a black-studio storyboard, which then came back on a wooden table and before a wall (2026-12-09)
    # lessons that can't apply to this picture make room for those that can (the prompt is full with a real card)
    skip = ((() if pr or router.HANDS.search(sh["text"]) else ("hands",))
            + (("open-state", "state-physics") if state == "closed" else ()))      # the closed sentence above says it
    look = PACE.sub("", look).strip().rstrip(";,").rstrip(".") + "."
    return _fit_prompt([(0, head), (0, look), (4 if pr else 2, people), (1, lessons.guards(f.get("product_card"), skip, _about(f))), (0, person),
                        (0, products.facts_for(card, f.get("product_name"), with_refs=_sent_parts(i, f, card) if card else None,
                                               closed=state == "closed"))])


def _sent_parts(i: int, f: dict, card: dict) -> list[dict]:
    """The card's part photos as they are actually sent with shot i, under the tags they are sent with. The prompt
    listed "part2 = box open, lid up" while closed shots were sent no open photo and other tags (2026-12-09)."""
    parts = {p["asset"]: p["part"] for p in card.get("photos", [])}
    return [{"tag": r["tag"], "part": parts[r["asset"]]} for r in _keyframe_refs(i, f) if r["asset"] in parts]


def _keyframe_refs(i: int, f: dict) -> list[dict]:
    """Product references in the state the shot shows: a closed shot leads with closed-state photos and leaves out
    open ones (an open photo taught the model a raised lining and a split latch, 2026-12-08)."""
    sh = f["_shots"][i]
    card = products.get(f.get("product_card"))
    state = _shot_state(sh["text"], card)
    other = {"open": "closed", "closed": "open"}.get(state)
    same = _state_photos(card, state) if state else []
    opposite = {p["asset"] for p in _state_photos(card, other)} if other else set()
    main_is_opposite = f["product_photo"] in opposite
    same = [p for p in same if p["asset"] != f["product_photo"]]
    whole = [p for p in same if products.is_whole(p["part"])]
    lead = [{"asset": p["asset"], "tag": "product" if n == 0 and main_is_opposite and whole else f"state{n + 1}", "person": False}
            for n, p in enumerate(whole + [p for p in same if p not in whole])]
    if main_is_opposite and whole:
        refs = lead                      # a whole photo in the right state replaces the opposite-state main photo
    elif main_is_opposite:               # only close-ups of this state: keep the main photo for the overall look, after them
        refs = lead + [{"asset": f["product_photo"], "tag": "product_other_state", "person": False}]
    else:
        refs = [{"asset": f["product_photo"], "tag": "product", "person": False}] + lead
    seen = {r["asset"] for r in refs}
    refs += [{"asset": r["asset"], "tag": r["tag"], "person": False} for r in products.refs(card)
             if r["asset"] not in seen and r["asset"] not in opposite]
    pr = f.get("person_ref")
    if pr and pr != sh.get("key"):
        refs.append({"asset": pr, "tag": "person", "person": True})
    place = _place(i, f)
    if place and place not in (pr, sh.get("key")):      # the first still sets the room, table and light for the rest
        refs.append({"asset": place, "tag": "place", "person": True})
    return refs


async def run_storyboard(ctx: Ctx, f: dict) -> None:
    shots = parse_shots(f.get("shots"))
    if not shots:
        raise ValueError("Write at least one shot.")
    f["_shots"] = [{**sh, "key": None, "takes": [], "approved": False, "videos": [], "video": None} for sh in shots]
    brand, _ = ctx.act["brand"](f.get("brand_kit"))
    _, aspect = SHOT_RATIOS.get(f.get("ratio") or "Vertical 9:16", SHOT_RATIOS["Vertical 9:16"])
    warn = [f"Shot {i + 1}: {w}" for i, sh in enumerate(shots) for w in sh["warnings"]]
    if warn:
        s = ctx.step("Check the shot wording")
        ctx.done(s, " | ".join(warn))
    s = ctx.step(f"{len(shots)} keyframe(s): stills first, motion only after you approve them")
    # the first still sets the room, table and light: make it first, then the rest with it as a reference
    precheck([_keyframe_prompt(i, f, brand) for i in range(len(shots))])   # every shot before the first is paid for
    first = ctx.add_job(s, await ctx.act["images"](_keyframe_prompt(0, f, brand), refs=_keyframe_refs(0, f), aspect=aspect,
                                                    project_code=f.get("project_code", ""), board=f.get("board") or None))
    (first,) = await ctx.wait([first["id"]])
    f["_shots"][0]["key"] = first["inputs"]["result_asset"]["id"]
    jobs = []
    for i in range(1, len(shots)):
        j = ctx.add_job(s, await ctx.act["images"](_keyframe_prompt(i, f, brand), refs=_keyframe_refs(i, f), aspect=aspect,
                                                    project_code=f.get("project_code", ""), board=f.get("board") or None))
        jobs.append(j)
    done = [first] + (await ctx.wait([j["id"] for j in jobs]) if jobs else [])
    use_claude = _auto_claude()
    echoes = []
    for i, j in enumerate(done):
        aid = j["inputs"]["result_asset"]["id"]
        f["_shots"][i]["key"] = aid
        f["_shots"][i]["takes"] = [aid]
        if i and await asyncio.to_thread(recipes._flag_echo, aid, f):
            echoes.append(i + 1)
        f["_shots"][i]["found"] = await asyncio.to_thread(recipes.auto_mark, aid, f["product_photo"], f["product_name"].strip(), use_claude)
        metrics.log("made", rid=ctx.run["id"], key=f"shot{i}", asset=aid, **metrics.job_info(j["id"]), source="keyframe", used=True)
    # the first keyframe sets the person for the rest, when a shot shows one: a near-black product macro became the
    # "person" reference for every remake of a storyboard with no people in it (2026-12-09)
    if not f.get("person_ref") and f["_shots"] and any(router.HANDS.search(sh["text"]) for sh in f["_shots"]):
        f["person_ref"] = f["_shots"][0]["key"]
    ctx.save()
    ctx.done(s, "Review the keyframes: pick, remake or approve each one, then animate the approved shots."
             + (f" Shot {', '.join(map(str, echoes))} came back as a copy of the first still: make another still for it."
                if echoes else ""))


def _asset_path(aid: str | None) -> str | None:
    try:
        return assets.get(aid)["path"] if aid else None
    except Exception:  # noqa: BLE001
        return None


ECHO_LIMIT = 4.0      # mean grey difference: a model echoing a reference is ~1; different shots in one room are 7+


def _flag_echo(aid: str, f: dict) -> bool:
    """A still that is a copy of the first shot's still (its place reference) or the person reference is kept but
    marked failed, so it can't be approved by mistake. A medium shot came back 1.3 grey levels from the wide shot it
    was given as the place reference (2026-12-08); the copy check had gone with the near-copy filter."""
    first = (f.get("_shots") or [{}])[0].get("key")
    for ref in {first, f.get("person_ref")} - {None, aid}:
        try:
            if regions.near_copy(assets.get(aid)["path"], assets.get(ref)["path"], limit=ECHO_LIMIT):
                review.mark(aid, False, "A copy of the first shot's still (its place reference), not a new picture. "
                                        "Make another still for this shot.", by="echo-check")
                return True
        except Exception:  # noqa: BLE001 - a missing file is no reason to stop
            continue
    return False


def auto_mark(asset_id: str, product_photo: str, name: str, use_claude: bool) -> dict:
    """Find the product in a still: locally first (free), then Claude when allowed (about $0.02); never over a
    person's mark. Returns what happened."""
    if review.box_source(asset_id) == "person":
        return {"by": "person"}
    scene = Path(assets.get(asset_id)["path"])
    r = locate.find(Path(assets.get(product_photo)["path"]), scene)
    if r["sure"]:
        review.mark_box(asset_id, r["box"], by="auto-local")
        return {"by": "auto-local", "why": r["why"]}
    b = depth.find_in_studio(scene)      # dark studio stills: the nearest lit object (photo matching found none)
    if b:
        review.mark_box(asset_id, list(b), by="auto-local")
        return {"by": "auto-local", "why": "Found as the nearest lit object in a dark studio. Check it, and correct it if it's off."}
    if use_claude and review.available():
        b = review.locate(scene, Path(assets.get(product_photo)["path"]), name)
        if b:
            review.mark_box(asset_id, list(b), by="auto-claude")
            return {"by": "auto-claude", "why": "Found by Claude. Check it, and correct it if it's off."}
    return {"by": None, "why": r["why"]}


def _auto_claude() -> bool:
    brand, _ = ACT["brand"]()
    return bool(brand.get("auto_review"))       # the person already agreed to automatic Claude checks


def _shot(run: dict, i: int) -> dict:
    sh = (run["fields"].get("_shots") or [])
    if run["recipe"] != "storyboard_film" or not 0 <= i < len(sh):
        raise ValueError("No such shot.")
    return sh[i]


@_once(lambda rid, i, *a, **k: f"keyframes:{i}")
async def new_keyframes(rid: str, i: int, count: int = 1) -> dict:
    """More keyframe takes for one shot (about 7 credits each). They wait to be picked."""
    run = get_run(rid)
    f = run["fields"]
    _shot(run, i)
    if (f.get("_kbusy") or {}).get(str(i)):
        raise ValueError("Keyframes for this shot are already being made.")
    count = max(1, min(4, int(count)))
    _check_credits(count * SCENE_CREDITS)
    brand, _ = ACT["brand"](f.get("brand_kit"))
    _, aspect = SHOT_RATIOS.get(f.get("ratio") or "Vertical 9:16", SHOT_RATIOS["Vertical 9:16"])
    jobs = [await ACT["images"](_keyframe_prompt(i, f, brand), refs=_keyframe_refs(i, f), aspect=aspect,
                                project_code=f.get("project_code", ""), board=f.get("board") or None) for _ in range(count)]
    with _run_lock(rid):
        run = get_run(rid)
        run["fields"].setdefault("_kbusy", {})[str(i)] = [j["id"] for j in jobs]
        run["error"] = None
        _save(run)
    t = asyncio.create_task(_collect_keyframes(rid, i, [j["id"] for j in jobs]))
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)
    return get_run(rid)


def _review_keyframe(f: dict, i: int, aid: str) -> dict | None:
    """A new still checked against the real product and the shot (Claude), when the brand kit turns automatic
    checks on and Claude is set up; None otherwise."""
    brand, _ = ACT["brand"](f.get("brand_kit"))
    if not (brand.get("auto_review") and review.available()):
        return None
    pid = f.get("product_card")
    try:
        return review.review(aid, f.get("product_photo"), products.get(pid), pid, f["_shots"][i]["text"], f.get("person_ref"))
    except (RuntimeError, ValueError) as e:
        return {"verdict": None, "summary": str(e)}


async def _collect_keyframes(rid: str, i: int, job_ids: list[str], retry: bool = False) -> None:
    waited, done = 0, []
    while waited < 1800:
        done = [store.get_job(j) for j in job_ids]
        if all(j and j["status"] in ("succeeded", "failed", "cancelled") for j in done):
            break
        await asyncio.sleep(recipes.POLL)
        waited += recipes.POLL
    got = []
    for j in done:
        if j and j["status"] == "succeeded":
            aid = j["inputs"]["result_asset"]["id"]
            got.append(aid)
            metrics.log("made", rid=rid, key=f"shot{i}", asset=aid, **metrics.job_info(j["id"]), source="keyframe")
    # the checks run before the run is locked: awaiting them while holding the (thread) lock froze the whole server
    # when three shots were remade at once, since the next shot's collector blocked the event loop on it (2026-12-09)
    f = get_run(rid)["fields"]
    for aid in got:
        if i:
            await asyncio.to_thread(recipes._flag_echo, aid, f)
        await asyncio.to_thread(recipes.auto_mark, aid, f["product_photo"], f["product_name"].strip(), _auto_claude())
    verdicts = {aid: await asyncio.to_thread(recipes._review_keyframe, f, i, aid) for aid in got}
    failed_all = bool(got) and all((v or {}).get("verdict") == "fail" for v in verdicts.values())
    brand, _ = ACT["brand"](f.get("brand_kit"))
    if failed_all and not retry and brand.get("auto_retry"):
        # every new still failed its check: made once more, kept with the others for the person to pick (2026-12-11)
        try:
            _check_credits(SCENE_CREDITS)
            _, aspect = SHOT_RATIOS.get(f.get("ratio") or "Vertical 9:16", SHOT_RATIOS["Vertical 9:16"])
            j = await ACT["images"](_keyframe_prompt(i, f, brand), refs=_keyframe_refs(i, f), aspect=aspect,
                                    project_code=f.get("project_code", ""), board=f.get("board") or None)
            t = asyncio.create_task(_collect_keyframes(rid, i, [j["id"]], retry=True))
            _tasks.add(t)
            t.add_done_callback(_tasks.discard)
            job_ids = [j["id"]]
        except ValueError as e:
            failed_all, job_ids = False, []
            with _run_lock(rid):
                run = get_run(rid)
                run["error"] = f"The new still failed its check and couldn't be made again: {e}"[:300]
                _save(run)
        else:
            with _run_lock(rid):
                run = get_run(rid)
                f2 = run["fields"]
                f2.setdefault("_kbusy", {})[str(i)] = job_ids
                for aid in got:
                    if aid not in f2["_shots"][i]["takes"]:
                        f2["_shots"][i]["takes"].append(aid)
                f2["_shots"][i].setdefault("checks", {}).update({a: v for a, v in verdicts.items() if v})
                run["error"] = "The new still failed its check; making it once more."
                _save(run)
            return
    with _run_lock(rid):
        run = get_run(rid)
        f = run["fields"]
        f.setdefault("_kbusy", {}).pop(str(i), None)
        sh = f["_shots"][i]
        # every paid still is kept for the person to judge. Comparing with the shot's old still threw away 3 of 4
        # good new stills (2026-12-08): shots in the same room differ by only 7-13 grey levels, under the copy limit
        for aid in got:
            if aid not in sh["takes"]:
                sh["takes"].append(aid)
        sh.setdefault("checks", {}).update({a: v for a, v in verdicts.items() if v})
        if not got:
            run["error"] = "None of the new keyframes came through."
        _save(run)


def find_product(rid: str, i: int) -> dict:
    """Find the product in a shot's still with Claude (about $0.02), when the local match wasn't sure."""
    run = get_run(rid)
    sh = _shot(run, i)
    if not review.available():
        raise ValueError("Finding the product with Claude needs Claude on this computer; mark it by hand meanwhile.")
    r = recipes.auto_mark(sh["key"], run["fields"]["product_photo"], run["fields"]["product_name"].strip(), True)
    if not r.get("by"):
        raise ValueError("Claude couldn't find the product either; mark it by hand.")
    return get_run(rid)


def clear_interrupted(limit: int = 500) -> list[str]:
    """After a restart: what was mid-way in memory is gone, so its marks are cleared and the run says so. Scene and
    ad-scene marks, a listing video being made, voice and music being mixed, and a template still running stayed
    "being made" for good: the scene couldn't be made again or undone (2026-12-11). Storyboard stills are waited for
    again (resume_collectors), so those marks stay."""
    fixed = []
    for run in list_runs(limit):
        f = run.get("fields") or {}
        hit = []
        for k in ("_busy", "_ad_busy"):
            if f.get(k):
                hit.append(k)
        if f.get("_video_busy"):
            hit.append("_video_busy")
        if (f.get("_finish") or {}).get("status") == "running":
            hit.append("_finish")
        if not hit and run.get("status") != "running":
            continue
        with _run_lock(run["id"]):
            r = get_run(run["id"])
            g = r["fields"]
            for k in ("_busy", "_ad_busy"):
                g.pop(k, None)
            g.pop("_video_busy", None)
            if (g.get("_finish") or {}).get("status") == "running":
                g["_finish"] = {**g["_finish"], "status": "failed", "error": "Stopped by a restart. Make it again."}
            if r.get("status") == "running":
                r["status"] = "failed"
                r["error"] = "Stopped by a restart before it finished. Run the step again."
            _save(r)
        fixed.append(run["id"])
    return fixed


def resume_collectors(limit: int = 200) -> int:
    """After a restart, wait again for stills a storyboard was still waiting for. A restart lost the waiting, so
    paid stills never joined their shots and the shots stayed 'being made' for good (2026-12-09)."""
    n = 0
    for run in list_runs(limit):
        for k, ids in ((run.get("fields") or {}).get("_kbusy") or {}).items():
            jobs = [store.get_job(j) for j in ids]
            fix = len(ids) == 1 and jobs[0] and jobs[0]["task_type"] != "image_gen"
            coro = _collect_shot_fix(run["id"], int(k), ids[0]) if fix else _collect_keyframes(run["id"], int(k), ids)
            t = asyncio.create_task(coro)
            _tasks.add(t)
            t.add_done_callback(_tasks.discard)
            n += 1
    return n


def track_shot_fix(rid: str, i: int, job_id: str) -> dict:
    """Wait for a partial fix of a shot's still; the result joins the takes to be picked (never swapped in)."""
    _shot(get_run(rid), i)
    with _run_lock(rid):
        run = get_run(rid)
        run["fields"].setdefault("_kbusy", {})[str(i)] = [job_id]
        _save(run)
    t = asyncio.create_task(_collect_shot_fix(rid, i, job_id))
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)
    return get_run(rid)


async def _collect_shot_fix(rid: str, i: int, job_id: str) -> None:
    waited, j = 0, None
    while waited < 1800:
        j = store.get_job(job_id)
        if j and j["status"] in ("succeeded", "failed", "cancelled"):
            break
        await asyncio.sleep(recipes.POLL)
        waited += recipes.POLL
    with _run_lock(rid):
        run = get_run(rid)
        run["fields"].setdefault("_kbusy", {}).pop(str(i), None)
        if j and j["status"] == "succeeded":
            aid = j["inputs"]["result_asset"]["id"]
            run["fields"]["_shots"][i]["takes"].append(aid)
            metrics.log("fixed", rid=rid, key=f"shot{i}", asset=None, **metrics.job_info(job_id), source="fix")
        else:
            run["error"] = f"The fix didn't come through: {(j or {}).get('error') or (j or {}).get('status')}"
        _save(run)


SHOT_MAX = 8
SHOTS_BUSY = "Wait until the stills and clips being made are done; then shots can be added, moved or removed."


def _shots_idle(f: dict) -> None:
    """Stills and clips being made are filed under their shot's place: moving shots meanwhile would file them under
    the wrong one."""
    if any((f.get("_kbusy") or {}).values()) or f.get("_video_busy") or any(
            v.get("status") == "running" for sh in f.get("_shots") or [] for v in sh.get("videos") or []):
        raise ValueError(SHOTS_BUSY)


def edit_shots(rid: str, op: str, i: int | None = None, to: int | None = None, text: str | None = None,
               camera: str | None = None) -> dict:
    """Add, duplicate, move or remove a shot (and bring the last removed one back), free. A client asking for a fourth
    shot meant a new run and paying for every still again (2026-12-12). Stills and clips stay with their shot; a new
    shot has no still until one is made for it (priced then). The shot list, lengths and fades follow the new order."""
    import copy
    with _run_lock(rid):
        run = get_run(rid)
        if run["recipe"] != "storyboard_film":
            raise ValueError("No such shot.")
        f = run["fields"]
        _shots_idle(f)
        shots = f.setdefault("_shots", [])
        n = len(shots)
        order: list = list(range(n))           # for each new place, the shot's old place (None: new)
        length_of_new = None
        if op in ("add", "undo_remove") and n >= SHOT_MAX:
            raise ValueError(f"A storyboard holds up to {SHOT_MAX} shots.")
        if op == "add":
            words = (text or "").strip()
            if not words:
                raise ValueError("Say what happens in the new shot.")
            cam, speed = read_camera(camera or "")
            sh = {"text": words[:400], "camera": cam, "warnings": shot_warnings(words), "key": None, "takes": [],
                  "approved": False, "videos": [], "video": None}
            if speed:
                sh["speed"] = speed
            at = n if to is None else max(0, min(n, int(to)))
            shots.insert(at, sh)
            order.insert(at, None)
        elif op == "duplicate":
            if n >= SHOT_MAX:
                raise ValueError(f"A storyboard holds up to {SHOT_MAX} shots.")
            src = _shot(run, i)
            twin = copy.deepcopy(src)                          # the same still, to try another move or length
            twin.update(videos=[], video=None, approved=False)
            shots.insert(i + 1, twin)
            order.insert(i + 1, i)
        elif op == "remove":
            _shot(run, i)
            if n <= 1:
                raise ValueError("A storyboard keeps at least one shot.")
            lens = f.get("shot_lengths") if isinstance(f.get("shot_lengths"), list) else []
            fades = f.get("shot_fades") if isinstance(f.get("shot_fades"), list) else []
            f.setdefault("_removed", []).append({"shot": shots[i], "at": i, "t": time.time(),
                                                 "length": lens[i] if i < len(lens) else None,
                                                 "fade": fades[i] if i < len(fades) else None})
            f["_removed"] = f["_removed"][-10:]
            del shots[i]
            del order[i]
        elif op == "undo_remove":
            if not f.get("_removed"):
                raise ValueError("Nothing to bring back.")
            r = f["_removed"].pop()
            at = min(r["at"], n)
            shots.insert(at, r["shot"])
            order.insert(at, None)
            length_of_new = (at, r.get("length"), r.get("fade"))
        elif op == "move":
            _shot(run, i)
            to = max(0, min(n - 1, int(to if to is not None else i)))
            shots.insert(to, shots.pop(i))
            order.insert(to, order.pop(i))
        else:
            raise ValueError("Unknown change.")
        default = float(f.get("shot_seconds") or 4)
        for k, blank in (("shot_lengths", default), ("shot_fades", "")):
            old = f.get(k)
            if isinstance(old, list) and old:
                f[k] = [old[o] if o is not None and o < len(old) else blank for o in order]
                if length_of_new and length_of_new[1 if k == "shot_lengths" else 2] is not None:
                    f[k][length_of_new[0]] = length_of_new[1 if k == "shot_lengths" else 2]
        f["shots"] = "\n".join(f"{sh['text']} // {sh['camera']}" for sh in shots)
        f["_film"] = None                                  # the joined film no longer matches the shots
        _save(run)
    return get_run(rid)


def shot_update(rid: str, i: int, pick: str | None = None, approve: bool | None = None, camera: str | None = None,
                video: str | None = None, text: str | None = None) -> dict:
    """Pick a keyframe, approve it, change the camera move or pick a video take. Free."""
    with _run_lock(rid):
        run = get_run(rid)
        sh = _shot(run, i)
        if pick is not None:
            if pick not in sh["takes"]:
                raise ValueError("That keyframe isn't one of this shot's.")
            if pick != sh["key"]:
                sh["key"], sh["approved"], sh["video"] = pick, False, None
                metrics.log("used", rid=rid, key=f"shot{i}", asset=pick)
        if text is not None and text.strip() and text.strip() != sh["text"]:
            sh["text"], sh["warnings"], sh["approved"] = text.strip()[:400], shot_warnings(text), False
        if camera is not None:
            if not camera.strip():
                raise ValueError("Unknown camera move.")
            camera, _ = read_camera(camera)
            if camera != sh["camera"]:
                sh["camera"], sh["video"] = camera, None
        if approve is not None:
            if approve and not sh.get("key"):
                raise ValueError("Make a still for this shot first.")
            if approve and (review.get(sh["key"]) or {}).get("verdict") == "fail":
                raise ValueError("This keyframe failed its check; pick or make another one first.")
            sh["approved"] = bool(approve)
        if video is not None:
            if video not in [v["job"] for v in sh["videos"]]:
                raise ValueError("That clip isn't one of this shot's.")
            sh["video"] = video
        _save(run)
    return get_run(rid)


def _animate_plan(run: dict, only: list[int] | None = None) -> list[int]:
    """Approved shots with no clip yet; or, when asked for, more clips for chosen approved shots."""
    _refresh_videos(run)
    shots = run["fields"].get("_shots") or []
    if only is not None:
        return [i for i in only if 0 <= i < len(shots) and shots[i]["approved"]
                and not any(v.get("status") == "running" for v in shots[i]["videos"])]
    return [i for i, sh in enumerate(shots) if sh["approved"] and not sh["videos"]]


FREE_WHY = ("Free: the approved still is moved like a camera, so the product can't change; nothing in the picture "
            "moves by itself.")


FILM_CUT = 0.0          # storyboard films are joined with straight cuts


def _shot_route(f: dict, sh: dict) -> dict:
    """The model for one shot, chosen from what it needs (app/router.py). Falls back to the default model."""
    secs = int(f.get("shot_seconds") or 5)
    ratio, _ = SHOT_RATIOS.get(f.get("ratio") or "Vertical 9:16", SHOT_RATIOS["Vertical 9:16"])
    if f.get("video_priority") == "free":       # the approved still, moved like a camera here: no credits
        o = {"provider": "still", "name": "Camera move on the still (free, made here)", "model": "still-move",
             "seconds": secs, "ratio": ratio, "audio": False, "credits": 0}
        return {"pick": o, "runner_up": None, "why": FREE_WHY, "why_parts": [FREE_WHY]}
    if "route" in ACT:
        return ACT["route"](sh["text"], sh["camera"], secs, ratio, f.get("video_priority") or "balanced")
    per = ACT["video_credits"](secs) if "video_credits" in ACT else secs * 12
    model = ACT["video_model"]() if "video_model" in ACT else ""
    o = {"provider": "auto", "name": model, "model": model, "seconds": secs, "ratio": ratio, "audio": None, "credits": per}
    return {"pick": o, "runner_up": None, "why": "", "why_parts": []}


QUOTE_NONE_APPROVED = "Approve stills to animate them."
QUOTE_ALL_DONE = "Every approved shot has a clip. For another, use Another clip on that shot."


def animate_quote(rid: str, takes: int = 1, only: list[int] | None = None, compare: bool = False,
                  priority: str | None = None) -> dict:
    """What animating costs, shot by shot: the model each shot gets and why. With compare, each shot also gets
    one clip on the runner-up model, to see side by side which does the shot better."""
    run = get_run(rid)
    f = {**run["fields"], **({"video_priority": priority} if priority else {})}
    todo = _animate_plan(run, only)
    secs = int(f.get("shot_seconds") or 5)
    table = motion_stats.stats()
    shots = f.get("_shots") or []
    plan, warnings, total = [], [], 0.0
    for i in todo:
        r = _shot_route(f, shots[i])
        o, alt = r["pick"], r.get("runner_up") if compare else None
        cost = o["credits"] * takes + (alt["credits"] if alt else 0)
        total += cost
        plan.append({"shot": i + 1, "model": o["name"], "provider": o["provider"], "seconds": o["seconds"],
                     "credits": round(cost, 1), "why": r["why"], "why_parts": r.get("why_parts") or [],
                     "compare": alt["name"] if alt else None})
        if a := motion_stats.advice(o["model"], shots[i]["camera"], table):
            warnings.append({"shot": i + 1, **a})
        warnings += [{"shot": i + 1, "text": w} for w in shot_warnings(shots[i]["text"])]   # spent credits on these once
        # what the prompt checks would stop at the send, shown before the button is pressed
        from .. import promptlint
        warnings += [{"shot": i + 1, "text": w} for w in promptlint.check(_video_prompt(shots[i], f), recipes._own_text(f),
                                                                       product=recipes._product_text(f))]
    models = sorted({p["model"] for p in plan})
    # why there is nothing to animate: "approve a still" is wrong advice once every approved shot has its clip
    note = "" if todo else (QUOTE_ALL_DONE if any(sh["approved"] for sh in shots) else QUOTE_NONE_APPROVED)
    return {"shots": [i + 1 for i in todo], "note": note, "takes": takes, "seconds": secs, "credits": round(total, 1),
            "model": ", ".join(models), "plan": plan, "compare": compare, "warnings": warnings,
            "priority": f.get("video_priority") or "balanced"}


@_once("animate")
async def animate(rid: str, takes: int = 1, only: list[int] | None = None, compare: bool = False,
                  priority: str | None = None) -> dict:
    """Turn every approved keyframe without a clip into motion (video credits), each shot on the model that suits
    it. Each clip gets the motion check."""
    run = get_run(rid)
    f = run["fields"]
    if only is not None:
        only = sorted({int(x) for x in only})          # [0, 0, 0] bought shot 1 three times
    todo = _animate_plan(run, only)
    if not todo:
        raise ValueError("Approve at least one keyframe first." if only is None else "That shot isn't approved, or its clips are still being made.")
    takes = max(1, min(3, int(takes)))
    if priority:
        with _run_lock(rid):
            run = get_run(rid)
            run["fields"]["video_priority"] = priority if priority in ("balanced", "cheapest", "best", "free") else "balanced"
            _save(run)
        f = run["fields"]
    q = animate_quote(rid, takes, only, compare)
    _check_credits(q["credits"])
    # every clip's prompt before the first is paid for: a refusal at shot 2 came after shot 1's clip was paid, and that
    # clip was never joined to its shot, so the next click paid for it again (2026-12-11)
    precheck([_video_prompt(f["_shots"][i], f) for i in todo
              if any(o["provider"] != "still" for o in [_shot_route(f, f["_shots"][i])["pick"]])], "clip")
    made = {}
    for i in todo:
        sh = f["_shots"][i]
        prompt = _video_prompt(sh, f)
        r = _shot_route(f, sh)
        runs = [r["pick"]] * takes + ([r["runner_up"]] if compare and r.get("runner_up") else [])
        made[i] = []
        lens, fades = f.get("shot_lengths") or [], _shot_fades(f) or []
        free = {}
        if i < len(lens) and lens[i]:
            free["used"] = float(lens[i])                 # the free move fits the length the film uses
        if i < len(fades) and fades[i]:
            free["sweep"] = True                          # the ad revealed this shot with light out of black
        for o in runs:
            j = await ACT["generate"](prompt, image=sh["key"], duration=o["seconds"], ratio=o["ratio"],
                                      project_code=f.get("project_code", ""), board=f.get("board") or None, camera=sh["camera"],
                                      provider=o["provider"], audio=o["audio"], **(free if o["provider"] == "still" else {}))
            made[i].append(j["id"])
    with _run_lock(rid):
        run = get_run(rid)
        for i, ids in made.items():
            run["fields"]["_shots"][i]["videos"] += [{"job": jid, "status": "running"} for jid in ids]
        run["error"] = None
        _save(run)
    return get_run(rid)


def _refresh_videos(d: dict) -> None:
    """Fill in each shot's clips from their jobs: status, url, motion check."""
    for sh in (d["fields"] or {}).get("_shots") or []:
        for v in sh["videos"]:
            j = store.get_job(v["job"])
            if not j:
                continue
            v["status"] = {"succeeded": "done", "failed": "failed", "cancelled": "failed"}.get(j["status"], "running")
            v["model"] = j.get("model")
            if v["status"] == "done":
                v["url"] = f"/files/outputs/{j['output_path']}"
                v["thumb"] = f"/files/outputs/{j['inputs']['thumb']}" if j["inputs"].get("thumb") else None
                v["vcheck"] = j["inputs"].get("vcheck")
                v["person_verdict"] = j["inputs"].get("person_verdict")
                v["note"] = j["inputs"].get("note")
                v["sheet"] = f"/files/outputs/{j['inputs']['vcheck_sheet']}" if j["inputs"].get("vcheck_sheet") else None
        done = [v for v in sh["videos"] if v["status"] == "done"]
        if not sh.get("video") and len(done) == 1 and (done[0].get("vcheck") or {}).get("verdict") != "warn" \
                and (done[0].get("person_verdict") or {}).get("ok") is not False:
            sh["auto_video"] = done[0]["job"]        # one clean take: offered as the pick, never chosen silently


def use_suggested(rid: str) -> dict:
    """Pick the suggested clip (the one clean take) for every shot that has no pick yet, after the person confirms.
    The suggestion was worked out but never shown, so joining a film took a click per shot (2026-12-12)."""
    with _run_lock(rid):
        run = get_run(rid)
        if run["recipe"] != "storyboard_film":
            raise ValueError("No such storyboard.")
        n = 0
        for sh in run["fields"].get("_shots") or []:
            jobs = {v["job"] for v in sh.get("videos") or [] if v.get("status") == "done"}
            if not sh.get("video") and sh.get("auto_video") in jobs:
                sh["video"] = sh["auto_video"]
                n += 1
        if not n:
            raise ValueError("No suggested clips to use.")
        _save(run)
    return get_run(rid)


async def assemble(rid: str) -> dict:
    """Join the picked clips in order into one film (local)."""
    run = get_run(rid)
    f = run["fields"]
    shots = f.get("_shots") or []
    missing = [i + 1 for i, sh in enumerate(shots) if not sh.get("video")]
    if missing:
        raise ValueError("Pick a clip for shot " + ", ".join(map(str, missing)) + " first.")
    fmt = {"Vertical 9:16": "9:16", "Square 1:1": "1:1", "Wide 16:9": "16:9"}.get(f.get("ratio") or "Vertical 9:16", "9:16")
    # cuts, not dissolves: a dissolve between two similar frames reads as a mistake (2026-12-08)
    lengths = f.get("shot_lengths")           # copied from an ad's structure: each shot as long as there
    lengths = [float(x) for x in lengths][:len(shots)] if isinstance(lengths, list) and lengths else None
    card = await asyncio.to_thread(_end_card, f, fmt)
    ids, lens, fades = _with_card(f, [sh["video"] for sh in shots], lengths, card)
    j = await ACT["sequence"](ids, fmt, FILM_CUT, f.get("project_code", ""), lengths=lens, fades=fades)
    with _run_lock(rid):
        run = get_run(rid)
        run["fields"]["_film"] = j["id"]
        run["fields"]["_end_card"] = card
        _save(run)
    return get_run(rid)


def _end_card(f: dict, fmt: str) -> str | None:
    """A closing logo clip (a local job) when the brand kit has a logo and the run doesn't turn it off. Storyboard
    films ended on the last product shot with no brand at all (2026-12-09)."""
    if f.get("end_card") is False:
        return None
    brand, logo = ACT["brand"](f.get("brand_kit"))
    if not logo:
        return None
    w, h = finishing.FORMATS.get(fmt, (1080, 1920))
    job = store.create_job(task_type="end_card", provider="local", model="studio", params={"prompt": "Closing logo"},
                           inputs={}, project_code=f.get("project_code") or None)
    out = OUTPUTS / f"{job['id']}.mp4"
    try:
        # the kit's closing line, when it says more than the brand's name (the logo already carries that)
        said = (brand.get("end_card_text") or "").strip()
        line = said if said and said.casefold() != (brand.get("name") or "").strip().casefold() else ""
        finishing.reveal_card(Path(logo), w, h, finishing.CARD_SECONDS, out, line=line)
    except Exception as e:  # noqa: BLE001 - a film without its card is still a film
        store.update_job(job["id"], status="failed", error=str(e)[:300])
        return None
    store.update_job(job["id"], status="succeeded", progress=1, output_path=out.name, est_seconds=finishing.CARD_SECONDS)
    return job["id"]


def _with_card(f: dict, ids: list, lengths: list | None, card: str | None) -> tuple[list, list | None, list | None]:
    """The clips to join with the closing logo last: it rises out of black, and gets its own length."""
    fades = _shot_fades(f)
    if not card:
        return ids, lengths, fades
    n = len(ids)
    lens = (list(lengths) + [0.0] * n)[:n] if lengths else [0.0] * n
    lens = [x if x else 99.0 for x in lens] + [finishing.CARD_SECONDS]
    return ids + [card], lens, (list(fades or [""] * n) + [""] * n)[:n] + ["in"]


def _shot_fades(f: dict) -> list[str] | None:
    """Each shot's rise out of / fall into black, copied from an ad's structure, if any."""
    fd = f.get("shot_fades")
    n = len(f.get("_shots") or [])
    return [str(x or "") for x in fd][:n] if isinstance(fd, list) and any(fd) else None
