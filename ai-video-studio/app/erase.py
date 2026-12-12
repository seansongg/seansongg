"""Remove something from a picture, free, on this computer: a stray object in a generated scene (an empty coat hook
against a mirror, 2026-12-12) without paying for a new picture.

Learnt by hand on that picture, three times over:
- the hole is filled ALONG the long edge that runs past it (a mirror's rim, a shelf, a frame), from the clean pixels
  above and below it at the same distance from that edge, never smeared across it: a fill from the wall around the
  hook broke the band along the rim, and a general "follow the local direction" fill blurred the curved rim;
- the object's shadow goes with it: a shadow left behind was stretched into a crescent along the rim;
- a plain surface is filled smoothly from all around, with the photo's own fine grain added back.
"""
import uuid
from pathlib import Path

import numpy as np
from PIL import Image

from .config import OUTPUTS
try:
    import cv2
except ImportError:                                          # in requirements.txt; a clear message if it is missing
    cv2 = None


def _need_cv2():
    if cv2 is None:
        raise ValueError("Removing things needs OpenCV on this computer: pip install -r requirements.txt")


def _blur(a: np.ndarray, r: float) -> np.ndarray:
    """A Gaussian blur of radius r (OpenCV: the pure-numpy one took three minutes on a large picture, 2026-12-12)."""
    if r <= 0:
        return a.astype(np.float64)
    a32 = a.astype(np.float32)
    f = int(r // 3)
    if f < 2 or min(a.shape) < 6 * f:
        return cv2.GaussianBlur(a32, (0, 0), float(r), borderType=cv2.BORDER_REFLECT).astype(np.float64)
    # a wide blur on a smaller copy, enlarged again: the same to the eye, and far faster
    H, W = a.shape
    small = cv2.resize(a32, (max(1, W // f), max(1, H // f)), interpolation=cv2.INTER_AREA)
    small = cv2.GaussianBlur(small, (0, 0), float(r) / f, borderType=cv2.BORDER_REFLECT)
    return cv2.resize(small, (W, H), interpolation=cv2.INTER_LINEAR).astype(np.float64)


def _dilate(m: np.ndarray, r: int) -> np.ndarray:
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * int(r) + 1, 2 * int(r) + 1))
    return cv2.dilate(m.astype(np.uint8), k) > 0


def _edge_curve(L: np.ndarray, hole: np.ndarray):
    """The long edge that runs past the hole, as x = f(y): a gentle curve fitted to the strongest edge pixels above
    AND below the hole, outside it. None when there is no such edge."""
    H, W = L.shape
    gy, gx = np.gradient(_blur(L, 1.5))
    g = np.hypot(gx, gy)
    ys, xs = np.nonzero(hole)
    top, bot, left, right = ys.min(), ys.max(), xs.min(), xs.max()
    span, reach = bot - top + 1, right - left + 1
    near = int(max(40, min(span // 2, 150)))                # the rows next to the hole: the edge as it meets the hole
    band = np.zeros((H, W), bool)
    band[max(0, top - near):top, max(0, left - reach):min(W, right + reach + 1)] = True
    band[bot + 1:min(H, bot + 1 + near), max(0, left - reach):min(W, right + reach + 1)] = True
    band &= ~_dilate(hole, 3)
    if band.sum() < 50:
        return None
    cand = band & (g > max(4.0, float(np.percentile(g[band], 97))))
    cy, cx = np.nonzero(cand)
    if len(cy) < 30:
        return None
    pts = {}                                                 # the strongest edge pixel of each row
    for y, x in zip(cy, cx):
        if y not in pts or g[y, x] > g[y, pts[y]]:
            pts[y] = x
    py = np.array(sorted(pts)); px = np.array([pts[y] for y in py], float)
    # both sides, unless the hole reaches the picture's edge on one (a hook near the top of the frame)
    sides = lambda yy: ((yy < top).sum() >= 6 or top == 0) and ((yy > bot).sum() >= 6 or bot == H - 1)
    if len(py) < 20 or not sides(py):
        return None
    # start from the rows nearest the hole (most likely the same edge on both sides), then drop other edges' pixels
    keep = (np.abs(py - top) <= 60) | (np.abs(py - bot) <= 60)
    if not sides(py[keep]):
        keep = np.ones(len(py), bool)
    for _ in range(5):
        # the two sides weigh the same, however many rows each has: the many rows below outvoted the few above the
        # hole, and the edge's curve was lost (2026-12-12)
        up = py[keep] < top
        nu, nd = max(1, up.sum()), max(1, (~up).sum())
        w = np.where(up, np.sqrt(nd / nu), 1.0) if up.any() and (~up).any() else np.ones(keep.sum())
        c = np.polyfit(py[keep], px[keep], 2, w=w)
        res = np.abs(np.polyval(c, py) - px)
        keep = res < max(3.0, float(np.median(res[keep])) * 2.5)
        if keep.sum() < 16 or not sides(py[keep]):
            return None
    res = np.abs(np.polyval(c, py[keep]) - px[keep])
    at = np.polyval(c, np.arange(top, bot + 1))
    if np.median(res) > 4.0 or at.max() < left - reach / 2 or at.min() > right + reach / 2:
        return None
    return c


def _along(img: np.ndarray, hole: np.ndarray, c) -> np.ndarray:
    """Each hole pixel from the clean pixels above and below it at the same distance from the edge x = f(y)."""
    H, W = hole.shape
    out = img.astype(float).copy()
    ys, xs = np.nonzero(hole)
    f = lambda y: np.polyval(c, y)
    d_all = xs - f(ys)
    h = ys.max() - ys.min()
    Y = np.arange(max(0, ys.min() - h - 2), min(H, ys.max() + h + 3))
    for d in np.arange(np.floor(d_all.min()) - 1, np.ceil(d_all.max()) + 1.5, 0.5):
        xi = np.round(f(Y) + d).astype(int)
        ok = (xi >= 0) & (xi < W)
        yy, xx = Y[ok], xi[ok]
        m = hole[yy, xx]
        if not m.any() or (~m).sum() < 2:
            continue
        for k in range(img.shape[2]):
            col = img[yy, xx, k].astype(float)
            out[yy[m], xx[m], k] = np.interp(yy[m], yy[~m], col[~m])
    return out


def _smooth(img: np.ndarray, hole: np.ndarray) -> np.ndarray:
    """Each hole pixel from the clean pixels around it, the nearest reach winning."""
    keep = (~hole).astype(float)
    out = img.astype(float).copy(); got = ~hole
    for r in (2, 4, 8, 16, 32, 64, 128, 256):
        den = _blur(keep, r)
        ok = (den > 0.05) & ~got
        for k in range(img.shape[2]):
            out[..., k][ok] = (_blur(img[..., k] * keep, r) / np.maximum(den, 1e-6))[ok]
        got |= ok
        if got.all():
            break
    return out


def _estimate(img: np.ndarray, hole: np.ndarray, L: np.ndarray):
    c = _edge_curve(L, hole)
    if c is not None:
        return _along(img, hole, c), "along"
    ct = _edge_curve(L.T, hole.T)                              # an edge running across instead
    if ct is not None:
        return _along(img.transpose(1, 0, 2), hole.T, ct).transpose(1, 0, 2), "along"
    return _smooth(img, hole), "smooth"


def fill(img: np.ndarray, hole: np.ndarray, grain: bool = True) -> tuple[np.ndarray, str]:
    """The hole filled along the long edge beside it when there is one, smoothly when the surface is plain; then
    matched to its surroundings at the seam: the fill is also made a few pixels past the hole, where the real pixels
    are known, and the difference there is spread smoothly into the hole (a lighter patch with a hard outline showed
    where the surface's light changed across the hole, 2026-12-12)."""
    L = img.mean(2)
    wide = _dilate(hole, 3)
    est, how = _estimate(img, wide, L)
    ring = wide & ~hole
    R = np.zeros_like(img, dtype=float)
    R[ring] = img[ring] - est[ring]
    known = ring.astype(float)
    corr = np.zeros_like(R)
    got = ~hole | ring
    for r in (2, 4, 8, 16, 32, 64, 128, 256):
        den = _blur(known, r)
        ok = (den > 0.01) & ~got
        for k in range(img.shape[2]):
            corr[..., k][ok] = (_blur(R[..., k] * known, r) / np.maximum(den, 1e-9))[ok]
        got |= ok
        if got[hole].all():
            break
    out = img.astype(float).copy()
    out[hole] = est[hole] + corr[hole]
    feather = _blur(hole.astype(float), 1.2)
    soft = np.stack([_blur(out[..., k], 1.3) for k in range(out.shape[2])], -1)
    out = out * (1 - feather[..., None]) + soft * feather[..., None]
    if grain:
        ring = _dilate(hole, 8) & ~hole
        gr = float(np.std((L - _blur(L, 2))[ring])) if ring.any() else 1.0
        noise = _blur(np.random.default_rng(int(hole.sum()) % 997).normal(0, 1, hole.shape), 0.7)
        out += (noise * gr / max(float(noise.std()), 1e-6) * feather)[..., None]
    return np.clip(out, 0, 255), how


def object_mask(img: np.ndarray, box: tuple) -> np.ndarray:
    """The object inside box (pixels, x0 y0 x1 y1) and its shadow: the box, a little larger, is rebuilt as if empty
    (along the edge that runs past it, or smoothly); what differs from that rebuild and touches the box is the object
    and its shadow. Telling the object from the surface by brightness alone took in a mirror that reached into the
    box (2026-12-12)."""
    H, W = img.shape[:2]
    x0, y0, x1, y1 = box
    gx, gy = max(4, (x1 - x0) // 5), max(4, (y1 - y0) // 5)
    # widened less toward the picture's edge, so the clean strip there still shows the edge to follow
    t, b = min(gy, y0 // 2), min(gy, (H - y1) // 2)
    l, r = min(gx, x0 // 2), min(gx, (W - x1) // 2)
    big = np.zeros((H, W), bool)
    big[y0 - t:y1 + b, x0 - l:x1 + r] = True
    rebuilt, _ = fill(img, big, grain=False)
    diff = np.abs(img - rebuilt).max(2)
    stand = big & (_blur(diff, 2.0) > 6)                   # a faint shadow's tail too
    inbox = np.zeros((H, W), bool); inbox[y0:y1, x0:x1] = True
    # what stands out and touches the object: its shadow too
    n, lab = cv2.connectedComponents(_dilate(stand, 1).astype(np.uint8), connectivity=8)
    hit = np.unique(lab[stand & inbox]); hit = hit[hit > 0]
    grown = np.isin(lab, hit) & stand
    return _dilate(grown, 4) & big


def erase(picture: Path, box: tuple, out: Path | None = None, whole: bool = False) -> tuple[Path, dict]:
    """Remove what is inside box (shares x0, y0, x1, y1 of the picture), its shadow with it; whole: redraw everything
    in the box from around it (along the edge that runs through it), for what can't be told apart from the surface
    (a band along a mirror's rim that changed where a shadow had hidden it, 2026-12-12). Returns the new picture and
    what was done."""
    _need_cv2()
    im = Image.open(picture).convert("RGB")
    W, H = im.size
    x0, y0, x1, y1 = [min(1.0, max(0.0, float(v))) for v in box]
    if x1 - x0 < 0.005 or y1 - y0 < 0.005:
        raise ValueError("Drag a box around what to remove.")
    if (x1 - x0) * (y1 - y0) > 0.25:
        raise ValueError("That box is too big to fill believably: remove one smaller thing at a time.")
    px = (round(x0 * W), round(y0 * H), round(x1 * W), round(y1 * H))
    a = np.asarray(im).astype(float)
    # worked on the area around the box only (the whole picture made it take minutes)
    m = max(px[2] - px[0], px[3] - px[1]) + 170          # room for the edge's rows on either side
    cx0, cy0, cx1, cy1 = max(0, px[0] - m), max(0, px[1] - m), min(W, px[2] + m), min(H, px[3] + m)
    sub = a[cy0:cy1, cx0:cx1]
    if whole:
        hole = np.zeros(sub.shape[:2], bool); hole[px[1] - cy0:px[3] - cy0, px[0] - cx0:px[2] - cx0] = True
    else:
        hole = object_mask(sub, (px[0] - cx0, px[1] - cy0, px[2] - cx0, px[3] - cy0))
    if not hole.any():
        raise ValueError("Nothing stands out in that box to remove.")
    filled, how = fill(sub, hole)
    res = a.copy(); res[cy0:cy1, cx0:cx1] = filled
    out = out or OUTPUTS / f"erase_{uuid.uuid4().hex[:12]}.png"
    Image.fromarray(res.astype("uint8")).save(out)
    inbox = hole[px[1] - cy0:px[3] - cy0, px[0] - cx0:px[2] - cx0].sum()
    return out, {"pixels": int(hole.sum()), "outside_box": int(hole.sum() - inbox), "how": how}
