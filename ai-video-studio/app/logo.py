"""The real logo on a generated picture. Image models redraw a product's logo as near-letters ("THORNF & VAIE"), so the
studio takes the logo from a close-up photo of the real product and lays it onto the product in the picture, in
perspective, the way the real one sits (a deboss darkens the material; a light print or foil lightens it).

Learnt on a real job (2026-12-12): the letters must come from the factory close-up, never be typed in a lookalike
font; they must be drawn several times larger and averaged down, or thin serifs break up; and they must be laid at
the final size: laid on a small picture that is enlarged afterwards, they came out soft.
"""
import re
import uuid
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

from .config import OUTPUTS

MIN_SIDE = 1600        # a smaller picture is enlarged first, so the letters are laid at the size they are seen


def extract(photo: Path, box: tuple, style: str = "auto") -> dict:
    """The letters inside box (shares x0, y0, x1, y1) of a close-up photo: a mask (white = letter) and how the letters
    differ from the material around them. style: dark (deboss, dark print), light (light print, foil) or auto."""
    im = Image.open(photo).convert("RGB")
    W, H = im.size
    x0, y0, x1, y1 = [min(1.0, max(0.0, float(v))) for v in box]
    if x1 - x0 < 0.02 or y1 - y0 < 0.01:
        raise ValueError("Drag a box around the letters.")
    crop = im.crop((round(x0 * W), round(y0 * H), round(x1 * W), round(y1 * H)))
    g = np.asarray(crop.convert("L")).astype(float)
    r = max(4, round(min(crop.size) * 0.18))
    bg = np.asarray(crop.convert("L").filter(ImageFilter.GaussianBlur(r))).astype(float)
    dark = np.clip((bg - g - 18) / 35, 0, 1)
    light = np.clip((g - bg - 18) / 35, 0, 1)
    if style == "auto":
        style = "dark" if dark.sum() >= light.sum() else "light"
    ink = dark if style == "dark" else light
    ink[ink < 0.28] = 0                                   # the material's grain, not letters
    ys, xs = np.nonzero(ink > 0.5)
    if len(xs) < 30:
        raise ValueError("No letters found in that box: drag it tightly around the logo on a sharp close-up.")
    pad = 4
    bx0, by0 = max(0, xs.min() - pad), max(0, ys.min() - pad)
    bx1, by1 = min(ink.shape[1], xs.max() + pad + 1), min(ink.shape[0], ys.max() + pad + 1)
    ink = ink[by0:by1, bx0:bx1]
    rgb = np.asarray(crop).astype(float)[by0:by1, bx0:bx1]
    letters, ground = rgb[ink > 0.85], rgb[ink < 0.02]
    if not len(letters) or not len(ground):
        raise ValueError("The letters and the material around them could not be told apart.")
    lum = lambda a: float((a * [0.299, 0.587, 0.114]).sum(1).mean())
    ratio = round(lum(letters) / max(1.0, lum(ground)), 3)
    out = OUTPUTS / f"logo_{uuid.uuid4().hex[:12]}.png"
    Image.fromarray((ink * 255).astype("uint8"), "L").save(out)
    return {"mask": out, "style": style, "ratio": ratio, "aspect": round(ink.shape[1] / ink.shape[0], 3)}


def size_mm(size: str) -> tuple[float, float] | None:
    """(long side, depth) in mm from a card's size ("19 x 12 x 7 cm"), the two largest of the first numbers."""
    nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", size or "")][:3]
    if len(nums) < 2:
        return None
    k = 10.0 if re.search(r"\bcm\b", size or "", re.I) or "mm" not in (size or "").lower() else 1.0
    a, b = sorted(nums[:2], reverse=True)
    return a * k, b * k


def _homography(src, dst):
    A = []
    for (x, y), (u, v) in zip(src, dst):
        A += [[x, y, 1, 0, 0, 0, -u * x, -u * y], [0, 0, 0, x, y, 1, -v * x, -v * y]]
    return np.linalg.solve(np.array(A, float), np.array(dst, float).reshape(8))


def lay(picture: Path, quad: list, logo: dict, mask: Path, size: str = "", out: Path | None = None,
        centre: tuple = (0.5, 0.5)) -> Path:
    """Lay the logo on the surface marked by quad: four corners as shares of the picture, front-left, front-right,
    back-right, back-left (front = the side the letters are read from). The logo's width on the surface comes from
    the card (logo width in mm against the product's size) or two fifths of the front edge."""
    im = Image.open(picture).convert("RGB")
    k = 1
    if min(im.size) < MIN_SIDE:                            # laid at the size it is seen, never enlarged afterwards
        k = 2 if min(im.size) * 2 >= MIN_SIDE else 3
        im = im.resize((im.width * k, im.height * k), Image.LANCZOS)
    W, H = im.size
    q = [(float(x) * W, float(y) * H) for x, y in quad]
    m = Image.open(mask).convert("L")
    dims = size_mm(size)
    long_mm, depth_mm = dims if dims else (1.0, 0.6)
    lw = min(0.9, (float(logo.get("width_mm") or 0) / long_mm) if dims and logo.get("width_mm") else 0.4)
    lh = lw * m.height / m.width * long_mm / depth_mm
    u0, u1, v0, v1 = centre[0] - lw / 2, centre[0] + lw / 2, centre[1] - lh / 2, centre[1] + lh / 2
    Hm = _homography([(0, 0), (1, 0), (1, 1), (0, 1)], q)

    def to_img(u, v):
        d = Hm[6] * u + Hm[7] * v + 1
        return (Hm[0] * u + Hm[1] * v + Hm[2]) / d, (Hm[3] * u + Hm[4] * v + Hm[5]) / d
    corners = [to_img(u0, v1), to_img(u1, v1), to_img(u1, v0), to_img(u0, v0)]
    s = 4                                                  # drawn larger, then averaged: thin strokes survive
    c = _homography([(x * s, y * s) for x, y in corners], [(0, 0), (m.width, 0), (m.width, m.height), (0, m.height)])
    big = m.transform((W * s, H * s), Image.PERSPECTIVE, tuple(c), Image.BICUBIC)
    a = np.asarray(big.resize((W, H), Image.BOX).filter(ImageFilter.GaussianBlur(0.5))).astype(float)[..., None] / 255
    px = np.asarray(im).astype(float)
    ratio = float(logo.get("ratio") or (0.45 if logo.get("style") != "light" else 1.4))
    if logo.get("style") == "light":
        res = px + a * (np.minimum(255, px * ratio) - px)
    else:
        res = px * (1 - a * (1 - min(1.0, ratio)))
        res = res * (1 + np.clip(np.roll(a, 1, axis=0) - a, 0, 1) * 0.12)   # the pressed edge catches the light
    out = out or OUTPUTS / f"logo_lay_{uuid.uuid4().hex[:12]}.png"
    Image.fromarray(np.clip(res, 0, 255).astype("uint8")).save(out)
    return out
