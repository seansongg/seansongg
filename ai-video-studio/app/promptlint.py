"""Checks on a prompt before it is sent to a paid model: words that invite things nobody asked for, and sentences that
contradict each other.

Why: a coffee mug's scenes showed a car in 4 of 6 paid pictures because shared sentences said "polished car paint" and
"(a car door, a phone)"; a matte mug came out glossy because a metal sentence said "never turns matte" (2026-12-11).
Each prompt was readable for free before the money was spent. These checks read it.
"""
import re

# things a model will draw when it sees the word; flagged when the person's own words don't mention them
OBJECTS = (r"cars?|car doors?|car paint|keys?|keychains?|phones?|smartphones?|watch(?:es)?|wallets?|laptops?|doors?|"
           r"bottles?|candles?|shoes?|sneakers?|handbags?|bags?|bikes?|bicycles?|dogs?|cats?|pets?|babies|baby|"
           r"children|child|kids?|flowers?|plants?|books?|glasses|sunglasses|jewell?ery|rings?|necklaces?|bracelets?|"
           r"coffee|tea|wine|food|fruit|cups?|mugs?|towels?|pillows?|guitars?|headphones?")   # not "camera": prompts use it for the shot itself
_OBJ = re.compile(rf"\b({OBJECTS})\b", re.I)
# words that may stand in a rule without inviting the thing ("no logos on anything", "nothing floats")
_SAFE_BEFORE = re.compile(r"\b(no|not|never|without|nor|any|every)\s+(\w+\s+){0,2}$", re.I)

CONTRADICTIONS = [
    (r"\b(matte|matt|satin|unglazed)\b", r"never turns matte|glossy|high[- ]gloss|lacquered|wet look",
     "The product is matte but a sentence asks for gloss or says it 'never turns matte'."),
    (r"\b(glossy|lacquered|high[- ]gloss)\b", r"\bmatte\b(?! surfaces stay matte)", "The product is glossy but a sentence asks for matte."),
    (r"\b(no people|no person|no hands|without people|empty room)\b", r"\b(hands?|fingers?|person|woman|man)\b(?! (?:at most|in view))",
     "The shot has no people but the prompt mentions hands or a person."),
]
LEFTOVERS = re.compile(r"\{[a-z_]+\}|\bNone\b|\bnull\b|\bundefined\b|\[[^\]]{0,20}__[^\]]*\]|\bTODO\b|\bXXX\b")


def strays(prompt: str, own: str) -> list[str]:
    """Object words in the prompt that the person's own text (product name, steps, shots, look, card) doesn't have."""
    own_l = own.lower()
    out = []
    for m in _OBJ.finditer(prompt):
        w = m.group(1).lower()
        stem = re.sub(r"(es|s)$", "", w)
        if stem in own_l or w in own_l:
            continue
        if _SAFE_BEFORE.search(prompt[max(0, m.start() - 40):m.start()]):
            continue
        out.append(w)
    return sorted(set(out))


def check(prompt: str, own: str) -> list[str]:
    """Plain-language problems with one prompt; empty when it is clean."""
    notes = []
    s = strays(prompt, own)
    if s:
        notes.append("Names things nobody asked for (the model tends to draw them): " + ", ".join(s) + ".")
    for need, bad, why in CONTRADICTIONS:
        if re.search(need, own, re.I) and re.search(bad, prompt, re.I):
            notes.append(why)
    left = LEFTOVERS.findall(prompt)
    if left:
        notes.append("Left-over placeholder in the prompt: " + ", ".join(sorted(set(left))[:3]) + ".")
    seen, dup = set(), []
    for sent in re.split(r"(?<=[.!?])\s+", prompt):
        k = sent.strip().lower()
        if len(k) > 30 and k in seen:
            dup.append(sent.strip()[:60])
        seen.add(k)
    if dup:
        notes.append("A sentence appears twice: " + dup[0] + "…")
    return notes
