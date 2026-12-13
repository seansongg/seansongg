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


def _erode(m: np.ndarray, k: int) -> np.ndarray:
    """A yes/no area shrunk by a square k wide. Two running sums, so its time does not grow with k: a rank filter this
    size took 63 of the 76 seconds a logo needed on a 4K picture, and the studio stood still meanwhile (2026-12-13)."""
    h = max(0, k // 2)
    if h == 0:
        return m.astype(bool)
    h = min(h, (min(m.shape) - 2) // 2)
    return _box(_box(m.astype(np.float64), h, 0), h, 1) > 1 - 1e-6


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
    return ~_erode(~np.asarray(m, bool), 2 * r + 1)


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


EDGE_ON = 0.2       # letters squashed to under a fifth of their height: the surface is seen edge-on, they will not read
AT_EDGE = 0.005     # a marked corner this near the picture's border: the surface probably runs on outside it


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
    cut = sum(1 for x, y in quad if min(float(x), float(y)) <= AT_EDGE or max(float(x), float(y)) >= 1 - AT_EDGE) >= 2 \
        and all(-AT_EDGE <= float(v) <= 1 + AT_EDGE for pt in quad for v in pt)
    if dims and notes is not None and not cut:             # a part of a surface says nothing about its proportions
        off = out_of_proportion(q, W, H, long_mm / depth_mm)
        if off:
            notes.append(f"This surface reads about {abs(off)}% too {'shallow' if off > 0 else 'deep'} for its width against "
                         "the card's size: the product may be drawn out of proportion in this picture.")
    if notes is not None:
        (bx, by), (ux, uy) = np.subtract(corners[1], corners[0]), np.subtract(corners[3], corners[0])
        wide = float(np.hypot(bx, by)) or 1.0
        tall = abs(bx * uy - by * ux) / wide                 # how high the letters stand across their own line
        if tall / wide < EDGE_ON * m.height / m.width:
            notes.append(f"This surface is seen almost edge-on here: the letters come out about {max(1, round(tall / k))} px tall "
                         "and will not read as a name. A picture that looks down on the surface shows the logo better.")
        if cut:
            notes.append("The marked surface touches the picture's edge. If the real surface runs on outside the picture, the logo "
                         "now sits in the middle of the part that shows, not of the surface: use a picture that shows the whole "
                         "surface, or leave the logo off this one.")
    soft = _focus(px, q, corners, a[..., 0])
    if soft is not None:
        a = soft[..., None]
        if notes is not None:
            notes.append("The letters were softened to the picture's own focus where they sit.")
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
    inside = _erode(np.asarray(m) > 0, 2 * edge + 1)
    # judged well inside the surface: its edges and their highlights read as a pattern (2026-12-12)
    core = _erode(np.asarray(m) > 0, max(9, int(span / 50) | 1))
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
    if notes is not None:
        off = out_of_proportion(q, W, H, nums[i] / nums[j])          # the first edge runs along the face's length
        if off:
            notes.append(f"This face reads about {abs(off)}% too {'short' if off > 0 else 'tall'} for its width against the "
                         "card's size: the product may be drawn out of proportion in this picture.")
    res = _material(px, q, None, pattern, sample / nums[i], nums[i] / nums[j], np.zeros((H, W)), notes, soft=True)
    if res is px:
        raise ValueError(BARE)
    out = out or OUTPUTS / f"logo_lay_{uuid.uuid4().hex[:12]}.png"
    Image.fromarray(np.clip(res, 0, 255).astype("uint8")).save(out)
    return out


def proportion(q: list, W: int, H: int) -> float | None:
    """The real length-to-depth ratio of a flat rectangle seen in perspective: q = its four corners in pixels, the first
    edge along its length. The camera's focal length comes from the rectangle's own right angle (its two sets of
    parallel edges), so no size has to be known. None when the view is too flat to tell (edges nearly parallel: a
    long lens) or the corners don't make a rectangle a camera could see."""
    cx, cy = W / 2, H / 2
    pts = [(x - cx, y - cy) for x, y in q]
    h = _homography([(0, 0), (1, 0), (1, 1), (0, 1)], pts)
    h1, h2 = (h[0], h[3], h[6]), (h[1], h[4], h[7])
    zz = h1[2] * h2[2]
    if abs(zz) < 1e-9:
        return None
    f2 = -(h1[0] * h2[0] + h1[1] * h2[1]) / zz
    if not np.isfinite(f2) or f2 <= 0:
        return None
    f = float(np.sqrt(f2))
    if not 0.3 * max(W, H) <= f <= 8 * max(W, H):          # outside what cameras do: the corners are off, or too flat a view
        return None
    n = lambda v: float(np.sqrt((v[0] ** 2 + v[1] ** 2) / f2 + v[2] ** 2))
    return n(h1) / n(h2)


OFF = 12             # per cent: less than this is not said


def out_of_proportion(q: list, W: int, H: int, expected: float) -> int:
    """How far (per cent, signed) a marked surface's length-to-depth ratio is from the card's; 0 when within OFF or
    when it can't be told. A box was 11% too tall in every wide picture and nothing measured it: the corners marked
    for the logo already hold the answer (2026-12-13). Corners are marked by hand, and on a small or flat-on surface
    a few pixels move the answer by 20%: it is said only when corners nudged the way a hand would still all agree."""
    if not expected or proportion(q, W, H) is None:
        return 0
    rng = np.random.default_rng(7)
    sd = 0.002 * max(W, H)
    offs = []
    for _ in range(40):
        got = proportion([(x + rng.normal(0, sd), y + rng.normal(0, sd)) for x, y in q], W, H)
        if got is None:
            return 0
        offs.append((got / expected - 1) * 100)
    lo, mid, hi = np.percentile(offs, [10, 50, 90])
    if abs(mid) < OFF or (lo < OFF / 2 and hi > -OFF / 2):
        return 0
    return int(round(mid))


def _rodrigues(r: np.ndarray) -> np.ndarray:
    t = float(np.linalg.norm(r))
    if t < 1e-12:
        return np.eye(3)
    k = r / t
    K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    return np.eye(3) + np.sin(t) * K + (1 - np.cos(t)) * K @ K


def _clip(a, b):
    """The part of the line a-b inside the picture (shares 0..1), or None."""
    (ax, ay), (bx, by) = a, b
    t0, t1 = 0.0, 1.0
    for p, d in ((ax, bx - ax), (ay, by - ay)):
        for lo, sign in ((0.0, 1), (1.0, -1)):
            num, den = sign * (lo - p), sign * d             # sign*(p + t*d - lo) >= 0
            if abs(den) < 1e-12:
                if num > 0:
                    return None
            elif den > 0:
                t0 = max(t0, num / den)
            else:
                t1 = min(t1, num / den)
    if t1 - t0 <= 0:
        return None
    return (ax + (bx - ax) * t0, ay + (by - ay) * t0), (ax + (bx - ax) * t1, ay + (by - ay) * t1)


SHOWS = 0.08        # an edge with at least this much of its length (as a share of the picture's longer side) in the picture


def fit_surface(quad: list, W: int, H: int, aspect: float, below: list | None = None, drop: float = 0.0) -> dict | None:
    """The corners of a rectangular surface the picture cuts off, from its real proportions. A person lines the outline's
    edges up with the edges that show; where a corner lies outside the picture along such an edge is a guess. Here the
    edges that show and the corners inside the picture are kept, and a camera is fitted so the outline is a true view of
    a rectangle `aspect` times as long as it is deep: that settles the corners nobody can see (a lid in a close-up was
    worked out this way by hand, 2026-12-13). Seen through a long lens a rectangle's proportions settle nothing (any
    slanted four-sided outline is a view of any rectangle), so the product's height is the ruler: `below` is two points
    on the lower edge of the face that hangs from the front edge, `drop` that face's height against the surface's
    depth. Through a very long lens two different boxes can fit the same edges; the one nearer the marks is taken.
    Returns the corners (shares of the picture) and what was held on to, or None when too little shows."""
    S = float(max(W, H))
    q = np.array([(float(x) * W, float(y) * H) for x, y in quad])
    inside = [bool(0 <= x <= 1 and 0 <= y <= 1) for x, y in quad]
    edges = []
    for i in range(4):
        seg = _clip(quad[i], quad[(i + 1) % 4])
        if seg:
            a, b = (np.array(seg[0]) * [W, H], np.array(seg[1]) * [W, H])
            if np.hypot(*(b - a)) >= SHOWS * S:
                edges.append((i, a, b))
    if len(edges) + sum(inside) < 3 or not edges:
        return None
    low = [np.array([float(x) * W, float(y) * H]) for x, y in (below or [])][:2] if drop > 0 else []
    if len(low) < 2:
        low = []
    obj = np.array([(0, 0, 0), (aspect, 0, 0), (aspect, 1, 0), (0, 1, 0), (0, 0, -drop), (aspect, 0, -drop)], float)
    c = np.array([W / 2, H / 2])

    def view(v):
        R, t, f = _rodrigues(v[:3]), v[3:6], S * float(np.exp(np.clip(v[6], np.log(0.3), np.log(60))))
        P = obj @ R.T + t
        return c + f * P[:, :2] / np.maximum(P[:, 2:3], 1e-6)

    def res(v):
        p = view(v)
        out = []
        for i, a, b in edges:                                  # the fitted edge passes through both ends of what shows
            d = p[(i + 1) % 4] - p[i]
            n = np.array([-d[1], d[0]]) / max(np.hypot(*d), 1e-9)
            out += [float((a - p[i]) @ n), float((b - p[i]) @ n)]
        if low:                                                # the lower edge of the face below passes through its marks
            d = p[5] - p[4]
            n = np.array([-d[1], d[0]]) / max(np.hypot(*d), 1e-9)
            out += [float((m - p[4]) @ n) for m in low]
        for i in range(4):                                     # a corner in the picture stays; one outside is a hint
            w = 1.0 if inside[i] else 0.003
            out += list(w * (p[i] - q[i]))
        return np.array(out) / S

    def down(v):                                               # the face below hangs on the far side of the front edge from the surface
        p = view(v)
        d = p[1] - p[0]
        side = lambda m: d[0] * (m[1] - p[0][1]) - d[1] * (m[0] - p[0][0])
        return side(p[4]) * side(p[3]) < 0

    Hm = _homography([(0, 0), (1, 0), (1, 1), (0, 1)], [tuple(p) for p in q])
    Hq = np.array([[Hm[0], Hm[1], Hm[2]], [Hm[3], Hm[4], Hm[5]], [Hm[6], Hm[7], 1.0]]) @ np.diag([1 / aspect, 1.0, 1.0])
    best = None
    for f0 in (0.8, 1.5, 3.0, 8.0, 25.0):
        A = np.linalg.inv(np.array([[f0 * S, 0, c[0]], [0, f0 * S, c[1]], [0, 0, 1.0]])) @ Hq
        lam = 2 / (np.linalg.norm(A[:, 0]) + np.linalg.norm(A[:, 1]))
        if (A[:, 2] * lam)[2] < 0:
            lam = -lam
        r1, r2, t = A[:, 0] * lam, A[:, 1] * lam, A[:, 2] * lam
        U, _, Vt = np.linalg.svd(np.stack([r1, r2, np.cross(r1, r2)], 1))
        R = U @ Vt
        if np.linalg.det(R) < 0:
            continue
        ang = np.arccos(np.clip((np.trace(R) - 1) / 2, -1, 1))
        axis = np.array([R[2, 1] - R[1, 2], R[0, 2] - R[2, 0], R[1, 0] - R[0, 1]])
        rv = axis / max(np.linalg.norm(axis), 1e-12) * ang
        v = np.concatenate([rv, t, [np.log(f0)]])
        r, mu = res(v), 1e-3
        for _ in range(80):                                    # Levenberg-Marquardt, the Jacobian by small steps
            J = np.stack([(res(v + e) - r) / 1e-6 for e in np.eye(7) * 1e-6], 1)
            step = np.linalg.solve(J.T @ J + mu * np.eye(7), -J.T @ r)
            r2n = res(v + step)
            if r2n @ r2n < r @ r:
                v, r, mu = v + step, r2n, max(mu / 3, 1e-9)
                if np.abs(step).max() < 1e-9:
                    break
            else:
                mu *= 5
                if mu > 1e6:
                    break
        cost = float(r @ r) + (0 if not low or down(v) else 1e3)
        if best is None or cost < best[0]:
            best = (cost, v)
    if best is None:
        return None
    p = view(best[1])[:4]
    worst = 0.0
    for i, a, b in edges:
        d = p[(i + 1) % 4] - p[i]
        n = np.array([-d[1], d[0]]) / max(np.hypot(*d), 1e-9)
        worst = max(worst, abs(float((a - p[i]) @ n)), abs(float((b - p[i]) @ n)))
    return {"quad": [[float(x / W), float(y / H)] for x, y in p], "edges": [i for i, _, _ in edges],
            "corners": [i for i in range(4) if inside[i]], "ruler": bool(low), "off": worst / S}


def _focus(px: np.ndarray, q: list, corners: list, alpha: np.ndarray) -> np.ndarray | None:
    """The letters as soft as the picture is where they sit, or None when nothing needs to change. A close-up with the
    lid falling out of focus got letters as sharp as a sticker (2026-12-13). The picture's own sharpest patch of this
    surface is blurred step by step until it is as soft as the surface under each end of the letters: that step is the
    blur the letters get there."""
    from PIL import ImageDraw
    Hh, Ww = alpha.shape
    L = (px * [0.299, 0.587, 0.114]).sum(2)
    m = Image.new("L", (Ww, Hh), 0)
    ImageDraw.Draw(m).polygon([tuple(p) for p in q], fill=255)
    inside = np.asarray(m) > 0
    ys, xs = np.nonzero(inside)
    if len(xs) < 4000:
        return None
    x0, x1, y0, y1 = max(0, xs.min()), min(Ww, xs.max() + 1), max(0, ys.min()), min(Hh, ys.max() + 1)
    Lc = L[y0:y1, x0:x1]
    # well inside the surface: a tile on its border reads the border as grain, and the plain surface beside it as
    # out of focus (letters on a flat lid came out blurred in the tests, 2026-12-13)
    edge = int(max(9, min(x1 - x0, y1 - y0) / 20)) | 1
    gx0, gy0, gx1, gy1 = max(0, x0 - edge), max(0, y0 - edge), min(Ww, x1 + edge), min(Hh, y1 + edge)
    ins = _erode(inside[gy0:gy1, gx0:gx1], edge)[y0 - gy0:y1 - gy0, x0 - gx0:x1 - gx0]
    # two grains: the finest (lost first) and a coarser one (still there when the finest is gone), so a heavy blur
    # isn't read as a light one once the finest grain is down in the picture's own rounding noise
    bands = lambda a: (np.abs(a - _blur(a, 1.5)), np.abs(_blur(a, 2) - _blur(a, 6)))
    f1, f2 = bands(Lc)
    t = int(max(20, min(x1 - x0, y1 - y0) / 14))
    tiles = []
    for ty in range(0, Lc.shape[0] - t + 1, t):
        for tx in range(0, Lc.shape[1] - t + 1, t):
            if ins[ty:ty + t, tx:tx + t].all():
                tiles.append((float(f1[ty:ty + t, tx:tx + t].mean()), tx + t / 2 + x0, ty + t / 2 + y0, tx, ty,
                              float(f2[ty:ty + t, tx:tx + t].mean())))
    if len(tiles) < 8:
        return None
    best = max(tiles)
    if best[0] < 0.8:                                   # a surface with no grain to read the focus from
        return None
    if sum(e[0] >= 0.6 * best[0] for e in tiles) < 2:
        return None                                     # one odd sharp spot is not a zone in focus
    patch = Lc[best[4]:best[4] + t, best[3]:best[3] + t]
    pad = np.pad(patch, 2 * t, mode="reflect")
    steps = [0, 0.7, 1, 1.5, 2, 3, 4, 6, 8, 11]
    curve = []
    for sg in steps:
        b = np.round(pad if sg == 0 else _blur(pad, sg))             # rounded as the picture's own pixels are
        c1, c2 = bands(b)
        curve.append((float(c1[2 * t:-2 * t, 2 * t:-2 * t].mean()), float(c2[2 * t:-2 * t, 2 * t:-2 * t].mean())))
    n0 = 0.15

    def sigma_at(x, y):
        near = sorted(tiles, key=lambda e: (e[1] - x) ** 2 + (e[2] - y) ** 2)[:4]
        e1, e2 = float(np.median([n[0] for n in near])), float(np.median([n[5] for n in near]))
        if e1 > best[0] / 4:
            # grain varies two- or threefold across any lit, mottled surface in sharp focus; only a fall to under a
            # quarter of the sharpest part is read as focus (letters on sharp pictures were softened, 2026-12-13)
            return 0.0
        err = [np.log((e1 + n0) / (c1 + n0)) ** 2 + np.log((e2 + n0) / (c2 + n0)) ** 2 for c1, c2 in curve]
        return float(steps[int(np.argmin(err))])
    (ax, ay), (bx, by) = [((corners[0][0] + corners[3][0]) / 2, (corners[0][1] + corners[3][1]) / 2),
                          ((corners[1][0] + corners[2][0]) / 2, (corners[1][1] + corners[2][1]) / 2)]
    sig = [sigma_at(ax + (bx - ax) * u, ay + (by - ay) * u) for u in (0.0, 0.5, 1.0)]
    if max(sig) < 0.6:
        return None
    # only around the letters: blurring the whole picture's worth of nothing took most of the time on a large picture
    ly, lx = np.nonzero(alpha > 0)
    if not len(lx):
        return None
    room = int(4 * max(sig)) + 8
    cx0, cx1, cy0, cy1 = max(0, lx.min() - room), min(Ww, lx.max() + 1 + room), max(0, ly.min() - room), min(Hh, ly.max() + 1 + room)
    whole, alpha = alpha, alpha[cy0:cy1, cx0:cx1]
    yy, xx = np.mgrid[cy0:cy1, cx0:cx1]
    u = np.clip(((xx - ax) * (bx - ax) + (yy - ay) * (by - ay)) / max((bx - ax) ** 2 + (by - ay) ** 2, 1e-6), 0, 1)
    field = np.where(u < 0.5, sig[0] + (sig[1] - sig[0]) * u * 2, sig[1] + (sig[2] - sig[1]) * (u - 0.5) * 2)
    levels = [sg for sg in steps if sg <= max(sig) + 1e-6] or [0]
    if levels[-1] < max(sig):
        levels.append(steps[min(len(steps) - 1, steps.index(levels[-1]) + 1)])
    stack = [alpha if sg == 0 else _blur(alpha, sg) for sg in levels]
    out = np.zeros_like(alpha)
    for i, sg in enumerate(levels):                      # each pixel: between the two blur steps around its own
        lo = levels[i - 1] if i else None
        hi = levels[i + 1] if i + 1 < len(levels) else None
        w = np.zeros_like(alpha)
        if lo is not None:
            w = np.where((field >= lo) & (field <= sg), (field - lo) / max(sg - lo, 1e-6), w)
        if hi is not None:
            w = np.where((field > sg) & (field <= hi), (hi - field) / max(hi - sg, 1e-6), w)
        if lo is None:
            w = np.where(field <= sg, 1.0, w)
        if hi is None:
            w = np.where(field >= sg, 1.0, w)
        out += w * stack[i]
    full = np.zeros_like(whole)
    full[cy0:cy1, cx0:cx1] = out
    return full
