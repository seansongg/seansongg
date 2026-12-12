"""Choose the video model for a shot, so people never have to know what the models are.

What the shot needs is read from its words and settings:
- a hand or person doing something (the hardest thing for video models: a car key stuck to the fingers and a
  latch sliding as one block on Gen-4.5, 2026-12-08)
- a moving camera, and which move (push-ins jump-cut on Gen-4.5: 2 of 2 real clips)
- sound made with the picture (speech, a click), the length, the frame shape, 1080p

Every model that can make the shot is priced for it, and its chance of a motion problem is estimated: a
starting assumption per model, replaced by the studio's own motion checks as clips accumulate (the same
records the Quality page shows). The pick minimises the cost of one usable clip, credits / (1 - problem
chance), or, when asked, the cheapest or the safest. The reason is given in one line, and the runner-up is
kept for a side-by-side comparison.

Starting assumptions are deliberately rough and named as such; with 6 or more checked clips of a model and
camera move, the studio's own numbers outweigh them.
"""
import re
from dataclasses import dataclass, field

from . import direction, motion_stats

# Rough starting assumptions (0-1, higher is better) until the studio's own clips say otherwise. "physics":
# hands and objects behaving; "steady": camera moves without cuts or melting. Gen-4.5's come from our own
# first real clips (hand physics failed 2 of 2, push-in 2 of 2).
PRIOR = {
    "gen4.5":       {"physics": 0.45, "steady": 0.6},
    "veo3.1":       {"physics": 0.75, "steady": 0.8},
    "veo3.1_fast":  {"physics": 0.65, "steady": 0.7},
    "kling3.0_pro": {"physics": 0.7,  "steady": 0.75},
    "kling_4":      {"physics": 0.75, "steady": 0.75},
    "mock":         {"physics": 0.5,  "steady": 0.5},
}
BASE_RISK = 0.12         # any clip, even a still shot, can go wrong
PRIOR_WEIGHT = 6         # the starting assumption counts like this many clips
VIDEO = ("image_to_video", "text_to_video")
PRIORITIES = ("balanced", "cheapest", "best")

# a person, or a verb only a person does; not "open"/"close" ("close view", "the open box" describe the product)
HANDS = re.compile(r"\b(hands?|fingers?|arms?|man|woman|person|someone|people|he|she)\b"
                   r"|\b(holds?|holding|drops?|dropping|picks? up|lifts?|lifting|places?|placing|puts?|putting|press(es|ing)?|"
                   r"pours?|grab\w*|reach(es|ing)? (for|into)|taps?|tapping)\b", re.I)
SOUND = re.compile(r"\b(says?|said|speaks?|speaking|talks?|talking|dialogue|voice|sings?|singing|sound of|"
                   r"click\w*|snap\w*|crackl\w*|sizzl\w*|whoosh\w*|ambient sound|with sound)\b|소리|말하|대사", re.I)


@dataclass
class Need:
    task: str = "image_to_video"
    seconds: int = 5
    ratio: str = "720:1280"
    camera: str = "Static"
    hands: bool = False
    sound: bool = False
    hd: bool = False
    priority: str = "balanced"
    why_sound: str = ""


def read_need(text: str, camera: str | None = None, seconds: int = 5, ratio: str = "720:1280", image: bool = True,
              sound: bool | None = None, hd: bool = False, priority: str = "balanced") -> Need:
    """What a shot needs, from its words and settings."""
    m = SOUND.search(text or "")
    return Need(task="image_to_video" if image else "text_to_video", seconds=int(seconds), ratio=ratio,
                camera=motion_stats.PRESET.get(camera or "", camera or "") or motion_stats.camera_of({"prompt": text}),
                hands=bool(HANDS.search(direction.en_hints(text or ""))), sound=bool(m) if sound is None else bool(sound),
                hd=hd or ratio in ("1080:1920", "1920:1080"),
                priority=priority if priority in PRIORITIES else "balanced",
                why_sound=m.group(0) if (m and sound is None) else "")


@dataclass
class Option:
    provider: str
    name: str
    model: str
    seconds: int
    ratio: str
    audio: bool
    credits: float
    risk: float
    measured: int                 # clips of the studio's own behind the risk
    notes: list = field(default_factory=list)

    @property
    def per_usable(self) -> float:
        return self.credits / max(0.05, 1 - self.risk)

    def view(self) -> dict:
        return {"provider": self.provider, "name": self.name, "model": self.model, "seconds": self.seconds,
                "ratio": self.ratio, "audio": self.audio, "credits": round(self.credits, 1),
                "risk": round(self.risk, 2), "measured": self.measured, "per_usable": round(self.per_usable, 1),
                "notes": self.notes}


def _risk(model: str, need: Need, table: list[dict]) -> tuple[float, int]:
    """Chance of a motion problem: the starting assumption, moved by the studio's own checked clips."""
    pr = PRIOR.get(model, {"physics": 0.5, "steady": 0.5})
    prior = BASE_RISK
    if need.hands:
        prior += 0.6 * (1 - pr["physics"])
    if need.camera not in ("Static", "Unstated", ""):
        prior += 0.4 * (1 - pr["steady"])
    prior = min(0.9, prior)
    row = next((r for r in table if r["model"] == model and r["camera"] == need.camera), None)
    n, bad = (row["clips"], row["problems"]) if row else (0, 0)
    return (prior * PRIOR_WEIGHT + bad) / (PRIOR_WEIGHT + n), n


def options(need: Need, providers: dict, table: list[dict] | None = None, usable=None) -> list[Option]:
    """Every model that can make this shot, priced and with its problem chance. usable(p) says whether a provider
    is set up (default: its own check)."""
    table = motion_stats.stats() if table is None else table
    usable = usable or (lambda p: p.available()[0])
    out = []
    for p in providers.values():
        if need.task not in getattr(p, "tasks", ()) or not hasattr(p, "fit_duration") or not usable(p):
            continue
        if need.sound and not (p.audio_option or p.sound_always):
            continue
        if need.hd and not p.hd:
            continue
        secs = p.fit_duration(need.seconds)
        if abs(secs - need.seconds) > 1:
            continue
        ratio = p.fit_ratio(need.task, need.ratio)
        audio = p.sound_always or (need.sound and p.audio_option)
        try:
            p.check(need.task, {"duration": secs, "ratio": ratio})
        except ValueError:
            continue
        credits = p.estimate(need.task, {"duration": secs, "audio": audio}, {}).credits or 0
        risk, n = _risk(p.model, need, table)
        notes = []
        if secs != need.seconds:
            notes.append(f"makes {secs} s instead of {need.seconds} s")
        if p.sound_always and not need.sound:
            notes.append("always adds sound (it can be turned down in finishing)")
        out.append(Option(p.id, p.name, p.model, secs, ratio, audio, credits, risk, n, notes))
    real = [o for o in out if o.provider != "mock"]
    return real or out             # the offline demo only stands in when no real model is set up


def _order(opts: list[Option], priority: str) -> list[Option]:
    if priority == "cheapest":
        ok = [o for o in opts if o.risk < 0.5] or opts
        return sorted(ok, key=lambda o: (o.credits, o.risk)) + [o for o in opts if o not in ok]
    if priority == "best":
        return sorted(opts, key=lambda o: (round(o.risk, 2), o.credits))
    return sorted(opts, key=lambda o: (o.per_usable, o.risk))


def _reason(best: Option, need: Need, others: list[Option]) -> list[str]:
    """The reason as separate sentences (each is translated on its own in the app)."""
    bits = []
    if need.hands:
        bits.append("a person or hand acts in this shot, the hardest thing for video models")
    if need.camera not in ("Static", "Unstated", ""):
        bits.append(f"the camera moves ({need.camera.lower()})")
    if need.sound:
        bits.append("it needs sound made with the picture")
    if need.hd:
        bits.append("it is 1080p")
    out = ["Chosen because " + ", ".join(bits) + "."] if bits else []
    if not others:
        out.append("The only model set up that can make this shot.")
    elif not bits:
        out.append("A calm shot: the cheapest model that does it well.")
    src = (f"{best.measured} of the studio's own clips" if best.measured >= PRIOR_WEIGHT
           else "a starting estimate" + (f" and {best.measured} of the studio's clips" if best.measured else ""))
    out.append(f"{best.name}: about {round(best.risk * 100)}% chance of a motion problem ({src}), {round(best.credits)} credits.")
    cheaper = [o for o in others if o.credits < best.credits - 0.5]
    if cheaper and need.priority != "cheapest":
        c = min(cheaper, key=lambda o: o.credits)
        out.append(f"{c.name} costs {round(c.credits)} but has about {round(c.risk * 100)}%.")
    for n in best.notes:
        out.append(f"It {n}.")
    return out


def choose(need: Need, providers: dict, table: list[dict] | None = None, usable=None) -> dict:
    """The model for this shot, the reason, and the runner-up (for a side-by-side comparison)."""
    opts = options(need, providers, table, usable)
    if not opts:
        raise ValueError("No video model that is set up can make this shot"
                         + (" with sound" if need.sound else "") + (" in 1080p" if need.hd else "") + ".")
    ranked = _order(opts, need.priority)
    best = ranked[0]
    alt = next((o for o in ranked[1:] if o.model != best.model), None)
    parts = _reason(best, need, ranked[1:])
    return {"pick": best.view(), "runner_up": alt.view() if alt else None, "why": " ".join(parts), "why_parts": parts,
            "need": {"hands": need.hands, "camera": need.camera, "sound": need.sound, "hd": need.hd,
                     "seconds": need.seconds, "priority": need.priority},
            "options": [o.view() for o in ranked]}
