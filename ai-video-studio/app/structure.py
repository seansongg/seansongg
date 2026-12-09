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
MIN_SHOT_EDGE = 0.8     # the first or last shot shorter than this is a fade, not a shot
INLIERS = 0.6           # share of tracked points that must fit a step's move for it to count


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


def _change(hist, gray, i, j) -> float:
    hd = 1 - float(cv2.compareHist(hist[i], hist[j], cv2.HISTCMP_CORREL))
    return hd + float(np.abs(gray[i] - gray[j]).mean()) / 255


DIP = 0.2              # a frame this dark next to lit shots on both sides is a dip to black between shots
DIP_LIT = 3.0          # mean grey (0-255) the shots around it must reach, so a black screen isn't counted


def _dips(lum: list[float], times: list[float]) -> list[float]:
    """Dips to black: each shot lit up out of black and faded back into it. A dark watch ad cut this way changes
    only a little from frame to frame (scores 0.01-0.04 against a cut's 0.13+), so 8 shots read as 4 (2026-12-09)."""
    n, k, w = len(lum), round(1.5 * SAMPLE_FPS), 3
    hits = []
    for i in range(1, n - 1):
        if lum[i] > min(lum[max(0, i - w):i + w + 1]):
            continue
        before, after = max(lum[max(0, i - k):i]), max(lum[i + 1:i + 1 + k])
        lit = min(before, after)
        if lit >= DIP_LIT and lum[i] <= DIP * lit:
            hits.append(i)
    out, run = [], []
    for i in hits:                                                  # a run of black frames: one dip, at its middle
        if run and times[i] - times[run[-1]] > 0.4:
            out.append(times[run[len(run) // 2]])
            run = []
        run.append(i)
    if run:
        out.append(times[run[len(run) // 2]])
    return out


def cuts(frames) -> list[float]:
    """Times where a new shot starts (not counting 0): hard cuts, and dissolves that change the picture over half a
    second or more. A 1950s ad that changes scene mostly by dissolves came out as a 17 s shot and 0.1 s slivers
    when only frame-to-frame jumps counted (2026-12-09)."""
    if len(frames) < 3:
        return []
    hist, gray = [], []
    for _, f in frames:
        hsv = cv2.cvtColor(f, cv2.COLOR_BGR2HSV)
        hist.append(cv2.normalize(cv2.calcHist([hsv], [0, 1], None, [16, 8], [0, 180, 0, 256]), None).flatten())
        gray.append(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY).astype(np.float32))
    n = len(frames)
    hard = np.array([_change(hist, gray, i - 1, i) for i in range(1, n)])
    k = max(2, SAMPLE_FPS // 2)                                     # half a second apart: a dissolve's whole change
    slow = np.array([_change(hist, gray, max(0, i - k), min(n - 1, i + k)) for i in range(n)])
    found = []
    base = np.median(hard) + 1e-6

    def calm(j):
        # the steadier of the two shots a cut joins, about a second each side: against the whole clip's typical
        # change, a cut into a fast slide that filled most of the clip (0.23 against 0.12 a frame) was missed
        a, b = hard[max(0, j - 1 - SAMPLE_FPS):j - 1], hard[j:j + SAMPLE_FPS]
        sides = [float(np.median(s)) for s in (a, b) if len(s)]
        return min([base] + sides) + 1e-6
    over = [i for i, sc in enumerate(hard, start=1) if sc > max(8 * calm(i), 0.08)]   # a same-room cut scored 0.195; motion 0.02
    runs, cur = [], []
    for i in over:
        if cur and i - cur[-1] > 1:
            runs.append(cur)
            cur = []
        cur.append(i)
    if cur:
        runs.append(cur)
    for r in runs:
        if len(r) <= 2:                                             # a cut: one or two frames of sudden change
            i = max(r, key=lambda j: hard[j - 1])
            found.append((frames[i][0], hard[i - 1], True))
        else:                                                       # every frame of a dissolve changes a little: one
            i = r[len(r) // 2]                                      # transition at its middle (it split in two before)
            found.append((frames[i][0], float(hard[[j - 1 for j in r]].sum()), False))
    sbase = np.median(slow) + 1e-6
    hi = [i for i in range(k, n - k) if slow[i] > max(4 * sbase, 0.35)]
    regions, cur = [], []
    for i in hi:                                                    # dissolves: one region of slow, large change,
        if cur and i - cur[-1] > 1:                                 # its transition at the middle (its edges both
            regions.append(cur)                                     # peaked and split one dissolve in two)
            cur = []
        cur.append(i)
    if cur:
        regions.append(cur)
    for r in regions:
        i = r[len(r) // 2]
        found.append((frames[i][0], float(slow[r].max()), False))
    dips = _dips([float(g.mean()) for g in gray], [t for t, _ in frames])
    for t in dips:
        found.append((t, 1.0, True))
    found.sort()
    out = []
    for t, sc, is_hard in found:                                    # one transition, however it was found; a hard
        if out and not is_hard and not out[-1][2] and t - out[-1][0] < 1.2:
            # two halves of one dissolve between scenes of similar colour (its middle looked least like either end)
            out[-1] = ((out[-1][0] + t) / 2, max(sc, out[-1][1]), False)
            continue
        # a cut then a dip to black are two shots down to MIN_SHOT (a 0.74 s macro between a cut and a dip was lost
        # at 0.8, 2026-12-09). Two cuts that close, or a "cut" just after a dip, are mostly a splash or a shot lighting
        # up out of black (a coffee ad split falling beans in two); a cut and a dissolve's middle are one transition
        close = MIN_SHOT if out and out[-1][2] and out[-1][0] not in dips and t in dips else 0.8
        if out and t - out[-1][0] < close:
            pt, psc, ph = out[-1]                                   # (it moved a cut 0.25 s early, 2026-12-09)
            if (is_hard and not ph) or (is_hard == ph and sc > psc):
                out[-1] = (t, sc, is_hard)
            continue
        out.append((t, sc, is_hard))
    end = frames[-1][0]
    # a fade in or out at either end isn't a shot of its own
    return [round(t, 2) for t, _, _ in out if MIN_SHOT_EDGE <= t <= end - MIN_SHOT_EDGE]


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
        m, inl = cv2.estimateAffinePartial2D(pts[good], nxt[good], method=cv2.RANSAC, ransacReprojThreshold=1.5)
        # most points must agree on the move: while light sweeps in or out of black, highlights slide over the metal
        # and 5 of 30 points fit some wild move, which read slow, steady shots of a watch as handheld (2026-12-09)
        if m is None or inl is None or int(inl.sum()) < max(10, INLIERS * int(good.sum())):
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
    if jitter > 4 and jitter > 1.5 * max(abs(tx), abs(ty), 0.1):
        return "Handheld"
    if abs(zoom) >= 0.8 and abs(zoom) >= 0.6 * max(abs(tx), abs(ty)):
        return "Push in" if zoom > 0 else "Pull back"
    if max(abs(tx), abs(ty)) < 0.5 and float(np.median(steps)) < 1.0:
        return "Static"
    if abs(tx) >= abs(ty):
        return "Slide sideways"
    return "Tilt up"


FADE_DARK = 0.25       # a shot's first or last frames this dark against its brightest moment rise or fall from black


def fade(frames, t0: float, t1: float) -> str:
    """'in', 'out', 'both' or '': whether the shot lights up out of black and fades back into it. A dark watch ad
    did this in every shot; copied as plain cuts between evenly lit stills it read as a slideshow (2026-12-09)."""
    lum = [float(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY).mean()) for t, f in frames if t0 <= t < t1]
    if len(lum) < 4:
        return ""
    peak = max(lum)
    if peak < 3:
        return ""
    edge = max(1, len(lum) // 8)
    fin = min(lum[:edge]) <= FADE_DARK * peak            # a cut lands on a dip's darkest frame, so the edge's darkest
    fout = min(lum[-edge:]) <= FADE_DARK * peak
    return "both" if fin and fout else "in" if fin else "out" if fout else ""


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


def analyse(video: Path, start: float = 0.0, end: float | None = None) -> dict:
    """start/end: the part of the video that is the ad. A phone screen recording of an ad also had the player's
    buttons before it and the next-video screen and control centre after it, each read as a shot (2026-12-09)."""
    frames, dur = _frames(video)
    start = max(0.0, float(start or 0.0))
    stop = min(dur, float(end)) if end else dur
    if stop - start < 1.0:
        raise ValueError("The part to read is shorter than a second.")
    frames = [(round(t - start, 4), f) for t, f in frames if start <= t <= stop]
    dur = stop - start
    if len(frames) < 3:
        raise ValueError("The video is too short or couldn't be read.")
    cs = cuts(frames)
    bounds = [0.0] + cs + [round(dur, 2)]
    shots = []
    for t0, t1 in zip(bounds, bounds[1:]):
        if t1 - t0 < 0.05:
            continue
        shots.append({"start": t0, "end": t1, "seconds": round(t1 - t0, 2), "camera": camera_move(frames, t0, t1),
                      "fade": fade(frames, t0, t1)})
    for a, b in zip(shots, shots[1:]):        # the dark frames between two shots fall to the later one: the earlier
        if b["fade"] in ("in", "both") and a["fade"] in ("", "in"):    # one fades out into that same black
            a["fade"] = "both" if a["fade"] == "in" else "out"
    lk = look(frames)
    bpm = _tempo(video, start, stop)
    avg = dur / max(1, len(shots))
    pace = ("fast cutting" if avg < 1.5 else "steady cutting" if avg < 3.5 else "slow, lingering shots")
    return {"seconds": round(dur, 2), "shots": shots, "look": lk, "bpm": bpm,
            "pace": {"shots": len(shots), "average": round(avg, 2), "text": f"{pace}, {len(shots)} shots, {avg:.1f} s on average"}}


def _tempo(video: Path, start: float, stop: float) -> float | None:
    """The tempo of the ad's music (BPM), or None without a steady pulse or any sound. The film's music was a calm
    piano brief whatever the ad it copied: a dark watch ad ran at 130 BPM (2026-12-09)."""
    import subprocess
    import tempfile
    from . import beats
    with tempfile.TemporaryDirectory() as d:
        wav = Path(d) / "a.wav"
        r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{start:.2f}", "-t", f"{stop - start:.2f}", "-i", str(video),
                            "-vn", "-ac", "1", "-ar", "44100", str(wav)], capture_output=True, timeout=120)
        if r.returncode or not wav.exists() or wav.stat().st_size < 1000:
            return None
        try:
            _, bpm = beats.beats(wav)
        except Exception:  # noqa: BLE001 - no tempo is fine
            return None
    return round(bpm, 1) if bpm else None


def to_storyboard(a: dict, product: str = "the product") -> dict:
    """Storyboard lines with the ad's structure: each shot's length and move; what it shows is left to fill in."""
    lines = [f"Shot {i + 1} ({s['seconds']:.1f} s): {product} - describe what this shot shows // {s['camera']}"
             for i, s in enumerate(a["shots"][:8])]
    look_text = f"{a['look']['text']}; {a['pace']['text']}."
    secs = [s["seconds"] for s in a["shots"][:8]]
    fades = [s.get("fade", "") for s in a["shots"][:8]]
    return {"shots": "\n".join(lines), "look": look_text[0].upper() + look_text[1:],
            "shot_seconds": max(2, min(10, round(sum(secs) / max(1, len(secs))))), "lengths": secs,
            "fades": fades if any(fades) else None, "music_bpm": a.get("bpm"),
            "note": ("Only the first 8 shots are used." if len(a["shots"]) > 8 else "")}
