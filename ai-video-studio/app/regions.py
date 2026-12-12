"""Partial edits: the user paints the part to change, the AI edits the picture, and everything
outside the painted part is put back from the original, so hands, product and background stay
exactly as they were (image models tend to redraw details they were told to keep).
"""
import base64
import io
import re
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

DATA_URL = re.compile(r"^data:image/png;base64,(.+)$", re.S)


def save_mask(data_url: str, size: tuple[int, int], out: Path) -> dict:
    """Store the painted mask (white = change) at the photo's size; returns where it is."""
    m = DATA_URL.match(data_url or "")
    if not m:
        raise ValueError("Paint the part to change first.")
    raw = base64.b64decode(m.group(1))
    if len(raw) > 8_000_000:
        raise ValueError("The painted mask is too large.")
    im = Image.open(io.BytesIO(raw))
    # a painted canvas carries the strokes in its alpha; a plain mask in its brightness
    a = im.getchannel("A") if im.mode in ("RGBA", "LA") else im.convert("L")
    a = a.resize(size, Image.BILINEAR).point(lambda v: 255 if v > 40 else 0)
    box = a.getbbox()
    if not box:
        raise ValueError("Paint the part to change first.")
    share = np.asarray(a).mean() / 255
    if share > 0.6:
        raise ValueError("The painted part covers most of the picture. Paint only what should change.")
    a.save(out)
    return {"path": str(out), "box": box, "share": round(float(share), 3), "where": where(box, size)}


def where(box: tuple, size: tuple[int, int]) -> str:
    """Plain words for the painted part's position, for the edit instruction."""
    w, h = size
    cx, cy = (box[0] + box[2]) / 2 / w, (box[1] + box[3]) / 2 / h
    col = "left" if cx < 0.36 else "right" if cx > 0.64 else "centre"
    row = "top" if cy < 0.36 else "bottom" if cy > 0.64 else "middle"
    if (row, col) == ("middle", "centre"):
        return "centre"
    return f"{row} {col}" if row != "middle" else f"middle {col}"


def grow_to_objects(o: np.ndarray, e: np.ndarray, m: np.ndarray, reach: float = 0.6) -> np.ndarray:
    """The painted area, grown to take in whatever the edit changed that touches it, so an object the AI
    drew across the painted edge (a watch strap, a sleeve) is kept whole instead of cut and ghosted.
    Changes elsewhere (small colour drift across the picture) are ignored; growth stays within `reach`
    of the painted area's size."""
    import cv2
    changed = (np.abs(e.astype(np.int16) - o.astype(np.int16)).mean(2) > 28).astype(np.uint8)
    changed = cv2.morphologyEx(changed, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    changed = cv2.morphologyEx(changed, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
    ys, xs = np.where(m > 0)
    if not len(xs):
        return m
    x0, x1, y0, y1 = xs.min(), xs.max(), ys.min(), ys.max()
    gx, gy = int((x1 - x0) * reach) + 8, int((y1 - y0) * reach) + 8
    lx0, ly0, lx1, ly1 = max(0, x0 - gx), max(0, y0 - gy), x1 + gx, y1 + gy
    # pieces of change outside the painted area: keep only whole ones that touch it and fit within reach;
    # a piece that runs further (an edge the model nudged, colour drift) stays original rather than be cut
    outside = changed & (m == 0).astype(np.uint8)
    # thin bridges join separate changes (a watch strap and a box edge): split them before judging each piece
    core = cv2.erode(outside, np.ones((9, 9), np.uint8))
    n, lab, stats, _ = cv2.connectedComponentsWithStats(core)
    near = cv2.dilate((m > 0).astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
    keep = []
    near = cv2.dilate(near.astype(np.uint8), np.ones((11, 11), np.uint8)) > 0     # the split pulled pieces back a little
    for t in np.unique(lab[near & (core > 0)]):
        if t == 0:
            continue
        x, y, w, h = stats[t, :4]
        if x >= lx0 and y >= ly0 and x + w - 1 <= lx1 and y + h - 1 <= ly1:
            keep.append(t)
    kept = cv2.dilate(np.isin(lab, keep).astype(np.uint8), np.ones((13, 13), np.uint8)) & outside   # grow back to their edges
    grown = (m > 0) | (kept > 0)
    return (grown * 255).astype(np.uint8)


def restore_outside(original: Path, edited: Path, mask: Path, out: Path, feather: int = 0) -> Path:
    """Keep the edit only inside the painted part (grown to whole objects that cross its edge, softened at the
    edge); everything else is the original."""
    o = Image.open(original).convert("RGB")
    e = Image.open(edited).convert("RGB").resize(o.size, Image.LANCZOS)
    m = np.asarray(Image.open(mask).convert("L").resize(o.size, Image.BILINEAR))
    m = Image.fromarray(grow_to_objects(np.asarray(o), np.asarray(e), (m > 127).astype(np.uint8) * 255))
    f = feather or max(3, round(min(o.size) * 0.006))
    m = m.filter(ImageFilter.MaxFilter(_odd(f))).filter(ImageFilter.GaussianBlur(f))
    Image.composite(e, o, m).save(out, **({"quality": 95} if out.suffix == ".jpg" else {}))
    return out


def _odd(n: int) -> int:
    return n if n % 2 else n + 1


def prompt(instruction: str, where_: str, refs: int) -> str:
    ref = (" The other image(s) show the real part as it actually looks: copy its exact shape, proportions, "
           "colour and finish. Use them only for that part." if refs else "")
    return (f"Edit the first image. Change only the part in the {where_} of the photo: {instruction.strip()}.{ref} "
            "Everything else must stay exactly as it is: the same people, hands and fingers, the same product, "
            "the same background, framing, camera angle and lighting. Photorealistic.")


def near_copy(a, b, limit: float = 15.0) -> bool:
    """True when two pictures are almost the same (mean grey difference at 256 px under `limit` out of 255).
    Different takes of one scene differ by 40 or more; a model echoing its reference picture by under 10."""
    import numpy as np
    from PIL import Image
    x = np.asarray(Image.open(a).convert("L").resize((256, 256)), float)
    y = np.asarray(Image.open(b).convert("L").resize((256, 256)), float)
    return float(np.abs(x - y).mean()) < limit


def looks_drawn(path) -> bool:
    """True when a product picture is a drawing or flat render, not a photo: inside the product nothing has the fine
    grain every photo has. A model asked for "the product exactly as in the reference" copies a drawing's look: a mug
    drawn with a flared lip and a band of highlight came back as a glossy enamel camping mug in two paid experiments,
    whatever the prompt said about matte (found 2026-12-12)."""
    import numpy as np
    from PIL import Image, ImageFilter
    im = Image.open(path).convert("RGB")
    im.thumbnail((640, 640))
    a = np.asarray(im).astype(float)
    edge = np.concatenate([a[:4].reshape(-1, 3), a[-4:].reshape(-1, 3), a[:, :4].reshape(-1, 3), a[:, -4:].reshape(-1, 3)])
    thing = np.abs(a - np.median(edge, 0)).max(2) > 14               # not the backdrop
    if thing.mean() < 0.02:
        return False
    from .logo import _blur
    g = a.mean(2)
    fine = np.abs(g - _blur(g, 1.5))
    inner = np.asarray(Image.fromarray((thing * 255).astype("uint8")).filter(ImageFilter.MinFilter(9))) > 0
    if inner.sum() < 200:
        return False
    # measured: three drawn demo products 0.12-0.40 / 0.72-1.28 (median / 90th percentile); photos and generated
    # pictures 0.6-2.0 / 3.4-23; a tight crop of smooth chrome 0.30 / 1.88, the nearest real thing
    return float(np.median(fine[inner])) < 0.45 and float(np.percentile(fine[inner], 90)) < 1.5


import functools


@functools.lru_cache(maxsize=256)
def cut_sides(path: str) -> tuple:
    """The sides of a photo the product runs off ("left", "right", "top", "bottom"): the picture's edge there is the
    product's own colour. A "box closed, front" photo cut off at both sides showed a model no width to set the height
    against, and the box came out 11% too tall in every wide picture (2026-12-12)."""
    import numpy as np
    from PIL import Image
    im = Image.open(path).convert("RGB")
    im.thumbnail((400, 400))
    a = np.asarray(im).astype(float)
    H, W = a.shape[:2]
    k = max(2, W // 50), max(2, H // 50)
    c = max(4, W // 20), max(4, H // 20)
    corners = [np.median(q.reshape(-1, 3), 0) for q in (a[:c[1], :c[0]], a[:c[1], -c[0]:], a[-c[1]:, :c[0]], a[-c[1]:, -c[0]:])]
    # the backdrop is what the corners show, top and bottom apart (a wall above, a table below)
    tops, bots = (corners[0] + corners[1]) / 2, (corners[2] + corners[3]) / 2
    if np.abs(corners[0] - corners[1]).max() > 30 or np.abs(corners[2] - corners[3]).max() > 30:
        return ()                                          # a busy room: no backdrop to tell the product from
    def off(px):                                           # not the backdrop above, nor the one below
        px = px.reshape(-1, 3)
        return (np.minimum(np.abs(px - tops).max(1), np.abs(px - bots).max(1)) > 28).mean()
    strips = {"left": a[c[1]:-c[1], :k[0]], "right": a[c[1]:-c[1], -k[0]:], "top": a[:k[1], c[0]:-c[0]], "bottom": a[-k[1]:, c[0]:-c[0]]}
    return tuple(s for s, px in strips.items() if off(px) > 0.3)
