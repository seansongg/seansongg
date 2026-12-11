"""Checks on a prompt before it is sent to a paid model: words that invite things nobody asked for, and sentences that
contradict each other.

Why: a coffee mug's scenes showed a car in 4 of 6 paid pictures because shared sentences said "polished car paint" and
"(a car door, a phone)"; a matte mug came out glossy because a metal sentence said "never turns matte" (2026-12-11).
Each prompt was readable for free before the money was spent. These checks read it.
"""
import re

# things a model will draw when it sees the word; flagged when the person's own words don't mention them
OBJECTS = (r"car doors?|car paint|cars?|keychains?|phones?|smartphones?|watch(?:es)?|wallets?|laptops?|doors?|"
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
# a starter's blank left as it was: "Packshot of [product]", "the headline "[HEADLINE]"" went to a paid model (2026-12-11)
BLANKS = re.compile(r"\[(?:[A-Za-z][A-Za-z ]{1,19}|[가-힣][가-힣 ]{0,9})\]")


def _forms(word: str) -> set[str]:
    """A word and its singular, so "mugs" matches "mug" and "watches" matches "watch", but "car" never matches "Carry"
    (substring matching let the original car through when the person had written "Carry it", 2026-12-11)."""
    w = word.lower()
    out = {w}
    if w.endswith("ies") and len(w) > 4:
        out.add(w[:-3] + "y")
    elif w.endswith(("ches", "shes", "sses", "xes")):
        out.add(w[:-2])
    elif w.endswith("s") and not w.endswith("ss") and len(w) > 3:
        out.add(w[:-1])
    if w == "children":
        out.add("child")
    return out


def _words(text: str) -> set[str]:
    return {f for t in re.findall(r"[a-z]+", text.lower()) for f in _forms(t)}


def strays(prompt: str, own: str) -> list[str]:
    """Object words in the prompt that the person's own text (product name, steps, shots, look, card) doesn't have,
    whole word for whole word."""
    have = _words(own)
    out = []
    for m in _OBJ.finditer(prompt):
        w = m.group(1).lower()
        parts = w.split()
        if all(_forms(x) & have for x in parts):
            continue
        if _SAFE_BEFORE.search(prompt[max(0, m.start() - 40):m.start()]):
            continue
        out.append(w)
    return sorted(set(out))


def check(prompt: str, own: str, product: str | None = None) -> list[str]:
    """Plain-language problems with one prompt; empty when it is clean. product: what the product is (name and card);
    contradictions are judged against it alone, since a glossy counter in a shot of a matte mug, or "no people" in a
    look, is the person's own choice (2026-12-11)."""
    notes = []
    s = strays(prompt, own)
    if s:
        notes.append("Names things nobody asked for (the model tends to draw them): " + ", ".join(s) + ".")
    side = own if product is None else product
    for need, bad, why in CONTRADICTIONS:
        if not re.search(need, side, re.I):
            continue
        # a clashing word the person wrote themselves (a glossy counter in their shot) is their choice
        # a word ruled out in its own clause ("no gloss, sheen or wet look") is not asked for
        hits = [m.group(0) for m in re.finditer(bad, prompt, re.I)
                if not re.search(r"\b(no|not|never|without|nor)\b[^.;:]*$", prompt[max(0, m.start() - 60):m.start()], re.I)]
        if product is not None:
            hits = [h for h in hits if not re.search(rf"\b{re.escape(h)}\b", own, re.I)]
        if hits:
            notes.append(why)
    blanks = BLANKS.findall(prompt)
    if blanks:
        notes.append("Fill in the blank first: " + ", ".join(sorted(set(blanks))[:3]) + ".")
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
