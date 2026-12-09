"""Motion check for generated clips: does the product keep its shape while it moves?

The commonest failure of AI video is a product that melts, stretches or swaps parts mid-clip, plus flicker
and sudden jumps. This runs locally on every generated clip (no credits, a few seconds):

- start: does the clip begin on the picture it was made from (image-to-video)?
- jumps: a sudden change between two moments that isn't camera motion (a cut, a glitch)
- flicker: brightness pulsing up and down
- still: the clip barely moves
- product: with the product's box on the first frame (marked by a person, free), it is followed through the
  clip; where it stops looking like itself from one moment to the next, or ends up far from how it began,
  the time is reported. Camera moves change how a product looks, so drift is "check it", not "failed".

A contact sheet of the sampled moments (flagged ones outlined) is saved for a person or Claude to look at.
"""
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw

SAMPLE_FPS = 6
W = 320                   # analysis width
JUMP_MIN = 18.0           # mean grey difference between samples that reads as a jump
FLICKER = 10.0            # brightness off its local median by this much
START_LIT = 0.45         # with a moving light: the first frame must match the still this well once the light is
                         # taken out (the right still 0.51-0.98 on real clips, another still mostly 0.08-0.32)
START_DIFF = 32.0         # first frame this far from the start picture: not the same picture
MORPH = 0.55              # product similarity to the moment before, below this: it changed shape
DRIFT = 0.35              # similarity to the first frame, below this: it looks quite different
HANDLE_MIN = 0.08         # share of the product's box in skin tones that reads as a hand on it
HANDLE_OVER = 0.06        # ...and this much above the clip's own lowest share
HANDLE_SECONDS = 0.5      # ...for at least this long
SKIN_LO, SKIN_HI = (40, 138, 80), (240, 175, 125)     # YCrCb


def _frames(path: Path) -> tuple[list[tuple[float, np.ndarray, np.ndarray]], float]:
    cap = cv2.VideoCapture(str(path))
    fps = cap.get(cv2.CAP_PROP_FPS) or 24.0
    step = max(1, round(fps / SAMPLE_FPS))
    out, i = [], 0
    while True:
        ok, fr = cap.read()
        if not ok:
            break
        if i % step == 0:
            h = round(fr.shape[0] * W / fr.shape[1])
            small = cv2.resize(fr, (W, h), interpolation=cv2.INTER_AREA)
            out.append((i / fps, cv2.cvtColor(small, cv2.COLOR_BGR2GRAY).astype(np.float32), small))
        i += 1
    cap.release()
    return out, i / fps if fps else 0.0


def _ncc(a: np.ndarray, b: np.ndarray) -> float:
    a, b = a - a.mean(), b - b.mean()
    d = np.sqrt((a * a).sum() * (b * b).sum())
    return float((a * b).sum() / d) if d > 1e-6 else 0.0


def _track(frames, box) -> list[dict]:
    """Follow the product's box through the samples; similarity to the start and to the moment before."""
    g0 = frames[0][1]
    H, Wd = g0.shape
    x0, y0, x1, y1 = (int(box[0] * Wd), int(box[1] * H), int(box[2] * Wd), int(box[3] * H))
    if x1 - x0 < 12 or y1 - y0 < 12:
        return []
    tmpl0 = g0[y0:y1, x0:x1]
    tw, th = tmpl0.shape[1], tmpl0.shape[0]
    cx, cy, sc = (x0 + x1) / 2, (y0 + y1) / 2, 1.0
    prev = tmpl0
    out = [{"t": round(frames[0][0], 2), "start": 1.0, "prev": 1.0, "box": [x0 / Wd, y0 / H, x1 / Wd, y1 / H]}]
    for t, g, _ in frames[1:]:
        best = (-2.0, cx, cy, sc)
        for s in (sc * 0.9, sc, sc * 1.1):
            w, h = int(tw * s), int(th * s)
            if w < 10 or h < 10 or w >= Wd or h >= H:
                continue
            t_img = cv2.resize(prev, (w, h))
            rx0, ry0 = int(max(0, cx - w)), int(max(0, cy - h))
            rx1, ry1 = int(min(Wd, cx + w)), int(min(H, cy + h))
            region = g[ry0:ry1, rx0:rx1]
            if region.shape[0] <= h or region.shape[1] <= w:
                continue
            r = cv2.matchTemplate(region, t_img, cv2.TM_CCOEFF_NORMED)
            _, mv, _, ml = cv2.minMaxLoc(r)
            if mv > best[0]:
                best = (mv, rx0 + ml[0] + w / 2, ry0 + ml[1] + h / 2, s)
        _, cx, cy, sc = best
        w, h = int(tw * sc), int(th * sc)
        bx0, by0 = int(np.clip(cx - w / 2, 0, Wd - w)), int(np.clip(cy - h / 2, 0, H - h))
        crop = g[by0:by0 + h, bx0:bx0 + w]
        if crop.shape[0] < 4 or crop.shape[1] < 4:
            break
        cur = cv2.resize(crop, (tw, th))
        out.append({"t": round(t, 2), "start": round(_ncc(cur, tmpl0), 3), "prev": round(_ncc(cur, cv2.resize(prev, (tw, th))), 3),
                    "box": [bx0 / Wd, by0 / H, (bx0 + w) / Wd, (by0 + h) / H]})
        prev = crop
    return out


def _handling(frames, track) -> list[tuple[float, float]]:
    """Spans of time when a hand is on or over the product. A car key stuck to the fingers and a latch that slid
    as one block (2026-12-08) both passed the glitch checks; such moments always need a person to watch them.
    Change against the first frame doesn't work (the arm reaches outside the box, "static" AI cameras drift), but
    skin inside the product's box does: a hand gives 10-30% of it, the bare product 1-3%. The box is the followed
    one, so background sliding in doesn't count, and the clip's own lowest share is the baseline, so a skin-toned
    product or table doesn't either. When the follower slides onto the hand, the share only goes up."""
    by_t = {round(x["t"], 2): x["box"] for x in track}
    H, Wd = frames[0][1].shape
    share = []
    for t, _, col in frames:
        b = by_t.get(round(t, 2))
        if b is None:
            continue
        x0, y0, x1, y1 = int(b[0] * Wd), int(b[1] * H), int(b[2] * Wd), int(b[3] * H)
        if x1 - x0 < 8 or y1 - y0 < 8:
            continue
        ycc = cv2.cvtColor(col[y0:y1, x0:x1], cv2.COLOR_BGR2YCrCb)
        share.append((t, float((cv2.inRange(ycc, SKIN_LO, SKIN_HI) > 0).mean())))
    if not share:
        return []
    base = min(s for _, s in share)
    hits = [(t, s > HANDLE_MIN and s > base + HANDLE_OVER) for t, s in share]
    spans, start = [], None
    for t, h in hits:
        if h and start is None:
            start = t
        if not h and start is not None:
            spans.append((round(start, 1), round(t, 1)))
            start = None
    if start is not None:
        spans.append((round(start, 1), round(hits[-1][0], 1)))
    # a hand stays a while; a blip of skin-toned pixels (oak table, warm light, the first frames settling) doesn't:
    # a still latch close-up was flagged for 0.0-0.2 s (2026-12-08)
    return [(a, b) for a, b in spans if b - a >= HANDLE_SECONDS]


def _sheet(frames, flagged: set[int], track: list[dict], out: Path) -> None:
    idx = np.linspace(0, len(frames) - 1, min(12, len(frames))).round().astype(int)
    idx = sorted(set(idx.tolist()) | {i for i in flagged if i < len(frames)})[:16]
    tw = 240
    th = round(frames[0][2].shape[0] * tw / frames[0][2].shape[1])
    cols = 4
    rows = (len(idx) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * (tw + 8) + 8, rows * (th + 26) + 8), (250, 250, 248))
    d = ImageDraw.Draw(sheet)
    by_t = {round(x["t"], 2): x for x in track}
    for n, i in enumerate(idx):
        t, _, col = frames[i]
        im = Image.fromarray(cv2.cvtColor(col, cv2.COLOR_BGR2RGB)).resize((tw, th))
        x, y = 8 + (n % cols) * (tw + 8), 8 + (n // cols) * (th + 26)
        sheet.paste(im, (x, y))
        tr = by_t.get(round(t, 2))
        if tr:
            b = tr["box"]
            d.rectangle([x + b[0] * tw, y + b[1] * th, x + b[2] * tw, y + b[3] * th], outline=(90, 160, 255), width=2)
        red = i in flagged
        if red:
            d.rectangle([x - 3, y - 3, x + tw + 2, y + th + 2], outline=(220, 30, 30), width=3)
        d.text((x + 2, y + th + 5), f"{t:.1f} s" + ("  check" if red else ""), fill=(200, 20, 20) if red else (40, 40, 40))
    sheet.save(out, quality=88)


def check(video: Path, start_image: Path | None = None, box: tuple | None = None, sheet: Path | None = None,
          lit: bool = False) -> dict:
    """Run the motion check. box: the product on the first frame (fractions x0, y0, x1, y1), if known. lit: the
    clip's light moves on purpose (a key light sweeping across), so its brightness changing is not a fault: a
    sweeping light was reported as "doesn't start on your picture" and as flicker on 5 of 7 clips (2026-12-09)."""
    frames, dur = _frames(video)
    if len(frames) < 3:
        return {"checks": [{"level": "warn", "text": "The clip is too short or could not be read."}], "track": [], "seconds": dur}
    out, flagged = [], set()
    g = [f[1] for f in frames]
    times = [f[0] for f in frames]

    if start_image is not None and Path(start_image).exists():
        im = cv2.imread(str(start_image), cv2.IMREAD_GRAYSCALE)
        if im is not None:
            im = cv2.resize(im, (g[0].shape[1], g[0].shape[0])).astype(np.float32)
            if lit:                     # take the light out of both (it starts elsewhere on the picture on purpose), then
                sig = max(im.shape) / 10    # see whether the same things are in the same places
                na, nb = (cv2.GaussianBlur(x / (cv2.GaussianBlur(x, (0, 0), sig) + 8.0), (0, 0), 2) for x in (im, g[0]))
                ok = float(np.corrcoef(na.ravel(), nb.ravel())[0, 1]) >= START_LIT
            else:
                ok = float(np.abs(im - g[0]).mean()) < START_DIFF
            out.append({"level": "ok" if ok else "warn", "t": 0.0,
                        "text": "Starts on your picture." if ok else "The clip doesn't start on your picture: the opening frame differs."})

    d = np.array([float(np.abs(g[i] - g[i - 1]).mean()) for i in range(1, len(g))])
    med = float(np.median(d)) if len(d) else 0.0
    lum = np.array([x.mean() for x in g])
    spikes = [i + 1 for i, v in enumerate(d) if v > max(4 * med, JUMP_MIN)]
    # a spike that is mostly the whole picture getting brighter or darker is flicker, not a jump
    bright = {i for i in spikes if abs(lum[i] - lum[i - 1]) >= 0.6 * d[i - 1]}
    jumps = [i for i in spikes if i not in bright]
    for i in jumps[:3]:
        flagged.add(i)
        out.append({"level": "warn", "t": round(times[i], 1), "text": f"Sudden jump at {times[i]:.1f} s: a cut or a glitch, not smooth motion."})
    if not jumps:
        out.append({"level": "ok", "text": "No sudden jumps."})

    k = 2
    flick = [] if lit else sorted({i for i in range(len(lum)) if abs(lum[i] - np.median(lum[max(0, i - k):i + k + 1])) > FLICKER
                                    and i not in jumps} | {i for i in bright})
    flick = [i for n, i in enumerate(flick) if n == 0 or i - flick[n - 1] > 1]       # one report per pulse
    for i in flick[:2]:
        flagged.add(i)
        out.append({"level": "warn", "t": round(times[i], 1), "text": f"Brightness flickers at {times[i]:.1f} s."})
    if lit:
        out.append({"level": "ok", "text": "The light moves across on purpose (a key light sweep)."})
    elif not flick:
        out.append({"level": "ok", "text": "No flicker."})

    if d.size and float(d.max()) < 0.6:
        out.append({"level": "info", "text": "The clip barely moves."})

    track = _track(frames, box) if box else []
    handled = _handling(frames, track) if track else []
    for a, b in handled[:2]:
        out.append({"level": "check", "t": a, "text": f"A hand is on or over the product from {a:.1f} to {b:.1f} s. "
                    "This check can't tell whether the action is physically right (a held object sticking to the fingers "
                    "or floating, hands appearing or vanishing, hardware moving the wrong way): watch this part yourself."})
    if box and track:
        morph = [x for x in track[1:] if x["prev"] < MORPH]
        for x in morph[:3]:
            i = next((n for n, f in enumerate(frames) if round(f[0], 2) == x["t"]), None)
            if i is not None:
                flagged.add(i)
            out.append({"level": "warn", "t": x["t"], "text": f"The product changes shape or detail at {x['t']:.1f} s. Look closely before using it."})
        drift = next((x for x in track if x["start"] < DRIFT), None)
        if drift and not morph:
            out.append({"level": "check", "t": drift["t"], "text": f"By {drift['t']:.1f} s the product looks quite different from the start. "
                        "A camera move can do this; check the shape and hardware."})
        if not morph and not drift and not handled:     # with a hand over it the follower can slide onto the hand
            out.append({"level": "ok", "text": "The product keeps its look all the way through."})
        edge = next((x for x in track if x["box"][0] < 0.01 or x["box"][2] > 0.99 or x["box"][1] < 0.01 or x["box"][3] > 0.99), None)
        if edge and edge["t"] > 0:
            out.append({"level": "info", "t": edge["t"], "text": f"The product reaches the edge of the frame at {edge['t']:.1f} s."})
    elif not box:
        out.append({"level": "info", "text": "Mark the product on the first frame to have it followed through the clip."})
    if sheet is not None:
        _sheet(frames, flagged, track, sheet)
    worst = "warn" if any(c["level"] == "warn" for c in out) else "check" if any(c["level"] == "check" for c in out) else "ok"
    return {"checks": out, "verdict": worst, "seconds": round(dur, 2),
            "track": [{"t": x["t"], "start": x["start"], "prev": x["prev"], "box": [round(v, 4) for v in x["box"]]} for x in track]}
