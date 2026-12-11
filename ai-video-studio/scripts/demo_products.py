"""Draw made-up products for the offline demo: plain-backdrop "product photos" of a mug, a serum bottle and a candle.

Nothing here is a real brand or a real photo. Run: python scripts/demo_products.py <folder>
The pictures stay out of git (the repository ignores images); make them where the demo runs.
"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

W, H = 1200, 1200
BACK = (226, 230, 236)      # a cool backdrop, so warm wax and labels cut out cleanly


def _shade(d: ImageDraw.ImageDraw, box, base, steps=40, light=0.35):
    """A rounded body lit from the left: vertical strips from light to shadow."""
    x0, y0, x1, y1 = box
    for i in range(steps):
        t = i / (steps - 1)
        k = 1 + light * (1 - 2 * abs(t - 0.3)) - 0.25 * t
        col = tuple(max(0, min(255, int(c * k))) for c in base)
        xa = x0 + (x1 - x0) * i / steps
        d.rectangle((xa, y0, x0 + (x1 - x0) * (i + 1) / steps + 1, y1), fill=col)


def mug() -> Image.Image:
    im = Image.new("RGB", (W, H), BACK)
    body = Image.new("RGB", (W, H), BACK)
    d = ImageDraw.Draw(body)
    _shade(d, (360, 380, 800, 900), (40, 120, 118))
    m = Image.new("L", (W, H), 0)
    md = ImageDraw.Draw(m)
    md.rounded_rectangle((360, 380, 800, 900), 60, fill=255)
    im.paste(body, (0, 0), m)
    d = ImageDraw.Draw(im)
    d.arc((700, 480, 900, 760), -80, 80, fill=(34, 104, 102), width=46)            # handle
    d.ellipse((360, 352, 800, 412), fill=(28, 84, 82))                              # opening
    d.ellipse((372, 358, 788, 404), fill=(22, 62, 60))
    d.arc((360, 352, 800, 412), 180, 360, fill=(196, 160, 82), width=6)            # gold rim
    return im


def serum() -> Image.Image:
    im = Image.new("RGB", (W, H), BACK)
    body = Image.new("RGB", (W, H), BACK)
    _shade(ImageDraw.Draw(body), (470, 500, 730, 960), (176, 104, 40), light=0.5)
    m = Image.new("L", (W, H), 0)
    ImageDraw.Draw(m).rounded_rectangle((470, 500, 730, 960), 40, fill=255)
    im.paste(body, (0, 0), m)
    d = ImageDraw.Draw(im)
    d.rectangle((540, 430, 660, 505), fill=(30, 30, 32))                            # collar
    d.rounded_rectangle((560, 250, 640, 440), 36, fill=(44, 44, 48))                # dropper bulb
    d.rectangle((500, 660, 700, 800), fill=(240, 236, 228))                         # label
    d.rectangle((520, 690, 680, 700), fill=(120, 110, 100))
    d.rectangle((520, 720, 640, 728), fill=(160, 150, 140))
    return im


def candle() -> Image.Image:
    im = Image.new("RGB", (W, H), BACK)
    body = Image.new("RGB", (W, H), BACK)
    _shade(ImageDraw.Draw(body), (340, 560, 860, 900), (150, 152, 156), light=0.45)  # brushed tin
    m = Image.new("L", (W, H), 0)
    ImageDraw.Draw(m).rounded_rectangle((340, 560, 860, 900), 24, fill=255)
    im.paste(body, (0, 0), m)
    d = ImageDraw.Draw(im)
    d.ellipse((340, 530, 860, 600), fill=(196, 178, 146))                           # wax
    d.rectangle((596, 500, 604, 560), fill=(40, 34, 30))                            # wick
    d.rectangle((380, 680, 820, 790), fill=(208, 196, 172))                         # linen band
    return im


PRODUCTS = {"mug": (mug, "a matte teal ceramic coffee mug with a thin gold rim"),
            "serum": (serum, "an amber glass serum bottle with a black dropper"),
            "candle": (candle, "a brushed tin travel candle with a linen label")}


def make(folder: Path) -> dict:
    folder.mkdir(parents=True, exist_ok=True)
    out = {}
    for k, (draw, name) in PRODUCTS.items():
        p = folder / f"demo_{k}.png"
        draw().filter(ImageFilter.SMOOTH).save(p)
        out[k] = (p, name)
    return out


if __name__ == "__main__":
    for k, (p, name) in make(Path(sys.argv[1] if len(sys.argv) > 1 else "demo_products")).items():
        print(p, "-", name)
