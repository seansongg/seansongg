"""Amazon listing images: local layout, no credits.

Turns product photos, generated scenes and the brand kit into finished 2000 x 2000 listing images,
plus a compliance report. Everything here is Pillow + OpenCV, so it is free and repeatable; the
template in recipes.py decides which pictures to generate first.

Layouts (one function each, all return a PIL image):
- main_image   product on pure white, filling about 85% of the frame (Amazon's main image)
- features     product photo with up to four numbered benefits
- steps        three pictures in a row with numbered captions ("Test it in 30 seconds")
- lifestyle    one scene with a headline band
- dimensions   the product cut out with width / height arrows and the sizes

Amazon rules used (third-party summaries; Amazon's own style guide is behind Seller Central):
main image is a real photo of the product, pure white background (RGB 255), product fills about
85% of the frame, no text, logos, badges or props; at least 1000 px on the long side (1600+ enables
zoom, 2000 recommended). Secondary images may carry text and lifestyle scenes.
"""
from __future__ import annotations

import re
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps

FONTS = Path(__file__).parent / "fonts"
FACES = {
    "serif": FONTS / "CormorantGaramond-Medium.ttf",
    "light": FONTS / "Jost-Light.ttf",
    "text": FONTS / "Jost-Regular.ttf",
}
S = 2000
DEFAULT_STYLE = {"paper": "#f6f6f4", "ink": "#1f2123", "muted": "#5a5e62", "line": "#d6d8d6"}


def _rgb(hexs: str) -> tuple:
    h = hexs.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


class Style:
    """Brand colours, fonts and logo for one listing set."""

    def __init__(self, brand: dict | None = None, logo: Path | None = None):
        b = brand or {}
        self.paper = _rgb(b.get("listing_paper") or DEFAULT_STYLE["paper"])
        self.ink = _rgb(b.get("listing_ink") or DEFAULT_STYLE["ink"])
        self.muted = _rgb(DEFAULT_STYLE["muted"])
        self.line = _rgb(DEFAULT_STYLE["line"])
        self.logo = logo if logo and Path(logo).exists() else None

    def font(self, face: str, size: int) -> ImageFont.FreeTypeFont:
        return ImageFont.truetype(str(FACES[face]), size)


# ---------------------------------------------------------------- helpers

def _cover(img: Image.Image, w: int, h: int, focus=(0.5, 0.5)) -> Image.Image:
    """Scale to fill w x h and crop around the focus point."""
    sc = max(w / img.width, h / img.height)
    im = img.resize((max(w, round(img.width * sc)), max(h, round(img.height * sc))), Image.LANCZOS)
    x = int((im.width - w) * focus[0])
    y = int((im.height - h) * focus[1])
    return im.crop((x, y, x + w, y + h))


def _wrap(d: ImageDraw.ImageDraw, text: str, font, width: int) -> list[str]:
    lines: list[str] = []
    for para in text.split("\n"):
        cur = ""
        for w in para.split():
            t = (cur + " " + w).strip()
            if d.textlength(t, font=font) > width and cur:
                lines.append(cur)
                cur = w
            else:
                cur = t
        lines.append(cur)
    return lines


def _fit(d: ImageDraw.ImageDraw, text: str, st: Style, face: str, size: int, width: int, max_lines=2, min_size=40):
    """Largest font size (down to min_size) at which text fits in max_lines lines."""
    while True:
        f = st.font(face, size)
        lines = _wrap(d, text, f, width)
        if len(lines) <= max_lines or size <= min_size:
            return f, lines
        size -= 4


def _text_block(d, xy, lines, font, fill, spacing, anchor="mt"):
    x, y = xy
    for ln in lines:
        d.text((x, y), ln, font=font, fill=fill, anchor=anchor)
        y += spacing
    return y


def _logo(c: Image.Image, st: Style, y: int, width=220) -> None:
    """Brand logo, any colour, painted in the ink colour (dark artwork on light or transparent)."""
    if not st.logo:
        return
    lg = Image.open(st.logo)
    lg = ImageOps.exif_transpose(lg).convert("RGBA")
    lg = lg.resize((width, max(1, round(lg.height * width / lg.width))), Image.LANCZOS)
    if lg.getextrema()[3][0] < 250:                  # has real transparency: use it
        alpha = lg.getchannel("A")
    else:                                            # flat artwork on white: darkness becomes alpha
        alpha = ImageChops.invert(lg.convert("L")).point(lambda v: min(255, int(v * 1.4)))
    c.paste(Image.new("RGB", lg.size, st.ink), ((c.width - width) // 2, y), alpha)


def _rule(d, y, st, w=120):
    d.line([(S // 2 - w // 2, y), (S // 2 + w // 2, y)], fill=st.line, width=3)


def _header(c, d, st, headline, sub, top=110):
    f, lines = _fit(d, headline, st, "serif", 112, S - 240, max_lines=2, min_size=72)
    y = _text_block(d, (S // 2, top), lines, f, st.ink, int(f.size * 1.08))
    if sub:
        fs = st.font("light", 44)
        sl = _wrap(d, sub, fs, S - 300)[:2]
        y = _text_block(d, (S // 2, y + 30), sl, fs, st.muted, 58)
    return y


# ---------------------------------------------------------------- cut-out + main image

def cutout(photo: Path) -> tuple[Image.Image, np.ndarray, dict]:
    """Separate the product from a plain backdrop. Returns (RGB image, 0-255 mask, notes).

    Works for studio-style photos (product on a plain, roughly even background): estimates the
    background from the border, keeps what differs from it, then refines the edge with GrabCut.
    Busy backgrounds are reported, not guessed at.
    """
    im = ImageOps.exif_transpose(Image.open(photo)).convert("RGB")
    sc = min(1.0, 1600 / max(im.size))
    small = im.resize((round(im.width * sc), round(im.height * sc)), Image.LANCZOS) if sc < 1 else im
    a = np.asarray(small).astype(np.int16)
    h, w = a.shape[:2]
    b = max(4, min(h, w) // 40)
    border = np.concatenate([a[:b].reshape(-1, 3), a[-b:].reshape(-1, 3), a[:, :b].reshape(-1, 3), a[:, -b:].reshape(-1, 3)])
    bg = np.median(border, axis=0)
    spread = float(np.percentile(np.abs(border - bg).sum(1), 90))
    notes = {"background_even": spread < 90}
    diff = np.abs(a - bg).sum(2)
    thr = max(40.0, spread * 1.3)
    fg = (diff > thr).astype(np.uint8)
    fg = cv2.morphologyEx(fg, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    n, lab, stats, _ = cv2.connectedComponentsWithStats(fg)
    if n <= 1:
        raise ValueError("Could not find the product: is it on a plain background?")
    keep = [i for i in range(1, n) if stats[i, cv2.CC_STAT_AREA] > 0.01 * h * w] or [1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))]
    rough = np.isin(lab, keep).astype(np.uint8)
    gc = np.where(rough > 0, cv2.GC_PR_FGD, cv2.GC_PR_BGD).astype(np.uint8)
    gc[cv2.erode(rough, np.ones((25, 25), np.uint8)) > 0] = cv2.GC_FGD
    gc[cv2.dilate(rough, np.ones((41, 41), np.uint8)) == 0] = cv2.GC_BGD
    try:
        bgm, fgm = np.zeros((1, 65), np.float64), np.zeros((1, 65), np.float64)
        cv2.grabCut(np.asarray(small)[:, :, ::-1].copy(), gc, None, bgm, fgm, 4, cv2.GC_INIT_WITH_MASK)
        mask = np.where((gc == cv2.GC_FGD) | (gc == cv2.GC_PR_FGD), 255, 0).astype(np.uint8)
    except cv2.error:
        mask = rough * 255
    # fill holes inside the product (dark velvet, shadows inside a lid) and soften the edge a little
    cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    mask = np.zeros_like(mask)
    cv2.drawContours(mask, [c for c in cnts if cv2.contourArea(c) > 0.01 * h * w] or cnts, -1, 255, -1)
    mask = cv2.GaussianBlur(mask, (5, 5), 0)
    if sc < 1:
        mask = cv2.resize(mask, im.size, interpolation=cv2.INTER_LINEAR)
    notes["coverage"] = float((mask > 127).mean())
    # A product cropped by the frame makes the "background" sample half product: the cut-out then keeps
    # only a detail (a latch, a label). Say so rather than lay out a wrong shape.
    edge_hits = sum(float((e > 127).mean()) > 0.5 for e in (mask[0], mask[-1], mask[:, 0], mask[:, -1]))
    if notes["coverage"] < 0.08 or edge_hits >= 2:
        raise ValueError("Couldn't separate the product from the background. Use a photo with the whole product "
                         "in frame and plain space on every side.")
    return im, mask, notes


def main_image(photo: Path, fill: float = 0.85) -> tuple[Image.Image, dict]:
    """Product on pure white, longest side at `fill` of the frame, centred, with a soft contact shadow."""
    im, mask, notes = cutout(photo)
    ys, xs = np.where(mask > 127)
    x0, x1, y0, y1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
    prod = im.crop((x0, y0, x1, y1))
    m = Image.fromarray(mask).crop((x0, y0, x1, y1))
    sc = fill * S / max(prod.size)
    nw, nh = round(prod.width * sc), round(prod.height * sc)
    prod, m = prod.resize((nw, nh), Image.LANCZOS), m.resize((nw, nh), Image.LANCZOS)
    c = Image.new("RGB", (S, S), (255, 255, 255))
    ox, oy = (S - nw) // 2, (S - nh) // 2
    # contact shadow: a soft ellipse under the base, kept light so the background reads as white
    sh = Image.new("L", (S, S), 0)
    ImageDraw.Draw(sh).ellipse([ox + nw * 0.06, oy + nh - nh * 0.035, ox + nw * 0.94, oy + nh + nh * 0.035], fill=60)
    sh = Image.fromarray(cv2.GaussianBlur(np.asarray(sh), (0, 0), 18))
    c.paste(Image.new("RGB", (S, S), (200, 200, 200)), (0, 0), sh)
    c.paste(prod, (ox, oy), m)
    notes.update({"fill": max(nw, nh) / S, "box": [ox, oy, nw, nh]})
    return c, notes


# ---------------------------------------------------------------- secondary layouts

def features(photo: Path, st: Style, headline: str, sub: str, items: list[dict], footer: str = "") -> Image.Image:
    """Photo on the left, up to four numbered benefits on the right."""
    c = Image.new("RGB", (S, S), st.paper)
    d = ImageDraw.Draw(c)
    y = _header(c, d, st, headline, sub)
    top, bottom = max(y + 70, 400), (1680 if footer else 1820)
    pw = 1120
    ph = bottom - top
    img = ImageOps.exif_transpose(Image.open(photo)).convert("RGB")
    c.paste(_cover(img, pw, ph), (90, top))
    items = items[:4]
    tx, tw = 90 + pw + 80, S - (90 + pw + 80) - 90
    slot = ph / max(1, len(items))
    fh, fb = st.font("text", 50), st.font("light", 37)
    for i, it in enumerate(items):
        sy = int(top + slot * i + 10)
        d.ellipse([tx, sy, tx + 56, sy + 56], outline=st.ink, width=3)
        d.text((tx + 28, sy + 29), str(i + 1), font=st.font("text", 32), fill=st.ink, anchor="mm")
        hl = _wrap(d, it.get("title", ""), fh, tw)[:2]
        yy = _text_block(d, (tx, sy + 80), hl, fh, st.ink, 60, anchor="lt")
        bl = _wrap(d, it.get("body", ""), fb, tw)[:4]
        _text_block(d, (tx, yy + 10), bl, fb, st.muted, 50, anchor="lt")
    if footer:
        _rule(d, 1735, st)
        f, lines = _fit(d, footer, st, "serif", 60, S - 300, max_lines=1, min_size=44)
        _text_block(d, (S // 2, 1770), lines, f, st.ink, 70)
        _logo(c, st, 1880, 190)
    else:
        _logo(c, st, 1860, 200)
    return c


def steps(images: list[Path], st: Style, headline: str, sub: str, captions: list[str],
          closing: str = "", footnote: str = "") -> Image.Image:
    """Three pictures in a row, numbered, each with a caption."""
    c = Image.new("RGB", (S, S), st.paper)
    d = ImageDraw.Draw(c)
    y = _header(c, d, st, headline, sub)
    n = min(3, len(images))
    P = 600
    gap = (S - n * P) // (n + 1)
    top = max(y + 60, 400)
    PH = 760 if (closing or footnote) else 900          # portrait panels use the height the text leaves
    fc = st.font("text", 46)
    low = top
    for i in range(n):
        x = gap + i * (P + gap)
        img = ImageOps.exif_transpose(Image.open(images[i])).convert("RGB")
        c.paste(_cover(img, P, PH), (x, top))
        cx = x + P // 2
        d.ellipse([cx - 44, top + PH - 44, cx + 44, top + PH + 44], fill=st.ink)
        d.text((cx, top + PH), str(i + 1), font=st.font("text", 52), fill=st.paper, anchor="mm")
        cap = captions[i] if i < len(captions) else ""
        low = max(low, _text_block(d, (cx, top + PH + 90), _wrap(d, cap, fc, P - 20)[:3], fc, st.ink, 62))
    y = low + 70
    if closing:
        _rule(d, y, st)
        f, lines = _fit(d, closing, st, "serif", 64, S - 300, max_lines=1, min_size=44)
        y = _text_block(d, (S // 2, y + 45), lines, f, st.ink, 76)
    if footnote:
        fs = st.font("light", 32)
        _text_block(d, (S // 2, y + 30), _wrap(d, footnote, fs, S - 400)[:3], fs, st.muted, 44)
    _logo(c, st, 1840, 220)
    return c


def lifestyle(image: Path, st: Style, headline: str, line: str = "") -> Image.Image:
    """A scene on the top three quarters, headline band below."""
    c = Image.new("RGB", (S, S), st.paper)
    d = ImageDraw.Draw(c)
    img = ImageOps.exif_transpose(Image.open(image)).convert("RGB")
    c.paste(_cover(img, S, 1520, (0.5, 0.45)), (0, 0))
    f, lines = _fit(d, headline, st, "serif", 104, S - 240, max_lines=1, min_size=64)
    y = _text_block(d, (S // 2, 1580), lines, f, st.ink, 110)
    if line:
        fs = st.font("light", 42)
        _text_block(d, (S // 2, y + 10), _wrap(d, line, fs, S - 240)[:1], fs, st.muted, 54)
    _logo(c, st, 1880, 200)
    return c


def dimensions(photo: Path, st: Style, width: str, height: str, depth: str = "", headline: str = "", note: str = "") -> Image.Image:
    """The product cut out on paper with labelled width and height arrows."""
    c = Image.new("RGB", (S, S), st.paper)
    d = ImageDraw.Draw(c)
    y = _header(c, d, st, headline or "Size", note, top=110) if (headline or note) else 120
    im, mask, _ = cutout(photo)
    ys, xs = np.where(mask > 127)
    prod = im.crop((xs.min(), ys.min(), xs.max() + 1, ys.max() + 1))
    m = Image.fromarray(mask).crop((xs.min(), ys.min(), xs.max() + 1, ys.max() + 1))
    box_w, box_h = 1300, 1820 - max(y + 80, 420) - 260
    sc = min(box_w / prod.width, box_h / prod.height)
    nw, nh = round(prod.width * sc), round(prod.height * sc)
    ox, oy = (S - nw) // 2 - 60, max(y + 80, 420) + (box_h - nh) // 2
    c.paste(prod.resize((nw, nh), Image.LANCZOS), (ox, oy), m.resize((nw, nh), Image.LANCZOS))
    fl = st.font("text", 54)

    def arrow(p, q):
        d.line([p, q], fill=st.ink, width=4)
        for a, b in ((p, q), (q, p)):
            v = np.array(b, float) - np.array(a, float)
            v /= np.linalg.norm(v) or 1
            nrm = np.array([-v[1], v[0]])
            tip = np.array(a, float)
            d.polygon([tuple(tip), tuple(tip + v * 26 + nrm * 12), tuple(tip + v * 26 - nrm * 12)], fill=st.ink)

    by = oy + nh + 70
    arrow((ox, by), (ox + nw, by))
    for x in (ox, ox + nw):
        d.line([(x, by - 24), (x, by + 24)], fill=st.ink, width=3)
    d.text((ox + nw // 2, by + 40), width, font=fl, fill=st.ink, anchor="mt")
    rx = ox + nw + 70
    arrow((rx, oy), (rx, oy + nh))
    for yy in (oy, oy + nh):
        d.line([(rx - 24, yy), (rx + 24, yy)], fill=st.ink, width=3)
    d.text((rx + 40, oy + nh // 2), height, font=fl, fill=st.ink, anchor="lm")
    if depth:
        d.text((S // 2, by + 130), f"Depth {depth}", font=st.font("light", 42), fill=st.muted, anchor="mt")
    _logo(c, st, 1860, 200)
    return c


# ---------------------------------------------------------------- checks

RISKY = [
    (r"(\b100\s?%|\b(guarantee[ds]?|never fails?|theft[- ]?proof|unbreakable|blocks? (all|every))\b)",
     "Absolute claim: Amazon and buyers read this as a guarantee. Soften it or show the test behind it."),
    (r"\b(best|#\s?1|number one|top[- ]rated|award[- ]winning)\b", "Ranking claim: needs proof you can show."),
    (r"\b(fda|ce|fcc|rohs|certified|approved)\b", "Certification named: only if you hold the certificate."),
    (r"\b(free shipping|sale|discount|cheapest|\d+% off)\b", "Price or promo wording is not allowed in images."),
]


def text_checks(texts: list[str]) -> list[dict]:
    out, seen = [], set()
    for t in texts:
        for rx, why in RISKY:
            for m in re.finditer(rx, t or "", re.I):
                if (m.group(0).lower(), why) not in seen:
                    seen.add((m.group(0).lower(), why))
                    out.append({"level": "warn", "text": f'"{m.group(0)}": {why}'})
    return out


def main_checks(img: Image.Image, notes: dict, source_generated: bool) -> list[dict]:
    a = np.asarray(img)
    edge = np.concatenate([a[:20].reshape(-1, 3), a[-20:].reshape(-1, 3), a[:, :20].reshape(-1, 3), a[:, -20:].reshape(-1, 3)])
    white = float((edge == 255).all(1).mean())
    out = []
    out.append({"level": "ok" if white > 0.999 else "block", "text": f"Background edge pure white: {white:.1%} of edge pixels (needs 100%)."})
    fill = notes.get("fill", 0)
    out.append({"level": "ok" if 0.8 <= fill <= 0.9 else "warn", "text": f"Product fills {fill:.0%} of the frame (aim for about 85%)."})
    out.append({"level": "ok", "text": f"Size {img.width} x {img.height} px (zoom works from 1000 px; 2000 recommended)."})
    if not notes.get("background_even", True):
        out.append({"level": "warn", "text": "The source background was uneven: check the cut-out edge closely at 100%."})
    if source_generated:
        out.append({"level": "block", "text": "The main image must be a real photo of the product, not a generated one."})
    out.append({"level": "info", "text": "Check by eye: no text, logos you don't own, badges, props or extra items in the frame."})
    return out
