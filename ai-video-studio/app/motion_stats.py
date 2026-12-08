"""What the studio has learned about camera moves: which moves each video model tends to break.

Every generated clip carries its motion check. Grouped by model and camera move, the share of clips with a
motion problem (the product changing shape, a sudden jump, flicker) shows which combinations to avoid. A
combination is only called risky with enough clips and a clearly high rate (Beta-Binomial, 90% sure the rate
is above 30%), so one bad clip never bans a move. The safest move with enough clips is offered instead.
"""
import json
import re

import numpy as np

from . import store

MIN_CLIPS = 5
RISKY_RATE = 0.30
SURE = 0.90

# canonical moves, and the words that name them in prompts (storyboard presets map onto these too)
MOVES = [
    ("Static", r"\b(static|locked[- ]off|tripod|stays still)\b"),
    ("Orbit", r"\b(orbit\w*|arcs?|turntable|circles?)\b|\baround the (product|subject)\b"),
    ("Push in", r"\b(push(es|ing)?[- ]?in|dolly in|zoom(s|ing)? in|moves closer)\b"),
    ("Pull back", r"\b(pull(s|ing)?[- ]?(back|out)|zoom(s|ing)? out)\b"),
    ("Tilt / crane", r"\b(tilt\w*|crane\w*|rising reveal)\b"),
    ("Slide / track", r"\b(dolly (left|right)|slides?|sideways|tracking|lateral)\b"),
    ("Handheld", r"\b(handheld|sway)\b"),
    ("Macro", r"\bmacro\b"),
    ("Top-down", r"\b(top[- ]down|overhead)\b"),
]
PRESET = {"Static": "Static", "Push in": "Push in", "Pull back": "Pull back", "Orbit left": "Orbit", "Orbit right": "Orbit",
          "Tilt up": "Tilt / crane", "Slide sideways": "Slide / track", "Handheld": "Handheld"}


def camera_of(params: dict) -> str:
    if params.get("camera"):
        return PRESET.get(params["camera"], params["camera"])
    p = (params.get("prompt") or "").lower()
    for name, rx in MOVES:
        if re.search(rx, p):
            return name
    return "Unstated"


def _clips() -> list[dict]:
    with store.conn() as c:
        rows = c.execute("select id, model, params, inputs from jobs where status = 'succeeded' and "
                         "task_type in ('image_to_video', 'text_to_video')").fetchall()
        picked = set()
        for r in c.execute("select fields from runs where recipe = 'storyboard_film'").fetchall():
            for sh in (json.loads(r["fields"] or "{}").get("_shots") or []):
                if sh.get("video"):
                    picked.add(sh["video"])
    out = []
    for r in rows:
        inp = json.loads(r["inputs"] or "{}")
        v = inp.get("vcheck") or {}
        person = inp.get("person_verdict") or {}
        claude = (inp.get("vreview") or {}).get("verdict")
        if not v.get("verdict") and "ok" not in person and not claude:
            continue
        warns = " ".join(c["text"] for c in v.get("checks", []) if c.get("level") == "warn")
        # a person's word beats every check: two clips the motion check passed were wrong by eye (2026-12-08)
        bad = (not person["ok"]) if "ok" in person else (v.get("verdict") == "warn" or claude == "fail")
        out.append({"id": r["id"], "model": r["model"], "camera": camera_of(json.loads(r["params"] or "{}")),
                    "bad": bad, "morph": "changes shape" in warns, "jump": "Sudden jump" in warns,
                    "flicker": "flickers" in warns, "by_eye": "ok" in person and not person["ok"],
                    "picked": r["id"] in picked})
    return out


def _sure_above(bad: int, n: int, rate: float, seed: int = 3) -> float:
    """Chance the true problem rate is above `rate`, from bad of n (Beta(1+bad, 1+n-bad))."""
    return float((np.random.default_rng(seed).beta(1 + bad, 1 + n - bad, 20000) > rate).mean())


def stats() -> list[dict]:
    groups: dict[tuple, list] = {}
    for c in _clips():
        groups.setdefault((c["model"], c["camera"]), []).append(c)
    out = []
    for (model, cam), cs in groups.items():
        n, bad = len(cs), sum(c["bad"] for c in cs)
        p_risky = _sure_above(bad, n, RISKY_RATE)
        call = "too few" if n < MIN_CLIPS else "risky" if p_risky >= SURE else "ok"
        out.append({"model": model, "camera": cam, "clips": n, "problems": bad, "rate": round(bad / n, 3),
                    "morph": sum(c["morph"] for c in cs), "jump": sum(c["jump"] for c in cs),
                    "flicker": sum(c["flicker"] for c in cs), "by_eye": sum(c["by_eye"] for c in cs),
                    "picked": sum(c["picked"] for c in cs),
                    "estimate": round((1 + bad) / (2 + n), 3), "call": call})
    out.sort(key=lambda r: (r["model"], -r["estimate"]))
    return out


def advice(model: str, camera: str, table: list[dict] | None = None) -> dict | None:
    """A warning for a risky move on this model, with the safest proven move instead; None when it's fine."""
    table = table if table is not None else stats()
    cam = PRESET.get(camera, camera)
    row = next((r for r in table if r["model"] == model and r["camera"] == cam), None)
    if not row or row["call"] != "risky":
        return None
    alts = sorted((r for r in table if r["model"] == model and r["camera"] != cam and r["call"] == "ok"), key=lambda r: r["estimate"])
    alt = alts[0] if alts else None
    what = "the product changed shape" if row["morph"] >= max(row["jump"], row["flicker"]) else "a sudden jump" if row["jump"] >= row["flicker"] else "flicker"
    text = (f"{cam} on {model}: {row['problems']} of {row['clips']} clips had a motion problem (mostly {what})."
            + (f" {alt['camera']} did better ({alt['problems']} of {alt['clips']})." if alt else ""))
    return {"camera": cam, "model": model, "text": text, "rate": row["rate"], "clips": row["clips"],
            "instead": alt["camera"] if alt else None}
