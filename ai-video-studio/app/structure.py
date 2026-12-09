"""Copy the structure of an ad someone likes: its cuts, shot lengths, camera moves and look, never its content.

Measured on this computer, free:
- cuts: where the picture changes all at once (colour histogram and frame difference, against the clip's own
  typical change), so the number of shots and each one's length (the pace)
- camera move per shot: optical flow split into zoom (push in / pull back), sideways and up/down travel, and
  shake (handheld); little of each is a static shot
- look: brightness, contrast, saturation and warmth, said in words a still prompt understands
The result fills a storyboard: the same number of shots, lengths and moves, with the shots' content left to the
person (or to a Claude description of each shot's size and angle, which costs a few cents).
"""
from pathlib import Path

import cv2
import numpy as np

SAMPLE_FPS = 12
W = 240
MIN_SHOT = 0.4          # seconds: shorter "shots" are flashes or glitches, merged into their neighbour


def _frames(video: Path):
    cap = cv2.VideoCapture(str(video))
    fps = cap.get(cv2.CAP_PROP_FPS) or 24.0
    step = max(1, round(fps / SAMPLE_FPS))
    out, i = [], 0
    while True:
        ok, fr = cap.read()
        if not ok:
            break
        if i % step == 0:
            h = round(fr.shape[0] * W / fr.shape[1])
            out.append((i / fps, cv2.resize(fr, (W, h), interpolation=cv2.INTER_AREA)))
        i += 1
    cap.release()
    return out, i / fps if fps else 0.0


def cuts(frames) -> list[float]:
    """Times where a new shot starts (not counting 0)."""
    if len(frames) < 3:
        return []
    hist = []
    for _, f in frames:
        hsv = cv2.cvtColor(f, cv2.COLOR_BGR2HSV)
        hh = cv2.calcHist([hsv], [0, 1], None, [16, 8], [0, 180, 0, 256])
        hist.append(cv2.normalize(hh, None).flatten())
    gray = [cv2.cvtColor(f, cv2.COLOR_BGR2GRAY).astype(np.float32) for _, f in frames]
    score = []
    for i in range(1, len(frames)):
        hd = 1 - float(cv2.compareHist(hist[i - 1], hist[i], cv2.HISTCMP_CORREL))
        pd = float(np.abs(gray[i] - gray[i - 1]).mean()) / 255
        score.append(hd + pd)
    score = np.array(score)
    base = np.median(score) + 1e-6
    out = []
    for i, sc in enumerate(score, start=1):
        if sc > max(8 * base, 0.08) and sc >= score[max(0, i - 3):i + 2].max():   # a same-room cut scored 0.195; motion 0.02
            t = frames[i][0]
            if not out or t - out[-1] >= MIN_SHOT:
                out.append(round(t, 2))
    return out


def camera_move(frames, t0: float, t1: float) -> str:
    """The camera move of one shot: tracked points fitted to one scale-and-shift per step (RANSAC), so depth,
    light passing over or a hand moving doesn't count. Flow averaged over the picture read a push in centred on the
    product as handheld and a pull back as static (2026-12-09)."""
    seg = [(t, cv2.cvtColor(f, cv2.COLOR_BGR2GRAY)) for t, f in frames if t0 + 0.05 <= t <= t1 - 0.05]
    if len(seg) < 4:
        return "Static"
    h, w = seg[0][1].shape
    logs, txs, tys, dts = [], [], [], []
    for (ta, a), (tb, b) in zip(seg[::2], seg[2::2]):
        pts = cv2.goodFeaturesToTrack(a, 300, 0.01, 6)
        if pts is None or len(pts) < 12:
            continue
        nxt, st, _ = cv2.calcOpticalFlowPyrLK(a, b, pts, None)
        good = st.ravel() == 1
        if good.sum() < 12:
            continue
        m, _ = cv2.estimateAffinePartial2D(pts[good], nxt[good], method=cv2.RANSAC, ransacReprojThreshold=1.5)
        if m is None:
            continue
        sc = float(np.hypot(m[0, 0], m[1, 0]))
        # the shift of the picture's centre, after the scale about the top-left corner is taken out
        cx, cy = w / 2, h / 2
        tx = float(m[0, 0] * cx + m[0, 1] * cy + m[0, 2] - cx)
        ty = float(m[1, 0] * cx + m[1, 1] * cy + m[1, 2] - cy)
        logs.append(np.log(sc))
        txs.append(tx)
        tys.append(ty)
        dts.append(tb - ta)
    if len(logs) < 2:
        return "Static"
    dur = float(sum(dts))
    zoom = (np.exp(sum(logs)) - 1) * 100 / dur                       # % bigger per second
    tx, ty = sum(txs) / w * 100 / dur, sum(tys) / w * 100 / dur      # % of the width per second
    steps = np.hypot(np.array(txs), np.array(tys)) / w * 100 / np.mean(dts)
    jitter = float(np.std(np.diff(txs)) + np.std(np.diff(tys))) / w * 100 / np.mean(dts) if len(txs) > 2 else 0.0
    if jitter > 3 and jitter > 1.5 * max(abs(tx), abs(ty), 0.1):
        return "Handheld"
    if abs(zoom) >= 0.8 and abs(zoom) >= 0.6 * max(abs(tx), abs(ty)):
        return "Push in" if zoom > 0 else "Pull back"
    if max(abs(tx), abs(ty)) < 0.5 and float(np.median(steps)) < 1.0:
        return "Static"
    if abs(tx) >= abs(ty):
        return "Slide sideways"
    return "Tilt up"


def look(frames) -> dict:
    """Brightness, contrast, saturation and warmth, measured and in words."""
    px = np.concatenate([f.reshape(-1, 3) for _, f in frames[::max(1, len(frames) // 24)]]).astype(np.float32)
    b, g, r = px[:, 0], px[:, 1], px[:, 2]
    lum = 0.114 * b + 0.587 * g + 0.299 * r
    hsv = cv2.cvtColor(px.reshape(1, -1, 3).astype(np.uint8), cv2.COLOR_BGR2HSV).reshape(-1, 3)
    m = {"brightness": round(float(lum.mean()) / 255, 2), "contrast": round(float(lum.std()) / 128, 2),
         "saturation": round(float(hsv[:, 1].mean()) / 255, 2), "warmth": round(float((r - b).mean()) / 255, 3)}
    words = [("bright, airy" if m["brightness"] > 0.62 else "dark, moody" if m["brightness"] < 0.35 else "balanced exposure"),
             ("high contrast" if m["contrast"] > 0.5 else "soft, low contrast" if m["contrast"] < 0.3 else "moderate contrast"),
             ("vivid colour" if m["saturation"] > 0.45 else "muted palette" if m["saturation"] < 0.2 else "natural colour"),
             ("warm light" if m["warmth"] > 0.06 else "cool light" if m["warmth"] < -0.03 else "neutral white balance")]
    m["text"] = ", ".join(words)
    return m


def analyse(video: Path) -> dict:
    frames, dur = _frames(video)
    if len(frames) < 3:
        raise ValueError("The video is too short or couldn't be read.")
    cs = cuts(frames)
    bounds = [0.0] + cs + [round(dur, 2)]
    shots = []
    for t0, t1 in zip(bounds, bounds[1:]):
        if t1 - t0 < 0.05:
            continue
        shots.append({"start": t0, "end": t1, "seconds": round(t1 - t0, 2), "camera": camera_move(frames, t0, t1)})
    lk = look(frames)
    avg = dur / max(1, len(shots))
    pace = ("fast cutting" if avg < 1.5 else "steady cutting" if avg < 3.5 else "slow, lingering shots")
    return {"seconds": round(dur, 2), "shots": shots, "look": lk,
            "pace": {"shots": len(shots), "average": round(avg, 2), "text": f"{pace}, {len(shots)} shots, {avg:.1f} s on average"}}


def to_storyboard(a: dict, product: str = "the product") -> dict:
    """Storyboard lines with the ad's structure: each shot's length and move; what it shows is left to fill in."""
    lines = [f"Shot {i + 1} ({s['seconds']:.1f} s): {product} - describe what this shot shows // {s['camera']}"
             for i, s in enumerate(a["shots"][:8])]
    look_text = f"{a['look']['text']}; {a['pace']['text']}."
    secs = [s["seconds"] for s in a["shots"][:8]]
    return {"shots": "\n".join(lines), "look": look_text[0].upper() + look_text[1:],
            "shot_seconds": max(2, min(10, round(sum(secs) / max(1, len(secs))))), "lengths": secs,
            "note": ("Only the first 8 shots are used." if len(a["shots"]) > 8 else "")}
