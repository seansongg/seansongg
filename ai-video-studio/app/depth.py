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


def product_layer(image: Path, box, d: np.ndarray | None) -> np.ndarray | None:
    """The product as its own layer (1 = product), so the room can slide behind it. Holding a margin around the
    product still made a vase above the box shear where the margin ended (2026-12-09); a real camera shows the
    background passing behind. Inside the marked box (plus a little room), what sits at the product's depth is
    the product (with the table it stands on); the wall and anything behind it is background."""
    if not box:
        return None
    h, w = cv2.imread(str(image), cv2.IMREAD_GRAYSCALE).shape[:2]
    x0, y0, x1, y1 = int(box[0] * w), int(box[1] * h), int(box[2] * w), int(box[3] * h)
    mx, my = int(0.02 * w), int(0.02 * h)
    rect = np.zeros((h, w), np.uint8)
    rect[max(0, y0 - my):min(h, y1 + my), max(0, x0 - mx):min(w, x1 + mx)] = 1
    if d is None:
        layer = rect
    else:
        core = d[y0 + (y1 - y0) // 4:y1 - (y1 - y0) // 4, x0 + (x1 - x0) // 4:x1 - (x1 - x0) // 4]
        dm = float(np.median(core)) if core.size else float(np.median(d[y0:y1, x0:x1]))
        near = (np.abs(d - dm) < 0.15).astype(np.uint8) | (d > dm).astype(np.uint8)    # at the product's depth or nearer
        tight = np.zeros((h, w), np.uint8)
        tight[y0:y1, x0:x1] = 1                       # the marked box is always the product (a lid edge fell out)
        layer = (rect & near) | tight
        layer = cv2.morphologyEx(layer, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
        n, lab, stats, _ = cv2.connectedComponentsWithStats(layer)
        cy, cx = (y0 + y1) // 2, (x0 + x1) // 2
        keep = lab[cy, cx] if n > 1 and lab[cy, cx] else (1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA])) if n > 1 else 0)
        layer = (lab == keep).astype(np.uint8) if keep else rect
        if layer.sum() < 0.4 * max(1, (x1 - x0) * (y1 - y0)):                    # depth disagrees: use the box
            layer = rect
    return cv2.GaussianBlur(layer.astype(np.float32), (0, 0), 1.2)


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
