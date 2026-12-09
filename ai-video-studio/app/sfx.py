"""Sound design that follows the shots: a soft whoosh on each cut and the sound of what a shot shows.

Small sounds are much of what makes a product film feel finished: a latch's click on its close-up, air moving on
a cut. Each distinct sound is made once (about 1 credit a second) and placed as often as it's needed, under the
voice and music. Placement follows the film's final cut times, so cuts moved onto the beat get their whoosh there.
"""
import math
import re

from . import direction

WHOOSH = {"prompt": "A soft, airy whoosh for a film transition, subtle and clean, no music, no voice.",
          "seconds": 1.0, "volume": 0.3, "lead": 0.35}
# what a shot's words show -> its sound (first match wins); placed in the middle of the shot. A sound needs an action
# or a detail shot of the part: "key box" in a product's name put a key sound on every shot (2026-12-09)
ACTIONS = [
    # a sound needs something seen to make it: a click on a still latch close-up and a whoosh on a calm cut sounded
    # random to the user (2026-12-09)
    (r"\b(press\w*|snap\w*|fasten\w*|click\w*|clos(es|ing))\b.{0,30}\b(latch|clasp|buckle)\w*\b",
     "A small metal latch clicking shut, close microphone, clean, no music, no voice.", 0.8, 0.5, None),
    (r"\blid\b.{0,30}\b(clos|shut)(es|ing)\b", "A soft padded lid closing with a gentle thud, close, no music, no voice.", 0.8, 0.5, None),
    (r"\b(drop|set|place|put|lay|toss)\w*\b.{0,30}\b(car )?keys?\b(?! box)", "A car key fob set down softly, close, no music, no voice.",
     0.8, 0.4, None),
    (r"\b(unzip|zip)(s|ped|ping)?\b", "A zip pulled slowly, close, clean, no music, no voice.", 1.0, 0.45, None),
    (r"\b(pour\w*)\b", "Water pouring gently into a glass, close, no music, no voice.", 1.5, 0.4, None),
]


FAST = {"Handheld", "Orbit left", "Orbit right", "Whip pan"}     # moves quick enough for air to rush on the cut


def plan(shots: list[dict], lengths: list[float]) -> list[dict]:
    """Where each sound goes: [{t, prompt, seconds, volume}], from the shots' words and their lengths. A whoosh only
    where a fast move meets the cut; calm cuts stay quiet."""
    cues, start = [], 0.0
    for i, (sh, ln) in enumerate(zip(shots, lengths)):
        if i and (sh.get("camera") in FAST or shots[i - 1].get("camera") in FAST):
            cues.append({"t": round(max(0.0, start - WHOOSH["lead"]), 3), "prompt": WHOOSH["prompt"],
                         "seconds": WHOOSH["seconds"], "volume": WHOOSH["volume"]})
        size = direction.shot_size(sh.get("text") or "")
        for rx, prompt, secs, vol, sizes in ACTIONS:
            if re.search(rx, sh.get("text") or "", re.I) and (sizes is None or size in sizes):
                cues.append({"t": round(start + ln * 0.5, 3), "prompt": prompt, "seconds": secs, "volume": vol})
                break
        start += ln
    return cues


def credits(cues: list[dict]) -> int:
    """Each distinct sound is made once: 1 credit a second, rounded up."""
    seen = {}
    for c in cues:
        seen[c["prompt"]] = max(seen.get(c["prompt"], 0), c["seconds"])
    return sum(math.ceil(s) for s in seen.values())
