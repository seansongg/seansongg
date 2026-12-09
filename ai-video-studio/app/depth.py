"""How near each part of a still is, so a camera move can shift near things more than far ones (2.5D parallax).

With the Depth Anything V2 Small model (ONNX, ~100 MB, run here on the CPU, free) in the data folder's models/
directory, depth comes from the picture itself. Without it (no download allowed, e.g. a company network), a
simple stand-in is used: lower in the frame is nearer, and the marked product is cut out and lifted forward.
Depth maps are cached next to the outputs, so a still is only measured once.
"""
import hashlib
from pathlib import Path

import cv2
import numpy as np

from .config import DATA, OUTPUTS

MODEL = DATA / "models" / "depth_anything_v2_small.onnx"
SIDE = 518                      # the model's working size (a multiple of 14)
_session = None


def _model():
    global _session
    if _session is None and MODEL.exists():
        try:
            import onnxruntime as ort
            _session = ort.InferenceSession(str(MODEL), providers=["CPUExecutionProvider"])
        except Exception:  # noqa: BLE001 - no runtime here: use the stand-in
            _session = False
    return _session or None


def _from_model(img: np.ndarray) -> np.ndarray | None:
    s = _model()
    if s is None:
        return None
    h, w = img.shape[:2]
    sc = SIDE / max(h, w)
    nh, nw = max(14, round(h * sc / 14) * 14), max(14, round(w * sc / 14) * 14)
    x = cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2RGB), (nw, nh), interpolation=cv2.INTER_AREA).astype(np.float32) / 255
    x = (x - np.array([0.485, 0.456, 0.406], np.float32)) / np.array([0.229, 0.224, 0.225], np.float32)
    out = s.run(None, {s.get_inputs()[0].name: x.transpose(2, 0, 1)[None]})[0][0]
    return cv2.resize(out.astype(np.float32), (w, h), interpolation=cv2.INTER_CUBIC)


def _stand_in(img: np.ndarray, box) -> np.ndarray:
    h, w = img.shape[:2]
    d = np.tile(np.linspace(0.2, 0.8, h, dtype=np.float32)[:, None], (1, w))
    if box:
        x0, y0, x1, y1 = int(box[0] * w), int(box[1] * h), int(box[2] * w), int(box[3] * h)
        mask = np.zeros((h, w), np.uint8)
        try:
            bg, fg = np.zeros((1, 65), np.float64), np.zeros((1, 65), np.float64)
            cv2.grabCut(img, mask, (x0, y0, max(1, x1 - x0), max(1, y1 - y0)), bg, fg, 3, cv2.GC_INIT_WITH_RECT)
            prod = np.isin(mask, (cv2.GC_FGD, cv2.GC_PR_FGD))
        except cv2.error:
            prod = np.zeros((h, w), bool)
            prod[y0:y1, x0:x1] = True
        d[prod] = np.maximum(d[prod], 0.9)
    return d


def silhouette(image: Path, box) -> np.ndarray | None:
    """The product's own outline (uint8 0/1), found by colour and region (GrabCut) from its mark with room around
    it, so corners a mark missed are still found."""
    if not box:
        return None
    img = cv2.imread(str(image), cv2.IMREAD_COLOR)
    h, w = img.shape[:2]
    x0, y0, x1, y1 = int(box[0] * w), int(box[1] * h), int(box[2] * w), int(box[3] * h)
    mx, my = int(0.04 * w), int(0.04 * h)
    ex0, ey0, ex1, ey1 = max(0, x0 - mx), max(0, y0 - my), min(w, x1 + mx), min(h, y1 + my)
    gm = np.full((h, w), cv2.GC_BGD, np.uint8)
    gm[ey0:ey1, ex0:ex1] = cv2.GC_PR_BGD
    gm[y0:y1, x0:x1] = cv2.GC_PR_FGD
    iy, ix = (y1 - y0) // 4, (x1 - x0) // 4
    gm[y0 + iy:max(y0 + iy + 1, y1 - iy), x0 + ix:max(x0 + ix + 1, x1 - ix)] = cv2.GC_FGD
    try:
        bg, fg = np.zeros((1, 65), np.float64), np.zeros((1, 65), np.float64)
        cv2.grabCut(img, gm, None, bg, fg, 5, cv2.GC_INIT_WITH_MASK)
    except cv2.error:
        out = np.zeros((h, w), np.uint8)
        out[y0:y1, x0:x1] = 1
        return out
    sil = np.isin(gm, (cv2.GC_FGD, cv2.GC_PR_FGD)).astype(np.uint8)
    sil = cv2.morphologyEx(sil, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
    n, lab, stats, _ = cv2.connectedComponentsWithStats(sil)
    cy, cx = (y0 + y1) // 2, (x0 + x1) // 2
    keep = lab[cy, cx] if n > 1 and lab[cy, cx] else (1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA])) if n > 1 else 0)
    sil = (lab == keep).astype(np.uint8) if keep else sil
    if sil.sum() < 0.4 * max(1, (x1 - x0) * (y1 - y0)):         # it found too little: trust the mark
        sil = np.zeros((h, w), np.uint8)
        sil[y0:y1, x0:x1] = 1
    # a brightly lit lid read as wall and left a gap (2026-12-09): the outline is filled out to its convex hull,
    # which a box, bottle or bag body fills; a little room between handles would only be held still, never bent
    cnts, _ = cv2.findContours(sil, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if cnts:
        cv2.fillPoly(sil, [cv2.convexHull(np.vstack(cnts))], 1)
    return sil


def _fill_with_depth(sil: np.ndarray, d: np.ndarray, box) -> np.ndarray:
    """Add what sits at the product's depth above its lowest edge in each column, within the mark's room: a whole
    band of brightly lit lid read as wall (2026-12-09). The table is under the product, so it isn't added (a strip of
    table held still broke the console's edge when the rest moved)."""
    h, w = sil.shape
    x0, y0, x1, y1 = int(box[0] * w), int(box[1] * h), int(box[2] * w), int(box[3] * h)
    mx, my = int(0.04 * w), int(0.04 * h)
    ex0, ey0, ex1, ey1 = max(0, x0 - mx), max(0, y0 - my), min(w, x1 + mx), min(h, y1 + my)
    dm = float(np.median(d[sil > 0])) if sil.any() else float(np.median(d[y0:y1, x0:x1]))
    near = np.abs(d - dm) < 0.12
    add = np.zeros_like(sil)
    cols = np.flatnonzero(sil.any(axis=0))
    for x in cols[(cols >= ex0) & (cols < ex1)]:
        low = int(np.flatnonzero(sil[:, x]).max())
        add[ey0:low, x] = near[ey0:low, x]
    add = cv2.morphologyEx(add, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))   # only the added part is tidied:
    out = sil | add                                                           # opening the outline wiped a thin lid
    n, lab, stats, _ = cv2.connectedComponentsWithStats(out)
    keep = {lab[y, x] for y, x in zip(*np.nonzero(sil)) if lab[y, x]} if n > 1 else set()
    out = np.isin(lab, list(keep)).astype(np.uint8) if keep else sil
    cnts, _ = cv2.findContours(out, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if cnts:
        cv2.fillPoly(out, [cv2.convexHull(np.vstack(cnts))], 1)
    return out


def refine_box(image: Path, box) -> list | None:
    """The mark snapped to the product's outline (fractions)."""
    sil = silhouette(image, box)
    if sil is None or not sil.any():
        return box
    h, w = sil.shape
    ys, xs = np.nonzero(sil)
    return [round(xs.min() / w, 4), round(ys.min() / h, 4), round((xs.max() + 1) / w, 4), round((ys.max() + 1) / h, 4)]


def product_layer(image: Path, box, d: np.ndarray | None = None) -> np.ndarray | None:
    """The product as its own rigid layer (1 = product), so the room can slide behind it, from its own outline.
    History (2026-12-09): a margin held still around the product sheared a vase behind it; a layer cut by depth took
    a strip of table whose straight edge broke the console's front edge as the rest of the table moved; and a mark
    estimated by eye left a lid corner out. Now the layer is the product's outline only: the table moves with the
    room (beside the product it sits at the product's depth, so it barely moves), and nothing straight crosses a
    seam."""
    sil = silhouette(image, box)
    if sil is None:
        return None
    if d is not None:
        sil = _fill_with_depth(sil, d, box)
    sil = cv2.dilate(sil, np.ones((5, 5), np.uint8))               # a hair past the edge: no edge pixel is left behind
    return cv2.GaussianBlur(sil.astype(np.float32), (0, 0), 1.2)


def estimate(image: Path, box=None) -> tuple[np.ndarray, str]:
    """Depth 0 (far) .. 1 (near), the still's size, smoothed so edges don't tear; and how it was made."""
    key = hashlib.sha1(f"{Path(image).resolve()}:{Path(image).stat().st_mtime}:{MODEL.exists()}".encode()).hexdigest()[:16]
    cache = OUTPUTS / f"depth_{key}.npy"
    img = cv2.imread(str(image), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("Can't read the still.")
    if cache.exists():
        d, how = np.load(cache), "cached"
    else:
        d = _from_model(img)
        how = "model"
        if d is None:
            d, how = _stand_in(img, box), "stand-in"
        lo, hi = np.percentile(d, 2), np.percentile(d, 98)
        d = np.clip((d - lo) / max(1e-6, hi - lo), 0, 1).astype(np.float32)
        # a smooth depth bends the picture gently instead of tearing it at object edges
        d = cv2.GaussianBlur(d, (0, 0), max(2.0, img.shape[1] / 160))
        np.save(cache, d)
    return d, how


STUDIO_EDGE = 40         # mean grey of the picture's border under this: a dark studio, where photo matching fails
FIND_MIN, FIND_MAX = 0.03, 0.80   # the found product's share of the frame: smaller is a speck, larger is a macro


def find_in_studio(image: Path) -> list | None:
    """The product in a dark-studio still: the nearest lit object (depth and light together), snapped to its outline.
    Matching against the product photo found nothing in all 7 stills of a black-studio storyboard, so none was moved
    in depth or followed by the checks (2026-12-09). None when the still isn't a dark studio or nothing clear stands out."""
    img = cv2.imread(str(image), cv2.IMREAD_COLOR)
    if img is None:
        return None
    h, w = img.shape[:2]
    g = cv2.GaussianBlur(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (0, 0), max(2.0, w / 200))
    b = max(4, min(h, w) // 25)
    border = np.concatenate([g[:b].ravel(), g[-b:].ravel(), g[:, :b].ravel(), g[:, -b:].ravel()])
    if float(border.mean()) > STUDIO_EDGE:
        return None
    try:
        d, _ = estimate(image)
    except Exception:  # noqa: BLE001
        return None
    lit = g > max(30.0, float(np.percentile(g, 60)) * 0.6)
    near = d > float(np.percentile(d, 25))      # the lid top sits a little further back than the front: not the median
    fg = (lit & near).astype(np.uint8)
    fg = cv2.morphologyEx(fg, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
    n, lab, stats, _ = cv2.connectedComponentsWithStats(fg)
    # a floor or table runs from one side of the frame to the other: the hero shot's lit floor was taken for the
    # product (2026-12-09)
    keep = [k for k in range(1, n) if not (stats[k, cv2.CC_STAT_LEFT] <= 1 and
                                           stats[k, cv2.CC_STAT_LEFT] + stats[k, cv2.CC_STAT_WIDTH] >= w - 1)]
    if not keep:
        return None
    k = max(keep, key=lambda i: stats[i, cv2.CC_STAT_AREA])
    x, y, bw, bh, area = (int(v) for v in stats[k])
    # the lid's top and the sides are their own regions (an edge or a step in depth between them): those touching
    # the largest one belong to the same product, or the box left out the lid (2026-12-09)
    pad = int(0.03 * max(w, h))
    for i in keep:
        if i == k or stats[i, cv2.CC_STAT_AREA] < 0.05 * area:
            continue
        xi, yi, wi, hi = (int(v) for v in stats[i, :4])
        if xi <= x + bw + pad and xi + wi >= x - pad and yi <= y + bh + pad and yi + hi >= y - pad:
            nx, ny = min(x, xi), min(y, yi)
            bw, bh = max(x + bw, xi + wi) - nx, max(y + bh, yi + hi) - ny
            x, y = nx, ny
            area += int(stats[i, cv2.CC_STAT_AREA])
    share = bw * bh / (w * h)
    if not FIND_MIN <= share <= FIND_MAX or area < 0.4 * bw * bh * 0.5:
        return None
    box = [x / w, y / h, (x + bw) / w, (y + bh) / h]
    if box[0] < 0.01 or box[2] > 0.99:      # cut by the frame: a close-up, where the product fills the picture (the
        return None                         # first shot's lit lid edge ran off the side, 2026-12-09)
    return refine_box(image, box) or box
