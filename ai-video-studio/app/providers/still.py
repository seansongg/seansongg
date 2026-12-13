"""A clip from a still with a camera move, made on this computer: no credits, and the product can't change.

AI video redraws every frame, so products melt and hands misbehave (2026-12-08). Here nothing is redrawn: the
approved still is moved like a camera on a slider (push in, pull back, slide, tilt, a little handheld sway),
with sub-pixel motion and eased starts and ends, so it reads as a calm product shot. When the product is marked
on the still, the move centres on it and never cuts it off. With depth (app/depth.py) near things move more than
far ones, and a soft band of light crosses the picture, so it reads as filmed. Nothing in the picture moves by
itself beyond that, so it suits calm shots; for real motion (a hand, a lid opening) use a video model.
"""
import asyncio
import math
import subprocess
import time
import uuid
from pathlib import Path

import cv2
import numpy as np

from ..config import OUTPUTS
from .base import Estimate, PollResult, Provider

FPS = 24
MARGIN = 0.06            # space kept around the product inside the frame, as a share of the frame
MOVES = {                # camera preset -> (start zoom, end zoom, direction x, direction y, sway)
    "Static": (1.0, 1.03, 0, 0, 0),           # a slow breath, so it isn't a frozen frame
    "Push in": (1.0, 1.18, 0, 0, 0),
    "Pull back": (1.18, 1.0, 0, 0, 0),
    "Slide sideways": (1.12, 1.12, 1, 0, 0),
    "Orbit left": (1.08, 1.12, -1, 0, 0),
    "Orbit right": (1.08, 1.12, 1, 0, 0),
    "Tilt up": (1.12, 1.12, 0, -1, 0),
    "Handheld": (1.08, 1.08, 0, 0, 1),
}
_tasks: dict[str, dict] = {}


def _ease(t: float) -> float:
    return t * t * (3 - 2 * t)


def _size(ratio: str) -> tuple[int, int]:
    a, _, b = (ratio or "720:1280").partition(":")
    try:
        w, h = int(a), int(b)
    except ValueError:
        w, h = 720, 1280
    return w - w % 2, h - h % 2


def _range(c_img: float, win: float, b0: float | None, b1: float | None, margin: float) -> tuple[float, float]:
    """Where a window's centre may go on one axis: inside the still and, if known, keeping the product whole."""
    in_lo, in_hi = win / 2, max(win / 2, c_img - win / 2)
    lo, hi = in_lo, in_hi
    if b0 is not None and b1 - b0 + 2 * margin <= win:
        lo, hi = max(lo, b1 + margin - win / 2), min(hi, b0 - margin + win / 2)
    if lo <= hi:
        return lo, hi
    # a product that runs to the still's edge can't have its margin there: staying inside the still comes first. The
    # middle of the two limits looked 41 px past the bottom of a close-up and drew a pale band there (2026-12-13)
    mid = min(max((lo + hi) / 2, in_lo), in_hi)
    return mid, mid


def plan(img_w: int, img_h: int, out_w: int, out_h: int, camera: str, n: int, box=None) -> tuple[list, str]:
    """Window (centre x, centre y, width) on the still for each frame, and a note when the move had to change.
    The window keeps the output's shape, stays inside the still and, when the product is known, keeps it whole
    with a margin. Pans travel across the room there actually is (clamping each frame made the camera stall at
    an edge, 2026-12-08)."""
    aspect = out_w / out_h
    base_w = min(img_w, img_h * aspect)                  # the biggest window of the output's shape
    z0, z1, dx, dy, sway = MOVES.get(camera, MOVES["Static"])
    note = ""
    if box:
        bx0, by0, bx1, by1 = box[0] * img_w, box[1] * img_h, box[2] * img_w, box[3] * img_h
        need_w = max((bx1 - bx0) / (1 - 2 * MARGIN), (by1 - by0) / (1 - 2 * MARGIN) * aspect)
        zmax = max(1.0, base_w / need_w)                 # zooming further would cut the product
        if max(z0, z1) > zmax + 1e-6:
            note = "The product fills the frame, so the camera moves less than usual to keep it whole."
        z0, z1 = min(z0, zmax), min(z1, zmax)
        tx, ty = (bx0 + bx1) / 2, (by0 + by1) / 2
    else:
        bx0 = by0 = bx1 = by1 = None
        tx, ty = img_w / 2, img_h / 2

    def ranges(z):
        ww, wh = base_w / z, base_w / z / aspect
        return ww, wh, _range(img_w, ww, bx0, bx1, MARGIN * ww), _range(img_h, wh, by0, by1, MARGIN * wh)

    if dx or dy:                                         # a pan needs room; without it, push in instead
        _, _, (lx, hx), (ly, hy) = ranges(max(z0, z1))
        room = (hx - lx) if dx else (hy - ly)
        if room < 0.02 * (img_w if dx else img_h):
            note = ("There's no room to " + ("slide" if dx else "tilt") + " without cutting the product, so the camera "
                    "pushes in instead.")
            z0, z1, dx, dy = MOVES["Push in"][0], min(MOVES["Push in"][1], z1 if box else 1.18), 0, 0
            if box:
                z1 = min(1.18, max(1.0, base_w / need_w))
    out = []
    for i in range(n):
        t = _ease(i / max(1, n - 1))
        z = z0 + (z1 - z0) * t
        ww, wh, (lx, hx), (ly, hy) = ranges(z)

        def along(lo, hi, target, d, span):
            if not d or hi - lo < 1e-6:
                return min(max(target, lo), hi)
            w = min(1.0, span / (hi - lo))               # travel at most `span` pixels
            f0 = min(max((target - lo) / (hi - lo), 0.0), 1.0)
            a = min(max(f0 - w / 2, 0.0), 1.0 - w)
            f = a + w * (t if d > 0 else 1 - t)
            return lo + f * (hi - lo)
        cx = along(lx, hx, tx, dx, 0.10 * img_w)
        cy = along(ly, hy, ty, dy, 0.08 * img_h)
        if sway:
            s = i / FPS
            cx += 0.006 * img_w * (math.sin(2 * math.pi * 0.31 * s) + 0.5 * math.sin(2 * math.pi * 0.73 * s + 1))
            cy += 0.005 * img_h * (math.sin(2 * math.pi * 0.23 * s + 2) + 0.5 * math.sin(2 * math.pi * 0.61 * s))
            cx, cy = min(max(cx, lx), hx), min(max(cy, ly), hy)
        out.append((cx, cy, ww))
    return out, note


def track(img_w: int, img_h: int, ratio: str, seconds: float, camera: str, box) -> list[dict]:
    """Where the product is in the clip, exactly (the move is computed, not guessed): [{t, box, prev}] with the box
    as fractions of the output frame, a few times a second."""
    if not box:
        return []
    ow, oh = _size(ratio)
    n = max(2, round(seconds * FPS))
    frames, _ = plan(img_w, img_h, ow, oh, camera, n, box)
    bx0, by0, bx1, by1 = box[0] * img_w, box[1] * img_h, box[2] * img_w, box[3] * img_h
    out = []
    for i in range(0, n, 4):
        cx, cy, ww = frames[i]
        wh = ww * oh / ow
        x0, y0 = cx - ww / 2, cy - wh / 2
        out.append({"t": round(i / FPS, 3), "prev": 1.0,
                    "box": [max(0.0, (bx0 - x0) / ww), max(0.0, (by0 - y0) / wh), min(1.0, (bx1 - x0) / ww), min(1.0, (by1 - y0) / wh)]})
    return out


def job_track(job: dict) -> list[dict]:
    """The exact product path of a finished clip made here, from its own settings."""
    from .. import review
    inp, p = job["inputs"], job["params"]
    box = inp.get("vcheck_box") or review.marked_box(inp.get("asset"))
    img = cv2.imread(str(inp["image"]), cv2.IMREAD_COLOR) if box else None
    if img is None:
        return []
    return track(img.shape[1], img.shape[0], p.get("ratio") or "720:1280", float(p.get("duration") or 5),
                 p.get("camera") or "Static", box)


PARALLAX = 0.25          # near things travel this much more than the product during a pan
DOLLY = 0.035            # ... and grow this much more during a push in or pull back
DRIFT = 0.01             # a still shot drifts sideways this share of the width, so depth shows
MAX_SHIFT = 0.012        # no pixel is pulled further than this share of the still's width
STRETCH = 4.0            # the shift is smoothed over this many times its size, so nothing tears
LIGHT = 0.10             # strength of the soft band of light that passes over the picture


SWEEP_AMBIENT = 0.30     # a key light coming in: what the rest of the picture keeps while the light is elsewhere
SWEEP_WIDTH = 0.38       # the lit band's width, as a share of the frame's diagonal
SWEEP_REST = 0.6         # where the light comes to rest at the shot's end (share of the diagonal: on the product)
SWEEP_SPEED = 0.4        # how far it travels per second at most: crossing the whole frame in each 1.1 s shot came
                         # and went like a flash and read as cheap (2026-12-09); the watch ad's light builds slowly


def _sweep(ow: int, oh: int, t: float, seconds: float = 2.0) -> np.ndarray:
    """A key light moving in and coming to rest on the product: the picture brightens where it arrives and stays lit
    to the cut. The watch ad this copies revealed every shot this way; a light crossing and leaving each shot pulsed
    on and off (2026-12-09)."""
    yy, xx = np.mgrid[0:oh, 0:ow].astype(np.float32)
    u = (xx * 0.8 + yy * 0.6) / (ow * 0.8 + oh * 0.6)
    travel = min(0.9, SWEEP_SPEED * max(0.3, seconds))
    e = 1 - (1 - t) ** 2                                       # eases to a stop
    c = SWEEP_REST - travel * (1 - e)
    return SWEEP_AMBIENT + (1 - SWEEP_AMBIENT) * np.exp(-((u - c) / SWEEP_WIDTH) ** 2)


GLINT = 0.9              # how much the metal's own highlights brighten as the light passes over them
METAL_WHITE = 205        # a highlight on polished metal is near white ...
METAL_RANGE = 130        # ... with a deep reflection within a few pixels
GLINT_WIDTH = 0.14       # the glint's width (share of the diagonal): 0.06 passed in one or two frames, a flash


def metal_mask(fr: np.ndarray) -> np.ndarray:
    """Where the picture is polished metal (0-1): colourless, bright and sharp-edged, unlike soft suede or a matte
    wall. Darkening a still dulled its chrome to what read as paint (2026-12-09)."""
    hsv = cv2.cvtColor(fr, cv2.COLOR_BGR2HSV)
    v = hsv[..., 2]
    k = np.ones((7, 7), np.uint8)
    hi, lo = cv2.dilate(v, k), cv2.erode(v, k)
    # a mirror finish puts near-white highlights right beside deep reflections; a suede seam or a box's outline on
    # black has an edge but no near-white (they lit up like chrome at first, 2026-12-09)
    seed = ((hsv[..., 1] < 50) & (hi >= METAL_WHITE) & ((hi.astype(np.int16) - lo) > METAL_RANGE)).astype(np.uint8)
    if seed.sum() < 20:
        return np.zeros(v.shape, np.float32)
    # hardware is one cluster of highlights; stray specks along a lit seam are not metal (they flashed, 2026-12-09)
    reach = max(15, min(v.shape) // 25)
    n, lab, st, _ = cv2.connectedComponentsWithStats(cv2.dilate(seed, np.ones((reach, reach), np.uint8)))
    if n > 1:
        big = st[1:, cv2.CC_STAT_AREA].max()
        hh, ww = v.shape
        inside = lambda i: (st[i, 0] > 0 and st[i, 1] > 0 and st[i, 0] + st[i, 2] < ww and st[i, 1] + st[i, 3] < hh)
        keep = np.isin(lab, [i for i in range(1, n) if st[i, cv2.CC_STAT_AREA] >= 0.5 * big and inside(i)])
        seed = seed * keep
    # only where the hardware is (a soft region round its highlights), and there only as bright as the pixel already
    # is: squares dilated from the highlights and painted white read as stickers (2026-12-09)
    region = cv2.GaussianBlur(cv2.dilate(seed, np.ones((reach, reach), np.uint8)).astype(np.float32), (0, 0), reach / 2)
    own = (v.astype(np.float32) / 255) ** 3
    return np.clip(region * 1.5, 0, 1) * own


def _glint(ow: int, oh: int, t: float) -> np.ndarray:
    """A narrow streak of light crossing the frame once over the shot, the way a highlight runs over chrome."""
    yy, xx = np.mgrid[0:oh, 0:ow].astype(np.float32)
    u = (xx * 0.8 + yy * 0.6) / (ow * 0.8 + oh * 0.6)
    return np.exp(-((u - (-0.1 + 1.2 * t)) / GLINT_WIDTH) ** 2)


def _grade(fr: np.ndarray, t: float, light: bool, sweep: bool, seconds: float = 2.0) -> np.ndarray:
    """The clip's light at time t (0-1): the soft window band, or with sweep a key light coming in and a glint
    running over the polished metal."""
    oh, ow = fr.shape[:2]
    if sweep:
        out = fr.astype(np.float32) * _sweep(ow, oh, t, seconds)[..., None]
        g = (metal_mask(fr) * _glint(ow, oh, t) * GLINT)[..., None]
        return (out + (fr.astype(np.float32) - out) * g + 255 * g * 0.35).clip(0, 255).astype(np.uint8)
    if light:
        band = _light(ow, oh, t)[..., None] * LIGHT
        return (255 - (255 - fr.astype(np.float32)) * (1 - band)).clip(0, 255).astype(np.uint8)   # screen blend
    return fr


def _light(ow: int, oh: int, t: float) -> np.ndarray:
    """A soft diagonal band of window light, crossing the frame once over the clip."""
    yy, xx = np.mgrid[0:oh, 0:ow].astype(np.float32)
    u = (xx * 0.8 + yy * 0.6) / (ow * 0.8 + oh * 0.6)
    c = -0.3 + 1.6 * t
    return np.exp(-((u - c) / 0.18) ** 2)


# The studio checks its own depth clips: three were found broken only by the user's eye (2026-12-09). Measured on
# the real clips: product drift 0.08-0.2 px when right, 1.1 px when the product wasn't its own layer; stretch
# 0.06-0.22 when right, 2.5 when a thin object tore. A seam check (a surface beside the product moving) could not
# tell a broken table edge (2.4 px) from a box sitting on a table (2.9 px), so seams are prevented by design
# instead: the product layer is its own outline and the table always moves with the room.
STRETCH_MAX = 0.5        # the room's shift may change by at most this many pixels per pixel
PRODUCT_FLOW = 0.5       # the product may drift at most this many pixels from a plain camera move


def depth_problem(stats: dict, drift: float) -> str:
    """Why a depth clip can't be used, or '' when it can."""
    if drift > PRODUCT_FLOW:
        return "the product moved"
    if stats.get("stretch", 0.0) > STRETCH_MAX:
        return "something thin would have torn"
    return ""


def render(image: Path, out: Path, ratio: str, seconds: float, camera: str, box=None, depth: bool = True,
           light: bool = True, stats: dict | None = None, sweep: bool = False) -> str:
    """Write the clip; returns a note when the move had to change to keep the product whole. With depth, near
    things move more than far ones as the camera moves (the product stays put: it is the focus), and a soft band
    of light passes over the picture, so a still reads as filmed rather than slid (2026-12-08)."""
    from .. import depth as depth_mod
    img = cv2.imread(str(image), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("Can't read the still.")
    h, w = img.shape[:2]
    ow, oh = _size(ratio)
    n = max(2, round(seconds * FPS))
    frames, note = plan(w, h, ow, oh, camera, n, box)
    d = None
    if depth:
        try:
            d, _ = depth_mod.estimate(image, box)
        except Exception:  # noqa: BLE001 - no depth: a plain camera move
            d = None
    if d is not None:
        if box:
            bx0, by0, bx1, by1 = (int(box[0] * w), int(box[1] * h), max(int(box[0] * w) + 1, int(box[2] * w)),
                                  max(int(box[1] * h) + 1, int(box[3] * h)))
            dm = float(np.median(d[by0:by1, bx0:bx1]))          # the product's depth: it stays where it is
            pc = ((bx0 + bx1) / 2, (by0 + by1) / 2)
        else:
            dm, pc = 0.5, (w / 2, h / 2)
        # the product is its own rigid layer on top; the room behind it is filled in and slides behind it
        alpha = depth_mod.product_layer(image, box, d)
        if alpha is None:
            alpha = np.zeros(d.shape, np.float32)
        else:
            # the pivot is where the product meets what it stands on: there a real camera shows no movement. Pivoting
            # on the product's front let the table slide 3.7 px under the box (2026-12-09)
            pa = (alpha > 0.5).astype(np.uint8)
            under = cv2.dilate(pa, np.ones((15, 3), np.uint8), anchor=(1, 14)) - pa     # just below its outline
            under = under > 0
            if under.sum() > 20:
                dm = float(np.median(d[under]))
        hole = cv2.dilate((alpha > 0.05).astype(np.uint8), np.ones((9, 9), np.uint8))
        bg_img = cv2.inpaint(img, hole, 5, cv2.INPAINT_TELEA) if hole.any() else img
        d8 = cv2.inpaint((d * 255).astype(np.uint8), hole, 5, cv2.INPAINT_TELEA) if hole.any() else (d * 255).astype(np.uint8)
        rel = (d8.astype(np.float32) / 255 - dm).astype(np.float32)             # the room's depth, also behind the product
        z0, z1, dx, dy, _ = MOVES.get(camera, MOVES["Static"])
        first = frames[0]
    gx, gy = np.meshgrid(np.arange(ow, dtype=np.float32), np.arange(oh, dtype=np.float32))
    enc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{ow}x{oh}",
                            "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-crf", "17", "-preset", "medium",
                            "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out)],
                           stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        for i, (cx, cy, ww) in enumerate(frames):
            t = i / max(1, n - 1)
            s = ow / ww                                   # still pixels -> output pixels, sub-pixel exact
            if d is None:
                m = np.float32([[s, 0, ow / 2 - cx * s], [0, s, oh / 2 - cy * s]])
                fr = cv2.warpAffine(img, m, (ow, oh), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT)
            else:
                sx, sy = cx + (gx - ow / 2) / s, cy + (gy - oh / 2) / s          # where each output pixel looks
                r = cv2.remap(rel, sx, sy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
                # the depth effect grows from nothing: the first frame is exactly the approved still. Centred on the
                # middle of the clip, the first frame got the strongest bend and a vase tore into blocks (2026-12-08)
                px, py = (cx - first[0]) * PARALLAX, (cy - first[1]) * PARALLAX   # pans: near things travel further
                if not (dx or dy) and z0 == z1:
                    px = t * DRIFT * w                                           # still shots drift a little sideways
                sgn = (z1 - z0) / abs(z1 - z0) if z0 != z1 else 0.0
                k = r * DOLLY * sgn * t                                          # push in: near things grow faster
                ox = (sx - pc[0]) * k + r * px
                oy = (sy - pc[1]) * k + r * py
                lim = MAX_SHIFT * w
                ox, oy = np.clip(ox, -lim, lim), np.clip(oy, -lim, lim)
                big = float(max(np.abs(ox).max(), np.abs(oy).max()))
                if big > 0.05:      # spread the shift out so a thin object against a far wall bends, never tears
                    sig = max(3.0, STRETCH * big * s)
                    ox, oy = cv2.GaussianBlur(ox, (0, 0), sig), cv2.GaussianBlur(oy, (0, 0), sig)
                if stats is not None:          # how much the picture was bent: the clip is checked after it is made
                    gxx, gyy = np.gradient(ox), np.gradient(oy)
                    st = float(np.percentile(np.hypot(np.hypot(*gxx), np.hypot(*gyy)), 99.9))
                    stats["stretch"] = max(stats.get("stretch", 0.0), st)
                bg = cv2.remap(bg_img, sx + ox, sy + oy, cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT)
                fg = cv2.remap(img, sx, sy, cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT)          # the camera move only
                a = cv2.remap(alpha, sx, sy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)[..., None]
                fr = (fg * a + bg * (1 - a)).astype(np.uint8)
            fr = _grade(fr, t, light, sweep, seconds)
            enc.stdin.write(fr.tobytes())
    finally:
        enc.stdin.close()
        err = enc.stderr.read().decode(errors="replace")
        enc.wait()
    if enc.returncode:
        raise RuntimeError(f"Making the clip failed: {err[-300:]}")
    return note


def product_drift(clip: Path, image: Path, ratio: str, seconds: float, camera: str, box, light: bool = True,
                  sweep: bool = False) -> float:
    """How far the product moved from a plain camera move, in output pixels (optical flow inside the mark)."""
    if not box:
        return 0.0
    img = cv2.imread(str(image))
    h, w = img.shape[:2]
    ow, oh = _size(ratio)
    n = max(2, round(seconds * FPS))
    frames, _ = plan(w, h, ow, oh, camera, n, box)
    cap = cv2.VideoCapture(str(clip))
    worst = 0.0
    for i in np.linspace(0, n - 1, 5).round().astype(int):
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(i))
        ok, f = cap.read()
        if not ok:
            continue
        cx, cy, ww = frames[i]
        s = ow / ww
        ref = cv2.warpAffine(img, np.float32([[s, 0, ow / 2 - cx * s], [0, s, oh / 2 - cy * s]]), (ow, oh), flags=cv2.INTER_CUBIC,
                             borderMode=cv2.BORDER_REFLECT)
        # the same light as the clip, or the light moving reads as the product moving
        ref = _grade(ref, i / max(1, n - 1), light, sweep, seconds)
        a, b = (cv2.cvtColor(cv2.resize(x, (ow // 2, oh // 2)), cv2.COLOR_BGR2GRAY) for x in (ref, f))
        fl = cv2.calcOpticalFlowFarneback(a, b, None, 0.5, 3, 15, 3, 5, 1.2, 0)
        x0, y0 = int((box[0] * w - cx) * s / 2 + ow / 4) + 4, int((box[1] * h - cy) * s / 2 + oh / 4) + 4
        x1, y1 = int((box[2] * w - cx) * s / 2 + ow / 4) - 4, int((box[3] * h - cy) * s / 2 + oh / 4) - 4
        core = fl[max(0, y0):max(0, y1), max(0, x0):max(0, x1)]
        if core.size:
            worst = max(worst, float(np.median(np.hypot(core[..., 0], core[..., 1]))) * 2)
    return worst


class StillMoveProvider(Provider):
    id = "still"
    name = "Camera move on the still (free, made here)"
    model = "still-move"
    tasks = {"image_to_video"}

    def options(self) -> dict:
        return {"image_to_video": {"durations": list(range(2, 16)), "audio": False,
                                   "ratios": ["720:1280", "1280:720", "960:960", "832:1104", "1104:832", "1080:1920", "1920:1080"]}}

    def check(self, task_type, params):
        if not 2 <= int(params.get("duration") or 0) <= 15:
            raise ValueError("A camera move on a still runs 2 to 15 seconds.")

    def estimate(self, task_type, params, inputs):
        return Estimate(params.get("duration") or 5, 0, 0, "Free: the still is moved like a camera on this computer.")

    async def submit(self, job):
        from .. import review
        inp, p = job["inputs"], job["params"]
        box = inp.get("vcheck_box") or review.marked_box(inp.get("asset"))
        out = OUTPUTS / f"still_{job['id']}_{uuid.uuid4().hex[:6]}.mp4"
        # a shot used for only part of the clip (an ad's 1.1 s shot) is made that long, so the whole camera move
        # shows: a 5 s clip cut to 1.1 s showed a fifth of its move and read as a still (2026-12-09)
        # without the product's outline it can't be kept rigid, so no depth: all 7 stills of a dark studio storyboard
        # had no mark (local matching failed) and were moved in depth anyway, the box free to bend (2026-12-09)
        if p.get("depth", True) and not box:
            p = {**p, "depth": False}
        used = float(p.get("used") or 0)
        secs = used if used >= 0.5 else float(p.get("duration") or 5)
        sweep = bool(p.get("sweep"))
        args = (Path(inp["image"]), out, p.get("ratio") or "720:1280", secs, p.get("camera") or "Static", box)
        st: dict = {}
        note = await asyncio.to_thread(render, *args, p.get("depth", True), p.get("light", True), st, sweep)
        if p.get("depth", True):
            # the studio checks its own depth clip before anyone sees it: three were found broken by eye (2026-12-09)
            drift = await asyncio.to_thread(product_drift, out, *args[0:1], *args[2:], p.get("light", True), sweep)
            why = depth_problem(st, drift)
            if why:
                note = await asyncio.to_thread(render, *args, False, p.get("light", True), None, sweep)
                note = (note + " " if note else "") + f"Depth was left out of this clip: {why}; it is a plain camera move."
        tid = "still_" + job["id"]
        _tasks[tid] = {"output": str(out), "at": time.time(), "note": note}
        return tid

    async def poll(self, task_id):
        t = _tasks.get(task_id)
        if not t:
            return PollResult(status="failed", error="The clip was lost after a restart; make it again (free).")
        return PollResult(status="succeeded", progress=1, output=t["output"], credits=0, error=t["note"] or None)
