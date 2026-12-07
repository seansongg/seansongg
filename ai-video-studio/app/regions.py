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


def restore_outside(original: Path, edited: Path, mask: Path, out: Path, feather: int = 0) -> Path:
    """Keep the edit only inside the painted part (slightly grown and softened at its edge)."""
    o = Image.open(original).convert("RGB")
    e = Image.open(edited).convert("RGB").resize(o.size, Image.LANCZOS)
    m = Image.open(mask).convert("L").resize(o.size, Image.BILINEAR)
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
