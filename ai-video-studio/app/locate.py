"""Find the product in a generated still, locally, from the real product photo.

Keyframes are made with the product photo as reference, so the same product, with its marks and edges, is
in the picture. Distinctive points (SIFT) on the product in the photo are matched to the still, and a
perspective fit (RANSAC homography) maps the product's outline into the still. Colour is not used: grey
suede looks like a grey wall, which is why the old colour locator failed.

It only answers when it is sure: enough matched points that agree, a sensible shape (convex, not folded or
stretched), and a sensible size. Otherwise it says so, and a person marks the product. A person's mark always
wins over this one.
"""
from pathlib import Path

import cv2
import numpy as np

from . import listing

MIN_INLIERS = 14
MIN_RATIO = 0.35      # share of good matches that agree with the fit
SIDE = 1024


def _gray(path: Path, mask: np.ndarray | None = None) -> tuple[np.ndarray, float]:
    im = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    if im is None:
        raise ValueError("Can't read the picture.")
    sc = min(1.0, SIDE / max(im.shape))
    if sc < 1:
        im = cv2.resize(im, (round(im.shape[1] * sc), round(im.shape[0] * sc)), interpolation=cv2.INTER_AREA)
    return im, sc


def find(product_photo: Path, scene: Path) -> dict:
    """{"box": [x0, y0, x1, y1] as fractions or None, "sure": bool, "inliers": n, "why": text}."""
    prod, _ = _gray(product_photo)
    try:
        _, m, _ = listing.cutout(product_photo)
        mask = cv2.resize(m, (prod.shape[1], prod.shape[0]), interpolation=cv2.INTER_NEAREST)
        mask = (mask > 127).astype(np.uint8) * 255
        if mask.mean() < 2:
            mask = None
    except Exception:  # noqa: BLE001 - a busy backdrop: use the whole photo
        mask = None
    sc_img, _ = _gray(scene)
    sift = cv2.SIFT_create(nfeatures=4000)
    kp1, d1 = sift.detectAndCompute(prod, mask)
    kp2, d2 = sift.detectAndCompute(sc_img, None)
    if d1 is None or d2 is None or len(kp1) < MIN_INLIERS or len(kp2) < MIN_INLIERS:
        return {"box": None, "sure": False, "inliers": 0,
                "why": "Too few distinct marks on the product to find it automatically; mark it by hand."}
    pairs = cv2.BFMatcher(cv2.NORM_L2).knnMatch(d1, d2, k=2)
    good = [a for a, b in (p for p in pairs if len(p) == 2) if a.distance < 0.75 * b.distance]
    if len(good) < MIN_INLIERS:
        return {"box": None, "sure": False, "inliers": len(good),
                "why": "The product couldn't be matched in this picture with confidence; mark it by hand."}
    src = np.float32([kp1[g.queryIdx].pt for g in good]).reshape(-1, 1, 2)
    dst = np.float32([kp2[g.trainIdx].pt for g in good]).reshape(-1, 1, 2)
    H, inl = cv2.findHomography(src, dst, cv2.RANSAC, 6.0)
    n_in = int(inl.sum()) if inl is not None else 0
    if H is None or n_in < MIN_INLIERS or n_in / len(good) < MIN_RATIO:
        return {"box": None, "sure": False, "inliers": n_in,
                "why": "Matches on the product didn't agree on one place; mark it by hand."}
    if mask is not None:
        ys, xs = np.where(mask > 0)
        x0, y0, x1, y1 = xs.min(), ys.min(), xs.max(), ys.max()
    else:
        x0, y0, x1, y1 = 0, 0, prod.shape[1] - 1, prod.shape[0] - 1
    quad = cv2.perspectiveTransform(np.float32([[x0, y0], [x1, y0], [x1, y1], [x0, y1]]).reshape(-1, 1, 2), H).reshape(-1, 2)
    if not cv2.isContourConvex(quad.astype(np.float32).reshape(-1, 1, 2)):
        return {"box": None, "sure": False, "inliers": n_in, "why": "The match gave a folded outline; mark it by hand."}
    sides = [np.linalg.norm(quad[i] - quad[(i + 1) % 4]) for i in range(4)]
    if min(sides) < 8 or max(sides) / max(1e-6, min(sides)) > 8:
        return {"box": None, "sure": False, "inliers": n_in, "why": "The match gave a stretched outline; mark it by hand."}
    h, w = sc_img.shape
    bx0, by0 = max(0.0, quad[:, 0].min() / w), max(0.0, quad[:, 1].min() / h)
    bx1, by1 = min(1.0, quad[:, 0].max() / w), min(1.0, quad[:, 1].max() / h)
    area = (bx1 - bx0) * (by1 - by0)
    if area < 0.01 or area > 0.95:
        return {"box": None, "sure": False, "inliers": n_in, "why": "The match gave an unlikely size; mark it by hand."}
    return {"box": [round(v, 4) for v in (bx0, by0, bx1, by1)], "sure": True, "inliers": n_in,
            "why": f"Found automatically ({n_in} matching points). Check it, and correct it if it's off."}
