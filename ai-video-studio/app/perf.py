"""Ad results back into the studio: which headline, scene and format actually won, and the next batch from it.

Every batch ad gets a name that says what it is (project, run, scene, headline, format). Use that name for the
ad (or the image file) in Meta, Google or TikTok; export the ad report as CSV and bring it back. Rows are
matched to the ads by that name, then results are compared per headline, scene and format.

A winner is only called with enough data: each option needs a minimum of impressions, and the chance that it is
really the best (from the clicks or conversions seen, Beta-Binomial) must be high. Otherwise it says "too early".
"""
import csv
import io
import re

import numpy as np

FMT_SHORT = {"feed_1x1": "1x1", "feed_4x5": "4x5", "story_9x16": "9x16", "wide_191": "191", "wide_16x9": "16x9"}
LOOK_SHORT = {"colour_block": "CB", "split": "SP", "sticker": "ST"}       # editorial has none: names stay as before
# the wide banners' names weren't read back from a results file (2026-12-12)
NAME_RE = re.compile(r"([0-9a-f]{6})-S(\d+)H(\d+)-(1x1|4x5|9x16|191|16x9)(?:-(CB|SP|ST))?\b", re.I)
MIN_IMPRESSIONS = 1000        # per option before it can be called
CALL = 0.95                   # chance of being best needed to call a winner

COLS = {
    "name": ["ad name", "광고 이름", "광고명", "creative name", "ad", "광고", "file name", "image name"],
    "impressions": ["impressions", "노출", "노출수", "impr."],
    "clicks": ["link clicks", "clicks (all)", "clicks", "링크 클릭", "클릭", "클릭(전체)", "클릭수"],
    "spend": ["amount spent (usd)", "amount spent (krw)", "amount spent", "spend", "cost", "지출 금액", "지출 금액 (krw)", "비용"],
    "conversions": ["purchases", "website purchases", "conversions", "results", "구매", "전환", "결과"],
}


def ad_name(project: str, rid: str, scene_n, hook_n, fmt: str, look: str = "editorial") -> str:
    code = re.sub(r"[^A-Za-z0-9]+", "-", project or "AD").strip("-")[:24] or "AD"
    tail = f"-{LOOK_SHORT[look]}" if look in LOOK_SHORT else ""
    return f"{code}-{rid[-6:]}-S{scene_n}H{hook_n}-{FMT_SHORT.get(fmt, fmt)}{tail}"


def _num(v) -> float:
    s = re.sub(r"[^\d.\-]", "", str(v or "").replace(",", ""))
    try:
        return float(s) if s not in ("", "-", ".") else 0.0
    except ValueError:
        return 0.0


def _find(header: list[str], keys: list[str]) -> int | None:
    low = [h.strip().lower() for h in header]
    for k in keys:                       # exact first, then starts-with (e.g. "Amount spent (EUR)")
        if k in low:
            return low.index(k)
    for k in keys:
        for i, h in enumerate(low):
            if h.startswith(k):
                return i
    return None


def parse(text: str) -> tuple[list[dict], list[str]]:
    """Rows of {name, impressions, clicks, spend, conversions} and notes about what was read."""
    text = text.lstrip("﻿")
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    rows = list(csv.reader(io.StringIO(text), dialect))
    hi = next((i for i, r in enumerate(rows[:15]) if _find(r, COLS["name"]) is not None and _find(r, COLS["impressions"]) is not None), None)
    if hi is None:
        raise ValueError("Couldn't find the ad name and impressions columns. Export the ad-level report with "
                         "Ad name, Impressions and Clicks (or Link clicks).")
    header = rows[hi]
    idx = {k: _find(header, v) for k, v in COLS.items()}
    notes = [f"Read {', '.join(header[i] for i in idx.values() if i is not None)}."]
    if idx["clicks"] is None:
        notes.append("No clicks column: only impressions and spend can be compared.")
    out = []
    for r in rows[hi + 1:]:
        if not r or idx["name"] >= len(r) or not r[idx["name"]].strip():
            continue
        out.append({"name": r[idx["name"]].strip(),
                    **{k: _num(r[i]) if i is not None and i < len(r) else 0.0 for k, i in idx.items() if k != "name"}})
    return out, notes


def match(rows: list[dict], rid: str, ads: list[dict]) -> tuple[dict, list[str]]:
    """slot -> summed results for this run's ads; names that didn't match."""
    by_key = {(str(o.get("scene_n")), str(o.get("hook_n")), FMT_SHORT.get(o.get("format"), ""), LOOK_SHORT.get(o.get("look"), "")): o["slot"] for o in ads}
    got, unmatched = {}, []
    for r in rows:
        m = NAME_RE.search(r["name"])
        if not m or m.group(1).lower() != rid[-6:].lower():
            unmatched.append(r["name"])
            continue
        slot = by_key.get((m.group(2), m.group(3), m.group(4).lower(), (m.group(5) or "").upper()))
        if not slot:
            unmatched.append(r["name"])
            continue
        g = got.setdefault(slot, {"impressions": 0.0, "clicks": 0.0, "spend": 0.0, "conversions": 0.0})
        for k in g:
            g[k] += r[k]
    return got, unmatched


def _p_best(groups: dict[str, tuple[float, float]], seed: int = 7, n: int = 20000) -> dict[str, float]:
    """Chance each option has the highest rate, from successes/trials (Beta(1+s, 1+t-s))."""
    keys = [k for k, (s, t) in groups.items() if t > 0]
    if len(keys) < 2:
        return {k: 1.0 for k in keys}
    rng = np.random.default_rng(seed)
    draws = np.stack([rng.beta(1 + groups[k][0], 1 + max(0.0, groups[k][1] - groups[k][0]), n) for k in keys])
    best = draws.argmax(0)
    return {k: float((best == i).mean()) for i, k in enumerate(keys)}


def analyse(results: dict, ads: list[dict]) -> dict:
    """Compare headlines, scenes and formats. Metric: conversions per click when there are enough
    conversions, otherwise clicks per impression (CTR)."""
    meta = {o["slot"]: o for o in ads}
    tot = {k: sum(r[k] for r in results.values()) for k in ("impressions", "clicks", "spend", "conversions")}
    use_conv = tot["conversions"] >= 30 and tot["clicks"] > 0
    metric = "conversion rate (per click)" if use_conv else "click-through rate"
    out = {"metric": metric, "totals": tot, "by": {}}
    for dim, keyf, label in (("hook", lambda o: str(o.get("hook_n")), lambda o: o.get("hook") or f"Hook {o.get('hook_n')}"),
                             ("scene", lambda o: o.get("scene") or "plain", lambda o: f"Scene {o.get('scene_n')}" if o.get("scene") else "Brand colour"),
                             ("format", lambda o: o.get("format"), lambda o: FMT_SHORT.get(o.get("format"), o.get("format")))):
        groups, labels = {}, {}
        for slot, r in results.items():
            o = meta.get(slot)
            if not o:
                continue
            k = keyf(o)
            g = groups.setdefault(k, {"impressions": 0.0, "clicks": 0.0, "spend": 0.0, "conversions": 0.0})
            for m in g:
                g[m] += r[m]
            labels[k] = label(o)
        if not groups:
            continue
        st = {k: ((g["conversions"], g["clicks"]) if use_conv else (g["clicks"], g["impressions"])) for k, g in groups.items()}
        pb = _p_best(st)
        rows = []
        for k, g in groups.items():
            s, t = st[k]
            enough = g["impressions"] >= MIN_IMPRESSIONS
            p = pb.get(k, 0.0)
            call = ("winner" if p >= CALL else "behind" if p <= (1 - CALL) / max(1, len(groups) - 1) else "close") if enough else "too early"
            rows.append({"key": k, "label": labels[k], **{m: round(v, 2) for m, v in g.items()},
                         "rate": round(s / t, 5) if t else None, "p_best": round(p, 3), "call": call,
                         "cpa": round(g["spend"] / g["conversions"], 2) if g["conversions"] else None,
                         "cpc": round(g["spend"] / g["clicks"], 2) if g["clicks"] else None})
        if not all(r["call"] != "too early" for r in rows):
            for r in rows:
                if r["call"] in ("winner", "behind"):
                    r["call"] = "close"        # can't call a winner while another option has too little data
        rows.sort(key=lambda r: -(r["rate"] or 0))
        out["by"][dim] = rows
    out["insights"] = insights(out)
    return out


def insights(a: dict) -> list[str]:
    lines = []
    names = {"hook": "Headline", "scene": "Picture", "format": "Format"}
    for dim, rows in a["by"].items():
        win = next((r for r in rows if r["call"] == "winner"), None)
        if win:
            rest = [r for r in rows if r is not win and r["rate"] is not None]
            if rest:
                avg = sum(r["rate"] for r in rest) / len(rest)
                lines.append(f"{names[dim]}: \"{win['label']}\" wins on {a['metric']} ({win['rate']:.2%} vs {avg:.2%} for the rest, "
                             f"{int(win['impressions']):,} impressions, {win['p_best']:.0%} sure).")
        elif rows and all(r["call"] == "too early" for r in rows):
            need = max(0, MIN_IMPRESSIONS - int(min(r["impressions"] for r in rows)))
            lines.append(f"{names[dim]}: too early to call; about {need:,} more impressions on the smallest option.")
        elif rows:
            lines.append(f"{names[dim]}: no clear winner yet ({rows[0]['label']} leads, {rows[0]['p_best']:.0%} sure).")
    return lines


def next_batch(a: dict, f: dict) -> dict:
    """Fields for the next batch: keep winners and options still in the race, drop the ones clearly behind."""
    nf = {k: f.get(k) for k in ("product_photo", "product_name", "product_card", "ad_sub", "ad_cta", "ad_offer", "include_plain", "formats")}
    by = a["by"]
    hooks = [h.strip() for h in (f.get("hooks") or "").splitlines() if h.strip()]
    if by.get("hook") and any(r["call"] != "too early" for r in by["hook"]):   # too early: keep the order as written
        drop = {r["key"] for r in by["hook"] if r["call"] == "behind"}
        order = [r["key"] for r in by["hook"]]
        keep = [hooks[int(k) - 1] for k in order if k not in drop and k.isdigit() and int(k) - 1 < len(hooks)]
        nf["hooks"] = "\n".join(keep or hooks)
        nf["dropped_hooks"] = [hooks[int(k) - 1] for k in drop if k.isdigit() and int(k) - 1 < len(hooks)]
    else:
        nf["hooks"] = "\n".join(hooks)
    scenes = list(f.get("scenes") or [])
    behind = {r["key"] for r in by.get("scene", []) if r["call"] == "behind"}
    nf["scenes"] = [x for x in scenes if x not in behind] or scenes
    if "plain" in behind:
        nf["include_plain"] = False
    if by.get("format"):
        win = next((r["label"] for r in by["format"] if r["call"] == "winner"), None)
        nf["format_note"] = f"{win} did best." if win else ""
    return nf
