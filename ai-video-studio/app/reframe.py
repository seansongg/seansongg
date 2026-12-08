"""One film, every shape: 9:16, 4:5, 1:1 and 16:9 without cutting the product.

With the product's path through the film (from the motion check, once the product is marked on each shot),
the new frame follows the product smoothly, never faster than a calm pan, and always keeps the whole product
inside with a margin. When it can't (the product is wider than the new frame, the crop would blow up less than
half of the picture, or the product's place is unknown for part of the film) the whole picture is shown on a
blurred fill instead, and the reason is given. A centre crop is never used: it is what cuts products off.
"""
import subprocess
from pathlib import Path

import cv2
import numpy as np

from . import finishing, media

MIN_KEEP = 0.5        # a crop must keep at least half of the picture's width (or height)
MARGIN = 0.04         # space kept around the product inside the new frame, as a share of the frame
MAX_PAN = 0.012       # the frame moves at most this share of the picture per frame (a calm pan)
SURE_TRACK = 0.6      # the product must look like itself from one moment to the next to be followed


def _interp(path: list[tuple], t: float) -> list | None:
    if not path:
        return None
    if t <= path[0][0]:
        return path[0][1]
    for (t0, b0, *_), (t1, b1, *_) in zip(path, path[1:]):
        if t0 <= t <= t1:
            k = (t - t0) / (t1 - t0) if t1 > t0 else 0
            return [a + (b - a) * k for a, b in zip(b0, b1)]
    return path[-1][1]


def plan(src_w: int, src_h: int, size: tuple[int, int], path: list[tuple] | None, duration: float) -> dict:
    """Decide follow (crop that tracks the product) or fill (whole picture on a blurred fill), and why."""
    w, h = size
    a = w / h
    if abs(src_w / src_h - a) < 0.02:
        return {"mode": "same", "why": "Same shape as the film."}
    cw, ch = (src_h * a, src_h) if src_w / src_h > a else (src_w, src_w / a)
    keep = cw / src_w if cw < src_w else ch / src_h
    if keep < MIN_KEEP:
        return {"mode": "fill", "why": f"Cropping to this shape would keep only {keep:.0%} of the picture and look soft; "
                                       "the whole picture is shown on a blurred fill."}
    if not path:
        return {"mode": "fill", "why": "The product's place in the film isn't known (mark it on each shot), so the whole "
                                       "picture is shown on a blurred fill rather than risk cutting it."}
    if any(len(x) > 2 and x[2] is not None and x[2] < SURE_TRACK for x in path):
        return {"mode": "fill", "why": "The product couldn't be followed reliably through the whole film, so the whole "
                                       "picture is shown on a blurred fill rather than risk cutting it."}
    span_t = (path[0][0], path[-1][0])
    if span_t[0] > 0.5 or span_t[1] < duration - 0.8:
        return {"mode": "fill", "why": "The product's place is known for only part of the film, so the whole picture is "
                                       "shown on a blurred fill."}
    widest = max((x[1][2] - x[1][0]) * src_w for x in path)
    tallest = max((x[1][3] - x[1][1]) * src_h for x in path)
    if widest > cw * (1 - 2 * MARGIN) or tallest > ch * (1 - 2 * MARGIN):
        return {"mode": "fill", "why": "The product is bigger than this shape's frame at some point, so the whole picture "
                                       "is shown on a blurred fill instead of cutting it."}
    return {"mode": "follow", "crop": (cw, ch), "keep": keep,
            "why": f"The frame follows the product ({keep:.0%} of the picture kept); the whole product stays in view."}


def _centres(path, n, fps, src_w, src_h, cw, ch) -> list[tuple[float, float]]:
    """Smoothed crop-window centres, one per frame, always containing the product's box with a margin."""
    out, cx, cy = [], None, None
    lim_x, lim_y = MAX_PAN * src_w, MAX_PAN * src_h
    mx, my = MARGIN * cw, MARGIN * ch
    for i in range(n):
        b = _interp(path, i / fps)
        bx0, by0, bx1, by1 = b[0] * src_w, b[1] * src_h, b[2] * src_w, b[3] * src_h
        tx, ty = (bx0 + bx1) / 2, (by0 + by1) / 2
        if cx is None:
            cx, cy = tx, ty
        cx += float(np.clip(tx - cx, -lim_x, lim_x))
        cy += float(np.clip(ty - cy, -lim_y, lim_y))
        # the product must stay inside: push the window when smoothing lags behind
        cx = min(max(cx, bx1 + mx - cw / 2), bx0 - mx + cw / 2)
        cy = min(max(cy, by1 + my - ch / 2), by0 - my + ch / 2)
        cx = min(max(cx, cw / 2), src_w - cw / 2)
        cy = min(max(cy, ch / 2), src_h - ch / 2)
        out.append((cx, cy))
    return out


def render(src: Path, out: Path, size: tuple[int, int], path: list[tuple[float, list]] | None) -> dict:
    """Make one shape of the film. Returns the plan used (mode and why)."""
    meta = media.probe(src)
    src_w, src_h, dur = meta.get("width"), meta.get("height"), meta.get("seconds") or 0
    p = plan(src_w, src_h, size, path, dur)
    w, h = size
    audio = ["-i", str(src), "-map", "0:v", "-map", "1:a?", "-c:a", "aac", "-b:a", "192k", "-shortest"]
    if p["mode"] in ("same", "fill"):
        fit = "crop" if p["mode"] == "same" else "blur"
        finishing._run(finishing.FF + ["-i", str(src), "-filter_complex", finishing._fit(fit, w, h, "0:v", "v"), "-map", "[v]",
                                       "-map", "0:a?", "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "aac",
                                       "-b:a", "192k", "-movflags", "+faststart", str(out)], f"{w}x{h} version")
        return p
    cap = cv2.VideoCapture(str(src))
    fps = cap.get(cv2.CAP_PROP_FPS) or 24.0
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) or int(dur * fps)
    cw, ch = p["crop"]
    centres = _centres(path, max(1, n), fps, src_w, src_h, cw, ch)
    enc = subprocess.Popen(finishing.FF + ["-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{w}x{h}", "-r", f"{fps:.3f}", "-i", "-"]
                           + audio + ["-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out)],
                           stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    i = 0
    try:
        while True:
            ok, fr = cap.read()
            if not ok:
                break
            cx, cy = centres[min(i, len(centres) - 1)]
            x0, y0 = int(round(cx - cw / 2)), int(round(cy - ch / 2))
            crop = fr[y0:y0 + int(round(ch)), x0:x0 + int(round(cw))]
            enc.stdin.write(cv2.resize(crop, (w, h), interpolation=cv2.INTER_LANCZOS4).tobytes())
            i += 1
    finally:
        cap.release()
        enc.stdin.close()
        err = enc.stderr.read().decode(errors="replace")
        enc.wait()
    if enc.returncode:
        raise RuntimeError(f"{w}x{h} version failed: {err[-300:]}")
    return p


def film_path(clips: list[dict], crossfade: float) -> list[tuple[float, list]] | None:
    """The product's path through a joined film from each clip's motion-check track. None when any clip has none.
    clips: [{"seconds": float, "track": [{"t", "box"}]}] in order."""
    out, start = [], 0.0
    for c in clips:
        tr = [x for x in (c.get("track") or []) if x.get("box")]
        if not tr:
            return None
        out += [(start + x["t"], x["box"], x.get("prev")) for x in tr]
        start += max(0.0, c["seconds"] - crossfade)
    return sorted(out, key=lambda x: x[0])
