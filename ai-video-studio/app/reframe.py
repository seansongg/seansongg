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


def _crop_dims(src_w: int, src_h: int, size: tuple[int, int]) -> tuple[float, float, float]:
    a = size[0] / size[1]
    cw, ch = (src_h * a, src_h) if src_w / src_h > a else (src_w, src_w / a)
    return cw, ch, (cw / src_w if cw < src_w else ch / src_h)


def _blur_fill(fr: np.ndarray, w: int, h: int) -> np.ndarray:
    """The whole picture on a blurred, slightly darker copy of itself."""
    sh, sw = fr.shape[:2]
    cover = max(w / sw, h / sh)
    bg = cv2.resize(fr, (max(w, round(sw * cover)), max(h, round(sh * cover))), interpolation=cv2.INTER_AREA)
    y0, x0 = (bg.shape[0] - h) // 2, (bg.shape[1] - w) // 2
    bg = bg[y0:y0 + h, x0:x0 + w]
    small = cv2.GaussianBlur(cv2.resize(bg, (max(1, w // 8), max(1, h // 8)), interpolation=cv2.INTER_AREA), (0, 0), 4)
    bg = (cv2.resize(small, (w, h), interpolation=cv2.INTER_LINEAR) * 0.9).astype(np.uint8)
    fit = min(w / sw, h / sh)
    fw, fh = round(sw * fit), round(sh * fit)
    fg = cv2.resize(fr, (fw, fh), interpolation=cv2.INTER_AREA)
    bg[(h - fh) // 2:(h - fh) // 2 + fh, (w - fw) // 2:(w - fw) // 2 + fw] = fg
    return bg


def plan_shots(src_w: int, src_h: int, size: tuple[int, int], path: list[tuple] | None,
               segments: list[tuple[float, float, str]]) -> list[dict]:
    """Decide each shot on its own: follow the product where it fits, crop a detail shot around its centre (cutting
    into a macro is how a detail reads), and use the blurred fill only for shots that need it."""
    cw, ch, keep = _crop_dims(src_w, src_h, size)
    out = []
    for t0, t1, kind in segments:
        # the end is exclusive: the next shot's first moment sits exactly on it
        sub = [(t - t0, b, *rest) for t, b, *rest in (path or []) if t0 - 1e-6 <= t < t1 - 1e-6]
        p = plan(src_w, src_h, size, sub, t1 - t0)
        if p["mode"] == "follow":
            out.append({"t0": t0, "t1": t1, "mode": "follow", "path": sub, "crop": p["crop"]})
        elif kind == "detail" and keep >= MIN_KEEP:
            b = _interp(sub, (t1 - t0) / 2) if sub else [0.25, 0.25, 0.75, 0.75]
            cx = min(max((b[0] + b[2]) / 2 * src_w, cw / 2), src_w - cw / 2)
            cy = min(max((b[1] + b[3]) / 2 * src_h, ch / 2), src_h - ch / 2)
            out.append({"t0": t0, "t1": t1, "mode": "detail", "centre": (cx, cy), "crop": (cw, ch)})
        else:
            out.append({"t0": t0, "t1": t1, "mode": "fill", "why": p["why"]})
    return out


def render(src: Path, out: Path, size: tuple[int, int], path: list[tuple[float, list]] | None,
           segments: list[tuple[float, float, str]] | None = None) -> dict:
    """Make one shape of the film. Returns the plan used (mode and why). With the film's shots (start, end, size),
    each shot is decided on its own instead of the whole film at once."""
    meta = media.probe(src)
    src_w, src_h, dur = meta.get("width"), meta.get("height"), meta.get("seconds") or 0
    p = plan(src_w, src_h, size, path, dur)
    w, h = size
    if p["mode"] == "fill" and segments and len(segments) > 1 and _crop_dims(src_w, src_h, size)[2] >= MIN_KEEP:
        return _render_shots(src, out, size, path, segments, src_w, src_h, dur)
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


DETAIL_KEEP = 0.6      # a detail crop must keep this share of the shot's detail, else the whole picture is shown


def detail_window(frames: list, cw: float, ch: float) -> tuple[float, float, float]:
    """Where a crop of cw x ch keeps the most of a macro shot's detail (edges, highlights) across these frames: the
    centre and the share of the detail it keeps. Cropping around the product's middle dropped a mug's gold rim from
    the square version, leaving a plain teal frame (2026-12-11)."""
    acc = None
    for fr in frames:
        g = cv2.cvtColor(fr, cv2.COLOR_BGR2GRAY).astype("float32")
        e = cv2.magnitude(cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3), cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3))
        e[e < 40] = 0                                                   # grain and compression noise are not detail
        hsv = cv2.cvtColor(fr, cv2.COLOR_BGR2HSV).astype("float32")
        e += 0.5 * hsv[..., 2] * (hsv[..., 2] > 200)                    # highlights: a metal rim's sheen
        acc = e if acc is None else acc + e
    H, W = acc.shape
    total = float(acc.sum())
    if total <= 0:                                   # nothing that reads as detail: show the whole picture
        return W / 2, H / 2, 0.0
    cols, rows = acc.sum(0), acc.sum(1)
    def best(line, size, n):                         # the window of this size with the most detail along one axis
        size = max(1, int(round(min(size, n))))
        c = np.concatenate([[0.0], np.cumsum(line)])
        sums = c[size:] - c[:-size]
        i = int(sums.argmax())
        return i + size / 2, float(sums[i])
    cx, sx = best(cols, cw, W) if cw < W - 1 else (W / 2, total)
    cy, sy = best(rows, ch, H) if ch < H - 1 else (H / 2, total)
    return cx, cy, min(sx, sy) / total


def _detail_frames(cap, t0: float, t1: float, n: int = 5) -> list:
    out = []
    for k in range(n):
        cap.set(cv2.CAP_PROP_POS_MSEC, (t0 + (t1 - t0) * (k + 0.5) / n) * 1000)
        ok, fr = cap.read()
        if ok:
            out.append(fr)
    cap.set(cv2.CAP_PROP_POS_MSEC, 0)
    return out


def _render_shots(src: Path, out: Path, size, path, segments, src_w, src_h, dur) -> dict:
    w, h = size
    shots = plan_shots(src_w, src_h, size, path, segments)
    cap = cv2.VideoCapture(str(src))
    fps = cap.get(cv2.CAP_PROP_FPS) or 24.0
    for s in shots:                       # a detail crop goes where the detail is, or shows the whole picture
        if s["mode"] == "detail":
            frames = _detail_frames(cap, s["t0"], s["t1"])
            if frames:
                cx, cy, kept = detail_window(frames, *s["crop"])
                if kept < DETAIL_KEEP:
                    s.update(mode="fill", why=f"A crop would keep only {kept:.0%} of the detail: shown whole on a blurred fill.")
                else:
                    cw, ch = s["crop"]
                    s["centre"] = (min(max(cx, cw / 2), src_w - cw / 2), min(max(cy, ch / 2), src_h - ch / 2))
    cap.release()
    cap = cv2.VideoCapture(str(src))
    for s in shots:
        if s["mode"] == "follow":
            n = max(1, round((s["t1"] - s["t0"]) * fps) + 1)
            s["centres"] = _centres(s["path"], n, fps, src_w, src_h, *s["crop"])
    audio = ["-i", str(src), "-map", "0:v", "-map", "1:a?", "-c:a", "aac", "-b:a", "192k", "-shortest"]
    enc = subprocess.Popen(finishing.FF + ["-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{w}x{h}", "-r", f"{fps:.3f}", "-i", "-"]
                           + audio + ["-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out)],
                           stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    i = 0
    try:
        while True:
            ok, fr = cap.read()
            if not ok:
                break
            t = i / fps
            s = next((x for x in shots if x["t0"] - 1e-6 <= t < x["t1"]), shots[-1])
            if s["mode"] == "fill":
                img = _blur_fill(fr, w, h)
            else:
                cw, ch = s["crop"]
                if s["mode"] == "follow":
                    cx, cy = s["centres"][min(max(0, round((t - s["t0"]) * fps)), len(s["centres"]) - 1)]
                else:
                    cx, cy = s["centre"]
                x0, y0 = int(round(cx - cw / 2)), int(round(cy - ch / 2))
                img = cv2.resize(fr[y0:y0 + int(round(ch)), x0:x0 + int(round(cw))], (w, h), interpolation=cv2.INTER_LANCZOS4)
            try:
                enc.stdin.write(img.tobytes())
            except BrokenPipeError:       # the encoder stopped: its own message says why
                break
            i += 1
    finally:
        cap.release()
        try:
            enc.stdin.close()
        except BrokenPipeError:
            pass
        err = enc.stderr.read().decode(errors="replace")
        enc.wait()
    if enc.returncode:
        raise RuntimeError(f"{w}x{h} version failed: {err[-300:]}")
    n = {m: sum(s["mode"] == m for s in shots) for m in ("follow", "detail", "fill")}
    bits = [f"{n['follow']} shot(s) follow the product"] if n["follow"] else []
    if n["detail"]:
        bits.append(f"{n['detail']} detail shot(s) cropped around the detail")
    if n["fill"]:
        bits.append(f"{n['fill']} shot(s) shown whole on a blurred fill so the product isn't cut")
    return {"mode": "shots", "why": "Shot by shot: " + "; ".join(bits) + ".", "shots": [s["mode"] for s in shots]}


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


def render_face(src: Path, out: Path, size: tuple[int, int]) -> dict:
    """One shape of a clip of someone speaking: cut around their face, filling the frame. A presenter's 9:16
    came out as a small landscape picture between two blurred bands, because the product rules (never cut in
    below a share of the picture) were used for a person (2026-12-10). No face found: the usual rules."""
    from . import faces
    meta = media.probe(src)
    sw, sh, dur = meta.get("width"), meta.get("height"), meta.get("seconds") or 0
    face = faces.in_video(src, 0, max(0.5, dur))
    if not face or not sw or not sh:
        return render(src, out, size, None)
    w, h = size
    if w / h < sw / sh:
        cw, ch = round(sh * w / h), sh
    else:
        cw, ch = sw, round(sw * h / w)
    cx, cy = faces.crop_centre(face, (sw, sh), size)
    x = int(min(max(cx * sw - cw / 2, 0), sw - cw))
    y = int(min(max(cy * sh - ch / 2, 0), sh - ch))
    finishing._run(finishing.FF + ["-i", str(src), "-vf", f"crop={cw}:{ch}:{x}:{y},scale={w}:{h}:flags=lanczos,setsar=1",
                                   "-map", "0:v", "-map", "0:a?", "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p",
                                   "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out)], f"{w}x{h} version")
    keep = cw * ch / (sw * sh)
    return {"mode": "face", "crop": [cw, ch], "why": f"Cut around the speaker's face ({keep:.0%} of the picture kept)."}
