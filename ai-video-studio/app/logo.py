"""The real logo on a generated picture. Image models redraw a product's logo as near-letters ("THORNF & VAIE"), so the
studio takes the logo from a close-up photo of the real product and lays it onto the product in the picture, in
perspective, the way the real one sits (a deboss darkens the material; a light print or foil lightens it).

Learnt on a real job (2026-12-12): the letters must come from the factory close-up, never be typed in a lookalike
font; they must be drawn several times larger and averaged down, or thin serifs break up; and they must be laid at
the final size: laid on a small picture that is enlarged afterwards, they came out soft.

The same close-up shows the material around the letters. Image models draw a large, evenly lit face plain (a suede
lid came out like grey plastic while its sides kept the mottle, 2026-12-12), so the material's pattern is kept with the
logo and laid on a surface that came out much plainer than the real one, at its real scale, before the letters.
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
    # a close-up taken a little turned tilts the letters, and every surface they are laid on carried the tilt (1.7-2°
    # on a real job, 2026-12-12): the letters are levelled first
    # the letters as they sit in the photo, for the material sample around them
    pad = 4
    o0, o1 = (max(0, xs.min() - pad), max(0, ys.min() - pad)), (min(ink.shape[1], xs.max() + pad + 1), min(ink.shape[0], ys.max() + pad + 1))
    ink_photo = ink[o0[1]:o1[1], o0[0]:o1[0]].copy()
    angle = level_angle(ink)
    if abs(angle) >= 0.15:
        ink = np.asarray(Image.fromarray((ink * 255).astype("uint8")).rotate(angle, Image.BICUBIC, expand=True)).astype(float) / 255
        crop = crop.rotate(angle, Image.BICUBIC, expand=True, fillcolor=tuple(int(v) for v in np.asarray(crop).reshape(-1, 3).mean(0)))
        ink[ink < 0.28] = 0
        ys, xs = np.nonzero(ink > 0.5)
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
    # the material around the letters: a sample a little wider and much taller than the logo, letters taken out
    lx0, ly0 = round(x0 * W) + o0[0], round(y0 * H) + o0[1]              # the letters' box in the photo
    lh_px, lw_px = ink_photo.shape
    sx0, sx1 = max(0, lx0 - lw_px // 4), min(W, lx0 + lw_px + lw_px // 4)
    sy0, sy1 = max(0, ly0 - lh_px * 4), min(H, ly0 + lh_px * 5)
    full = np.zeros((sy1 - sy0, sx1 - sx0))
    full[ly0 - sy0:ly0 - sy0 + lh_px, lx0 - sx0:lx0 - sx0 + lw_px] = ink_photo
    pat = _pattern(np.asarray(im.convert("L")).astype(float)[sy0:sy1, sx0:sx1], full > 0.1)
    pout = OUTPUTS / f"logo_pattern_{uuid.uuid4().hex[:12]}.png"
    Image.fromarray(np.clip(128 + (pat - 1) * PAT_GAIN, 0, 255).astype("uint8"), "L").save(pout)
    return {"mask": out, "style": style, "ratio": ratio, "aspect": round(ink.shape[1] / ink.shape[0], 3),
            "pattern": pout, "pattern_per_logo": round((sx1 - sx0) / lw_px, 3), "levelled": round(angle, 2)}


def level_angle(ink: np.ndarray, most: float = 8.0) -> float:
    """How far to turn a line of letters (degrees, counter-clockwise) so it reads level: the angle at which the
    letters' rows are sharpest (their tops and bottoms line up), searched coarse then fine."""
    im = Image.fromarray((np.clip(ink, 0, 1) * 255).astype("uint8"))
    k = min(1.0, 600 / max(im.size))
    if k < 1:
        im = im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))), Image.BILINEAR)

    def sharp(a):
        rows = np.asarray(im.rotate(a, Image.BILINEAR, expand=True)).astype(float).sum(1)
        return float(np.square(np.diff(rows)).sum())
    best = max(np.arange(-most, most + 0.01, 0.5), key=sharp)
    best = max(np.arange(best - 0.5, best + 0.51, 0.05), key=sharp)
    return float(round(best, 2))


PAT_GAIN = 500.0        # a pattern is kept as 128 + (light / average - 1) * PAT_GAIN
PLAIN = 0.5             # a surface whose pattern is under half the real material's is plain


def _box(a: np.ndarray, k: int, axis: int) -> np.ndarray:
    pad = [(0, 0), (0, 0)]; pad[axis] = (k + 1, k)
    c = np.cumsum(np.pad(a, pad, mode="reflect"), axis=axis)
    n = a.shape[axis]
    hi = np.take(c, np.arange(2 * k + 1, 2 * k + 1 + n), axis=axis)
    lo = np.take(c, np.arange(0, n), axis=axis)
    return (hi - lo) / (2 * k + 1)


def _blur(a: np.ndarray, r: float) -> np.ndarray:
    """A Gaussian blur of radius r (three box blurs), on any numbers."""
    a = a.astype(np.float64)
    k = max(0, int(round((np.sqrt(4 * r * r + 1) - 1) / 2)))       # three boxes of width 2k+1 ~ a Gaussian of sigma r
    if k == 0:
        return a
    k = min(k, (min(a.shape) - 2) // 2)
    for _ in range(3):
        a = _box(_box(a, k, 0), k, 1)
    return a


def _pattern(g: np.ndarray, holes: np.ndarray) -> np.ndarray:
    """The material's light-and-dark pattern (1 = average): letters filled from around them, the photo's own light
    divided out."""
    keep = (~_dilate(holes, 3)).astype(float)
    fill = _blur(g * keep, 6) / np.maximum(_blur(keep, 6), 1e-3)
    g = np.where(keep > 0, g, fill)
    return _blur(g, 1.0) / np.maximum(_blur(g, max(g.shape) / 10), 1)


def _dilate(m: np.ndarray, r: int) -> np.ndarray:
    return np.asarray(Image.fromarray((m * 255).astype("uint8")).filter(ImageFilter.MaxFilter(2 * r + 1))) > 0


def mottle(L: np.ndarray, area: np.ndarray, span: float) -> float:
    """How strong a surface's pattern is: the spread of light / local average inside area (span: the surface's width
    in pixels, so the pattern is judged at the same scale on a photo and on a picture)."""
    r, m = L.astype(float), area.astype(float)
    avg = lambda rad: _blur(r * m, rad) / np.maximum(_blur(m, rad), 1e-3)     # the surface only, never what is beside it
    t = avg(max(1.0, span / 120)) / np.maximum(avg(span / 10), 1)          # blotches, not grain or light
    v = t[area]
    return float(v.std()) if v.size > 50 else 0.0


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
        centre: tuple = (0.5, 0.5), pattern: Path | None = None, notes: list | None = None) -> Path:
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
    if pattern and Path(pattern).exists():
        px = _material(px, q, Hm, pattern, lw * float(logo.get("pattern_per_logo") or 1.6), long_mm / depth_mm, a[..., 0], notes)
    ratio = float(logo.get("ratio") or (0.45 if logo.get("style") != "light" else 1.4))
    if logo.get("style") == "light":
        res = px + a * (np.minimum(255, px * ratio) - px)
    else:
        res = px * (1 - a * (1 - min(1.0, ratio)))
        res = res * (1 + np.clip(np.roll(a, 1, axis=0) - a, 0, 1) * 0.12)   # the pressed edge catches the light
    out = out or OUTPUTS / f"logo_lay_{uuid.uuid4().hex[:12]}.png"
    Image.fromarray(np.clip(res, 0, 255).astype("uint8")).save(out)
    return out


def _material(px: np.ndarray, q: list, Hm, pattern: Path, frac: float, aspect: float, logo_a: np.ndarray,
              notes: list | None, soft: bool = False) -> np.ndarray:
    """_on_face on the part of the picture around the surface (the rest is never read or touched)."""
    Hh, Ww = px.shape[:2]
    pad = int(max(max(p[0] for p in q) - min(p[0] for p in q), max(p[1] for p in q) - min(p[1] for p in q)) / 5) + 40
    x0, x1 = max(0, int(min(p[0] for p in q)) - pad), min(Ww, int(max(p[0] for p in q)) + pad)
    y0, y1 = max(0, int(min(p[1] for p in q)) - pad), min(Hh, int(max(p[1] for p in q)) + pad)
    if x1 - x0 < 16 or y1 - y0 < 16:
        return px
    part = px[y0:y1, x0:x1]
    res = _on_face(part, [(x - x0, y - y0) for x, y in q], pattern, frac, aspect, logo_a[y0:y1, x0:x1], notes, soft)
    if res is part:
        return px
    out = px.copy()
    out[y0:y1, x0:x1] = res
    return out


def _on_face(px: np.ndarray, q: list, pattern: Path, frac: float, aspect: float, logo_a: np.ndarray,
             notes: list | None, soft: bool = False) -> np.ndarray:
    """The real material's pattern on a surface that came out much plainer than the close-up shows it. frac: how much
    of the surface's long side the pattern sample covers at real scale (tiled, mirrored, to fill the surface)."""
    from PIL import ImageDraw
    Hh, Ww = px.shape[:2]
    m = Image.new("L", (Ww, Hh), 0)
    ImageDraw.Draw(m).polygon([tuple(p) for p in q], fill=255)
    span = float(np.hypot(q[1][0] - q[0][0], q[1][1] - q[0][1]))
    edge = max(2, int(span / 60))            # corners are marked by hand: the pattern fades out before the marked line
    inside = np.asarray(m.filter(ImageFilter.MinFilter(2 * edge + 1))) > 0
    # judged well inside the surface: its edges and their highlights read as a pattern (2026-12-12)
    core = np.asarray(m.filter(ImageFilter.MinFilter(max(9, int(span / 50) | 1)))) > 0
    area = core & (logo_a < 0.02)
    P = np.asarray(Image.open(pattern).convert("L")).astype(float)
    P = 1 + (P - 128) / PAT_GAIN
    ty, tx = max(1, P.shape[0] // 25), max(1, P.shape[1] // 25)
    P = P[ty:-ty, tx:-tx]          # a photo's own border (a light strip along a screenshot's edge) drew a line across
                                   # the face wherever the pattern repeated (2026-12-12)
    real = mottle(P * 128, np.ones(P.shape, bool), P.shape[1] / max(0.05, min(1.0, frac)))
    L = (px * [0.299, 0.587, 0.114]).sum(2)
    # lines are not the material's pattern: the face's own border inside corners marked a little wide, a lid's seam
    # across a side. A plain side read as patterned from its border alone (2026-12-12)
    gy, gx = np.gradient(_blur(L, 2))
    lines = _dilate(np.hypot(gx, gy) > 1.2, 6)
    if (area & ~lines).sum() > area.sum() * 0.5:           # (a material that is lines all over is judged whole)
        area = area & ~lines
        # and the pattern stays on the face: from its middle out to the first line, not past the face's own border
        # onto the shelf under a corner marked a little wide (2026-12-12)
        x0, x1 = max(0, int(min(p[0] for p in q)) - 4), min(Ww, int(max(p[0] for p in q)) + 5)
        y0, y1 = max(0, int(min(p[1] for p in q)) - 4), min(Hh, int(max(p[1] for p in q)) + 5)
        free = (inside & ~_dilate(np.hypot(gx, gy) > 1.2, 1))[y0:y1, x0:x1]
        grown = area[y0:y1, x0:x1] & free
        for _ in range(400):
            more = _dilate(grown, 3) & free
            if more.sum() == grown.sum():
                break
            grown = more
        inside = np.zeros_like(inside)
        inside[y0:y1, x0:x1] = _dilate(grown, 1)
    have = mottle(L, area, span)
    if real < 0.01 or have >= real * PLAIN:
        return px
    # the pattern in the surface's own coordinates (u along the long side, v across), tiled and mirrored
    tw = 1024
    th = max(64, round(tw / aspect))
    pw = max(8, round(tw * min(1.0, frac)))
    ph = max(8, round(pw * P.shape[0] / P.shape[1]))            # th / tw is depth / long: square pixels
    tile = np.asarray(Image.fromarray(P.astype(np.float32), "F").resize((pw, ph), Image.BICUBIC))
    tile = np.concatenate([tile, tile[:, ::-1]], 1)
    tile = np.concatenate([tile, tile[::-1]], 0)
    reps = (th // tile.shape[0] + 1, tw // tile.shape[1] + 1)
    tex = np.tile(tile, reps)[:th, :tw]
    # surface (u, v) -> picture: the inverse for PIL is picture -> texture pixels
    corners = [(0, 0), (tw, 0), (tw, th), (0, th)]
    img_pts = [tuple(p) for p in (q[3], q[2], q[1], q[0])]       # back-left, back-right, front-right, front-left = v 0..1
    c = _homography(img_pts, corners)
    warped = np.asarray(Image.fromarray(tex.astype(np.float32), "F").transform((Ww, Hh), Image.PERSPECTIVE, tuple(c),
                                                                                  Image.BICUBIC, fillcolor=1.0))
    if soft:        # a face seen at a slant squeezes the pattern into grain sharper than the picture's own (2026-12-12)
        warped = _blur(warped, max(1.0, span / 200))
    feather = np.asarray(Image.fromarray(inside.astype(np.uint8) * 255).filter(ImageFilter.GaussianBlur(1 + edge / 2))).astype(float) / 255
    k = 1 - have / real                                          # only what the surface lacks
    ratio = 1 + (warped - 1) * feather * k
    got = mottle(L * ratio, area, span)                          # squeezed and softened, it lands weaker: once more,
    if have < got < real * 0.9:                                  # as strong as it takes to reach the real material's
        ratio = 1 + (warped - 1) * feather * k * min(2.5, (real - have) / (got - have))
    if notes is not None:
        notes.append("The surface came out plainer than the real material; its pattern from the close-up was laid on it.")
    return np.clip(px * ratio[..., None], 0, 255)


FACES = {"front": (0, 2), "side": (1, 2)}      # which two of the card's sizes (long, deep, high) a face shows
BARE = "This face already shows the material's pattern: nothing was changed."


def material(picture: Path, quad: list, logo: dict, mask: Path, pattern: Path, size: str, face: str,
             out: Path | None = None, notes: list | None = None) -> Path:
    """The real material's pattern on a face of the product that has no logo (its front, back or a side) and came out
    plain. quad: bottom-left, bottom-right, top-right, top-left of that face, as shares of the picture."""
    nums = sorted((float(x) for x in re.findall(r"\d+(?:\.\d+)?", size or "")[:3]), reverse=True)
    if len(nums) < 3:
        raise ValueError("Add the product's three sizes to its card (for example 19 x 12 x 7 cm): a face's real "
                         "size sets how large the pattern is on it.")
    i, j = FACES[face]
    im = Image.open(picture).convert("RGB")
    W, H = im.size
    q = [(float(x) * W, float(y) * H) for x, y in quad]
    k = 10.0 if "mm" not in (size or "").lower() else 1.0
    lw = min(0.9, float(logo.get("width_mm") or 0) / (nums[0] * k)) if logo.get("width_mm") else 0.4
    sample = lw * float(logo.get("pattern_per_logo") or 1.6) * nums[0]         # the pattern sample's real width
    px = np.asarray(im).astype(float)
    res = _material(px, q, None, pattern, sample / nums[i], nums[i] / nums[j], np.zeros((H, W)), notes, soft=True)
    if res is px:
        raise ValueError(BARE)
    out = out or OUTPUTS / f"logo_lay_{uuid.uuid4().hex[:12]}.png"
    Image.fromarray(np.clip(res, 0, 255).astype("uint8")).save(out)
    return out
