"""Amazon listing images: local layout, no credits.

Turns product photos, generated scenes and the brand kit into finished 2000 x 2000 listing images,
plus a compliance report. Everything here is Pillow + OpenCV, so it is free and repeatable; the
template in recipes/ decides which pictures to generate first.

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
import threading
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps

FONTS = Path(__file__).parent / "fonts"
FACES = {
    "serif": FONTS / "CormorantGaramond-Medium.ttf",
    "light": FONTS / "Jost-Light.ttf",
    "text": FONTS / "Jost-Regular.ttf",
    "fine": FONTS / "Jost-Light.ttf",      # small print (disclaimers): not held to the phone-size rule
    "num": FONTS / "Jost-Regular.ttf",     # numerals in badges: read by shape, not held to it either
}
# The phone-readable look (the default): a semi-bold headline and medium-weight labels. Listing images are seen first
# as a thumbnail on a phone; a set in the quiet look read as "too quiet, hard to read on a phone" (owner, 2026-12-14).
PHONE_FACES = {"serif": FONTS / "CormorantGaramond-SemiBold.ttf", "text": FONTS / "Jost-Medium.ttf", "light": FONTS / "Jost-Regular.ttf"}
PHONE_MUTED = "#45484c"
HEAD_SIZE = {"phone": 150, "quiet": 112}       # the headline's starting size out of 2000; it shrinks to fit two lines
HEAD_MIN = {"phone": 100, "quiet": 72}
HEAD_SMALL = 24                                # px at a phone's width: a headline's letters below this read as body text
S = 2000
DEFAULT_STYLE = {"paper": "#f6f6f4", "ink": "#1f2123", "muted": "#5a5e62", "line": "#d6d8d6"}


def _rgb(hexs: str) -> tuple:
    h = hexs.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


BUILTIN_FONTS = {"serif": "Cormorant Garamond (serif)", "sans": "Jost (sans)"}


class Style:
    """Brand colours, fonts and logo for one listing set.

    fonts: {"display": path or None, "text": path or None}; None keeps the bundled faces.
    """

    def __init__(self, brand: dict | None = None, logo: Path | None = None, fonts: dict | None = None):
        b = brand or {}
        self.faces = dict(FACES)
        self.text = "quiet" if b.get("listing_text") == "quiet" else "phone"
        if self.text == "phone":
            self.faces.update(PHONE_FACES)
        f = fonts or {}
        if f.get("display"):
            self.faces["serif"] = Path(f["display"])
        if f.get("text"):
            self.faces["text"] = self.faces["light"] = self.faces["fine"] = self.faces["num"] = Path(f["text"])
        self.paper = _rgb(b.get("listing_paper") or DEFAULT_STYLE["paper"])
        self.ink = _rgb(b.get("listing_ink") or DEFAULT_STYLE["ink"])
        # the brand's own colour for an ad look that needs one (colour block, split, sticker); its ink when it has none
        self.accent = _rgb(b["accent"]) if b.get("accent") else (_rgb(b["primary"]) if b.get("primary") else self.ink)
        self.look = "editorial"
        self.force_side = False
        self.muted = _rgb(PHONE_MUTED if self.text == "phone" else DEFAULT_STYLE["muted"])
        self.head = 0                  # the headline's size on the image being drawn, for the phone check
        self.line = _rgb(DEFAULT_STYLE["line"])
        self.logo = logo if logo and Path(logo).exists() else None
        self.sizes: list[int] = []
        self.base = dict(self.faces)
        self.script_note = ""          # why another font was used, for the checks
        self.missing = False           # no font on this computer has the letters: they would draw as boxes

    def font(self, face: str, size: int) -> ImageFont.FreeTypeFont:
        if face in ("text", "light"):
            self.sizes.append(size)
        return ImageFont.truetype(str(self.faces[face]), size)

    def start(self, *texts) -> None:
        """Begin a new image: forget the text sizes of the last one, and pick fonts that have every letter of its
        texts. The bundled faces are Latin only: Korean ad copy drew as "NO GLYPH" boxes while the checks passed
        (2026-12-10). A face missing letters gives way to a system font for the script (as captions do)."""
        self.sizes, self.head = [], 0
        self.faces, self.script_note, self.missing = dict(self.base), "", False
        text = " ".join(str(t) for t in _flat(texts) if t)
        if not text.strip():
            return
        from . import voice
        lang = voice.script_of(text)
        swap = {}
        for k, path in self.faces.items():
            if voice.covers(path, text):
                continue
            if path not in swap:
                font, why = voice.caption_font(text, None, lang if lang != "en" else None)
                if font == voice.KO_FONT and k == "serif" and voice.KO_FONT_BOLD.exists():
                    font = voice.KO_FONT_BOLD                     # headlines in the bundled Korean face's bold
                swap[path] = font
                if font is None:
                    self.missing = True
                    self.script_note = why.replace("captions would show empty boxes, so only the SRT file is made",
                                                   "the words would show as empty boxes")
                else:
                    self.script_note = (f"The brand font has no {voice.LANG_NAMES.get(lang, lang)} letters; "
                                        f"the words use {font.stem}.")
            if swap[path] is not None:
                self.faces[k] = swap[path]


# ---------------------------------------------------------------- helpers

def _cover(img: Image.Image, w: int, h: int, focus=(0.5, 0.5)) -> Image.Image:
    """Scale to fill w x h and crop around the focus point."""
    sc = max(w / img.width, h / img.height)
    im = img.resize((max(w, round(img.width * sc)), max(h, round(img.height * sc))), Image.LANCZOS)
    x = int((im.width - w) * focus[0])
    y = int((im.height - h) * focus[1])
    return im.crop((x, y, x + w, y + h))


_NO_SPACE = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff]")      # kana and Han: no spaces between words
_NOT_FIRST = set("、。，．・：；？！ー）」』】〕〉》％,.:;?!)")                 # never at the start of a line


def _flat(xs):
    for x in xs:
        if isinstance(x, (list, tuple)):
            yield from _flat(x)
        elif isinstance(x, dict):
            yield from _flat(list(x.values()))
        else:
            yield x


def _tokens(word: str) -> list[tuple[str, str]]:
    """A word as breakable pieces with what joins them: Japanese and Chinese break between characters (they have
    no spaces; a whole headline was one unbreakable word), other scripts only at spaces."""
    if not _NO_SPACE.search(word):
        return [(word, " ")]
    out: list[tuple[str, str]] = []
    for ch in word:
        if out and (ch in _NOT_FIRST or not _NO_SPACE.match(ch) and not _NO_SPACE.match(out[-1][0][-1])):
            out[-1] = (out[-1][0] + ch, out[-1][1])           # punctuation and Latin runs stay with what comes before
        else:
            out.append((ch, ""))
    out[0] = (out[0][0], " ")
    return out


def _wrap(d: ImageDraw.ImageDraw, text: str, font, width: int) -> list[str]:
    lines: list[str] = []
    for para in text.split("\n"):
        cur = ""
        for w in para.split():
            for tok, join in _tokens(w):
                t = (cur + join + tok) if cur else tok
                if d.textlength(t, font=font) > width and cur:
                    lines.append(cur)
                    cur = tok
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
    """Lines on evenly spaced baselines: a "top" anchor places each line by its own tallest letter, so a line without
    tall letters rode up (2026-12-11); the font's ascender line is the same for every line."""
    x, y = xy
    if len(lines) > 1 and anchor[1] == "t":
        anchor = anchor[0] + "a"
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
    f, lines = _fit(d, headline, st, "serif", HEAD_SIZE[st.text], S - 240, max_lines=2, min_size=HEAD_MIN[st.text])
    st.head = f.size
    y = _text_block(d, (S // 2, top), lines, f, st.ink, int(f.size * 1.08))
    if sub:
        fs = st.font("light", 48 if st.text == "phone" else 44)
        sl = _wrap(d, sub, fs, S - 300)[:2]
        y = _text_block(d, (S // 2, y + 30), sl, fs, st.muted, 58)
    return y


# ---------------------------------------------------------------- cut-out + main image

PART_OF_MAIN = 0.02     # a separate piece kept as part of the product: at least this share of the largest piece
SPECK = 0.0015          # and at least this share of the frame (dust, a crumb, noise in the backdrop are smaller)


def _parts(stats: np.ndarray, h: int, w: int) -> list[int]:
    """The pieces that make up the product, from rows of (x, y, width, height, area): the largest, and every other
    piece of real size that stays clear of the frame's edge. "At least 1% of the frame" dropped a mug's handle, drawn
    apart from its body, at 0.97% (2026-12-09); a cap beside a bottle or a pair of earrings is the same case."""
    if not len(stats):
        return []
    big = int(np.argmax(stats[:, 4]))
    edge = lambda r: r[0] <= 1 or r[1] <= 1 or r[0] + r[2] >= w - 1 or r[1] + r[3] >= h - 1
    return [i for i, r in enumerate(stats)
            if i == big or (r[4] >= max(SPECK * h * w, PART_OF_MAIN * stats[big, 4]) and not edge(r))]


_CUTS: dict = {}          # (file, size, change time) -> (image, mask, notes); the newest few products
_CUTS_MAX = 12
_cuts_lock = threading.Lock()


def cutout(photo: Path) -> tuple[Image.Image, np.ndarray, dict]:
    """cut_out_backdrop, kept per photo: an ad set cut the same product photo out once per size (GrabCut, about
    2.5 s each), so one change to the words took 9 s (2026-12-10). Callers get their own copies."""
    p = Path(photo)
    try:
        st = p.stat()
        key = (str(p.resolve()), st.st_size, st.st_mtime_ns)
    except OSError:
        return cut_out_backdrop(p)
    with _cuts_lock:
        hit = _CUTS.get(key)
    if hit is None:
        try:
            hit = cut_out_backdrop(p)
        except ValueError as e:              # a busy backdrop fails the same way every time: remember that too
            hit = e
        with _cuts_lock:
            _CUTS[key] = hit
            while len(_CUTS) > _CUTS_MAX:
                _CUTS.pop(next(iter(_CUTS)))
    if isinstance(hit, ValueError):
        raise ValueError(*hit.args)
    im, mask, notes = hit
    return im.copy(), mask.copy(), dict(notes)


def cut_out_backdrop(photo: Path) -> tuple[Image.Image, np.ndarray, dict]:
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
    keep = _parts(stats[1:], h, w)
    keep = [1 + i for i in keep]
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
    if cnts:
        st = np.array([[*cv2.boundingRect(c), cv2.contourArea(c)] for c in cnts])
        cv2.drawContours(mask, [cnts[i] for i in _parts(st, h, w)], -1, 255, -1)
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

def _photo_on_paper(st: Style, photo: Path, w: int, h: int) -> Image.Image | None:
    """For a product shot on a plain studio backdrop (even or softly graded): keep the whole photo and its
    real shadow, but turn the backdrop into exactly the paper colour.

    The backdrop colour is estimated at every point (the product is painted out of a low-res copy and
    the rest smoothed), so a vignette or a grey-to-white sweep flattens to paper instead of showing as
    a tinted rectangle. Returns None when the backdrop has real texture or objects in it."""
    im = ImageOps.exif_transpose(Image.open(photo)).convert("RGB")
    a = np.asarray(im).astype(np.float32)
    b = max(4, min(a.shape[:2]) // 30)
    strips = [a[:b], a[-b:], a[:, :b], a[:, -b:]]
    hf = np.concatenate([(s_ - cv2.GaussianBlur(s_, (0, 0), 6)).reshape(-1, 3) for s_ in strips])
    border = np.concatenate([s_.reshape(-1, 3) for s_ in strips])
    if np.percentile(np.abs(hf).sum(1), 75) > 20 or np.median(border, axis=0).min() < 140:
        return None
    del border
    # backdrop field: a smooth quadratic surface fitted to the border strips (studio sweeps and vignettes
    # are smooth), evaluated across the whole frame
    H, W_ = a.shape[:2]
    yy, xx = np.mgrid[0:H, 0:W_]
    edge = np.zeros((H, W_), bool)
    edge[:b] = edge[-b:] = True
    edge[:, :b] = edge[:, -b:] = True
    sel = edge & (np.random.default_rng(0).random((H, W_)) < min(1.0, 40000 / edge.sum()))
    X = lambda x, y: np.stack([np.ones_like(x), x, y, x * x, x * y, y * y], -1)
    xs_, ys_ = xx[sel] / W_, yy[sel] / H
    A, Y = X(xs_, ys_), a[sel]
    keep = np.ones(len(A), bool)
    for _ in range(3):           # refit without border pixels the product touches
        coef, *_ = np.linalg.lstsq(A[keep], Y[keep], rcond=None)
        res = np.abs(A @ coef - Y).sum(1)
        keep = res < 24
    # a backdrop fits the smooth surface almost all round (measured 1.0); a room with a flat wall and table fitted
    # 0.73 and passed the old 0.7, so its table was taken for the product (2026-12-10)
    if keep.mean() < 0.85:
        return None
    field = (X(xx / W_, yy / H) @ coef).astype(np.float32)
    paper = np.array(st.paper, np.float32)
    a = np.clip(a * (paper / np.maximum(field, 1)), 0, 255)
    # backdrop pixels become exactly paper; the product and its real shadow, which are darker, stay
    d = np.clip((paper - cv2.GaussianBlur(a, (0, 0), 2)).mean(axis=2), 0, None)
    alpha = np.clip((d - 4) / 16, 0, 1)
    # what runs along most of an edge of the frame is a table, a floor or a wall, not a product on a backdrop:
    # a scene with a flat wall and table passed as plain, the table was kept as "the product" and the product
    # dropped as a speck (2026-12-10). Judged before the edge fade below hides it.
    dark = alpha > 0.5
    if max(dark[0].mean(), dark[-1].mean(), dark[:, 0].mean(), dark[:, -1].mean()) > 0.5:
        return None
    # near the photo's own edges, fade to paper so any backdrop the surface missed can't show a hard line
    Hh, Ww = alpha.shape
    fy = np.clip(np.minimum(np.arange(Hh), Hh - 1 - np.arange(Hh)) / (Hh * 0.14), 0, 1)
    fx = np.clip(np.minimum(np.arange(Ww), Ww - 1 - np.arange(Ww)) / (Ww * 0.14), 0, 1)
    edge_fade = np.minimum(fy[:, None], fx[None, :]) ** 1.5
    prod_core = cv2.dilate((alpha > 0.6).astype(np.uint8), np.ones((9, 9), np.uint8)).astype(np.float32)
    prod_core = cv2.GaussianBlur(prod_core, (0, 0), 6)
    alpha = alpha * np.maximum(edge_fade, prod_core * (np.abs(paper - a).mean(axis=2) > 35))
    # keep only what is attached to the product: drop stray specks of backdrop
    n, lab, stats, _ = cv2.connectedComponentsWithStats((alpha > 0.5).astype(np.uint8))
    if n > 1:
        big = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
        # what runs along most of an edge of the frame is a table, a floor or a wall, not a product on a backdrop:
        # a scene with a flat wall and table passed as plain, the table was kept as "the product" and the product
        # dropped as a speck (2026-12-10)
        r = max(9, int(min(alpha.shape) * 0.03)) | 1          # room for the product's own soft shadow
        near = cv2.dilate((lab == big).astype(np.uint8), np.ones((r, r), np.uint8)).astype(np.float32)
        alpha = alpha * cv2.GaussianBlur(near, (0, 0), r / 3)
    alpha = alpha[..., None]
    a = paper * (1 - alpha) + a * alpha
    im = Image.fromarray(a.astype(np.uint8))
    sc = min(w / im.width, h / im.height)
    im = im.resize((round(im.width * sc), round(im.height * sc)), Image.LANCZOS)
    tile = Image.new("RGB", (w, h), st.paper)
    tile.paste(im, ((w - im.width) // 2, (h - im.height) // 2))
    return tile


def _product_on(st: Style, photo: Path, w: int, h: int) -> Image.Image:
    """The product placed on the paper colour: the whole photo blended in when its backdrop is plain,
    otherwise cut out; falls back to a cropped photo."""
    plain = _photo_on_paper(st, photo, w, h)
    if plain is not None:
        return plain
    tile = Image.new("RGB", (w, h), st.paper)
    try:
        im, mask, notes = cutout(photo)
    except ValueError:
        notes = None
    if not notes or not notes.get("background_even"):
        # not a backdrop: a scene. A cut-out there is a guess, and cropping to fill cuts into it: a scene photo given
        # as the product came out as a strip of table with the product gone (2026-12-10). The whole photo, never cut into.
        whole = ImageOps.exif_transpose(Image.open(photo)).convert("RGB")
        sc = min(w * 0.92 / whole.width, h * 0.92 / whole.height)
        whole = whole.resize((round(whole.width * sc), round(whole.height * sc)), Image.LANCZOS)
        tile.paste(whole, ((w - whole.width) // 2, (h - whole.height) // 2))
        return tile
    ys, xs = np.where(mask > 127)
    prod = im.crop((xs.min(), ys.min(), xs.max() + 1, ys.max() + 1))
    m = Image.fromarray(mask).crop((xs.min(), ys.min(), xs.max() + 1, ys.max() + 1))
    sc = min(w * 0.92 / prod.width, h * 0.92 / prod.height)
    nw, nh = round(prod.width * sc), round(prod.height * sc)
    ox, oy = (w - nw) // 2, (h - nh) // 2
    tile.paste(prod.resize((nw, nh), Image.LANCZOS), (ox, oy), m.resize((nw, nh), Image.LANCZOS))
    return tile


def features(photo: Path, st: Style, headline: str, sub: str, items: list[dict], footer: str = "") -> Image.Image:
    """The product cut out on the left, up to four numbered benefits on the right.

    Text is sized for phones: titles and bodies scale with the number of benefits, so three read
    comfortably at thumbnail size and four still fit.
    """
    st.start(headline, sub, items, footer)
    c = Image.new("RGB", (S, S), st.paper)
    d = ImageDraw.Draw(c)
    y = _header(c, d, st, headline, sub)
    items = items[:4]
    top, bottom = max(y + 60, 380), (1690 if footer else 1820)
    pw = 1040
    c.paste(_product_on(st, photo, pw, bottom - top), (60, top))
    tx = 60 + pw + 70
    tw = S - tx - 80
    n = max(1, len(items))
    th, bh = (66, 46) if n <= 3 else (58, 44)            # >= 44 px body keeps ~9 px at 400 px wide
    fh, fb = st.font("text", th), st.font("light", bh)
    blocks = []
    for it in items:
        hl = _wrap(d, it.get("title", ""), fh, tw)[:2]
        bl = _wrap(d, it.get("body", ""), fb, tw)[:3]
        blocks.append((hl, bl, 76 + len(hl) * int(th * 1.15) + 14 + len(bl) * int(bh * 1.3)))
    gap = max(40, ((bottom - top) - sum(h for *_, h in blocks)) // (n + 1))
    sy = top + gap
    for i, (hl, bl, hgt) in enumerate(blocks):
        d.ellipse([tx, sy, tx + 56, sy + 56], fill=st.ink)
        d.text((tx + 28, sy + 29), str(i + 1), font=st.font("num", 32), fill=st.paper, anchor="mm")
        yy = _text_block(d, (tx, sy + 76), hl, fh, st.ink, int(th * 1.15), anchor="lt")
        _text_block(d, (tx, yy + 14), bl, fb, st.muted, int(bh * 1.3), anchor="lt")
        sy += hgt + gap
    if footer:
        _rule(d, 1740, st)
        f, lines = _fit(d, footer, st, "serif", 60, S - 300, max_lines=1, min_size=44)
        _text_block(d, (S // 2, 1772), lines, f, st.ink, 70)
        _logo(c, st, 1880, 190)
    else:
        _logo(c, st, 1860, 200)
    return c


def steps(images: list[Path], st: Style, headline: str, sub: str, captions: list[str],
          closing: str = "", footnote: str = "") -> Image.Image:
    """Three pictures in a row, numbered, each with a caption. The pictures take whatever height the
    text leaves, so short captions mean bigger pictures instead of empty paper."""
    st.start(headline, sub, captions, closing, footnote)
    c = Image.new("RGB", (S, S), st.paper)
    d = ImageDraw.Draw(c)
    y = _header(c, d, st, headline, sub)
    n = min(3, len(images))
    P = 600
    gap = (S - n * P) // (n + 1)
    top = max(y + 60, 380)
    fc = st.font("text", 48)
    caps = [_wrap(d, captions[i] if i < len(captions) else "", fc, P - 20)[:3] for i in range(n)]
    cap_h = 90 + max(len(x) for x in caps) * 64
    fcl = None
    if closing:
        fcl, cl_lines = _fit(d, closing, st, "serif", 64, S - 300, max_lines=1, min_size=44)
    fs = st.font("fine", 34)
    fn_lines = _wrap(d, footnote, fs, S - 400)[:3] if footnote else []
    tail = (70 + 45 + 76 if closing else 0) + (30 + len(fn_lines) * 46 if fn_lines else 0)
    logo_top = 1840
    PH = int(min(P * 1.45, max(P, logo_top - 60 - top - cap_h - tail)))
    for i in range(n):
        x = gap + i * (P + gap)
        img = ImageOps.exif_transpose(Image.open(images[i])).convert("RGB")
        c.paste(_cover(img, P, PH), (x, top))
        cx = x + P // 2
        d.ellipse([cx - 44, top + PH - 44, cx + 44, top + PH + 44], fill=st.ink)
        d.text((cx, top + PH), str(i + 1), font=st.font("num", 52), fill=st.paper, anchor="mm")
        _text_block(d, (cx, top + PH + 90), caps[i], fc, st.ink, 64)
    y = top + PH + cap_h + 50
    if closing:
        _rule(d, y, st)
        y = _text_block(d, (S // 2, y + 45), cl_lines, fcl, st.ink, 76)
    if fn_lines:
        _text_block(d, (S // 2, y + 30), fn_lines, fs, st.muted, 46)
    _logo(c, st, logo_top, 220)
    return c


def lifestyle(image: Path, st: Style, headline: str, line: str = "") -> Image.Image:
    """A scene over most of the frame and a headline band below; the band is only as tall as its text,
    so the picture gets the rest."""
    st.start(headline, line)
    c = Image.new("RGB", (S, S), st.paper)
    d = ImageDraw.Draw(c)
    big = st.text == "phone"
    f, lines = _fit(d, headline, st, "serif", 140 if big else 104, S - 240, max_lines=2, min_size=92 if big else 64)
    st.head = f.size
    lead = max(112, int(f.size * 1.08))
    fs = st.font("light", 48 if big else 44)
    sub = _wrap(d, line, fs, S - 240)[:2] if line else []
    band = 60 + len(lines) * lead + (10 + len(sub) * 56 if sub else 0) + 40 + (90 if st.logo else 0) + 40
    pic_h = S - band
    img = ImageOps.exif_transpose(Image.open(image)).convert("RGB")
    c.paste(_cover(img, S, pic_h, (0.5, 0.45)), (0, 0))
    y = _text_block(d, (S // 2, pic_h + 60), lines, f, st.ink, lead)
    if sub:
        y = _text_block(d, (S // 2, y + 10), sub, fs, st.muted, 56)
    _logo(c, st, y + 40, 200)
    return c


def dimensions(photo: Path, st: Style, width: str, height: str, depth: str = "", headline: str = "", note: str = "") -> Image.Image:
    """The product cut out on paper with labelled width and height arrows."""
    st.start(width, height, depth, headline, note)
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
        d.text((S // 2, by + 130), f"Depth {depth}", font=st.font("light", 50 if st.text == "phone" else 42), fill=st.muted, anchor="mt")
    _logo(c, st, 1860, 200)
    return c


# ---------------------------------------------------------------- layers (exploded cross-section)

LAYER_KINDS = {
    "suede": (r"suede|leather|felt|outer|shell", (150, 152, 156)),
    "mesh": (r"shield|faraday|signal|rf|block|copper|nickel|mesh|lining", (206, 209, 212)),
    "velvet": (r"velvet|plush|inner|soft", (26, 27, 30)),
}


def layer_kind(name: str) -> str:
    for k, (rx, _) in LAYER_KINDS.items():
        if re.search(rx, name or "", re.I):
            return k
    return "plain"


def _texture(kind: str, w: int, h: int, seed: int) -> Image.Image:
    """Flat material swatches: mottled suede, fine woven mesh with a sheen, deep velvet."""
    rng = np.random.default_rng(seed)
    base = np.array(LAYER_KINDS.get(kind, ("", (210, 210, 206)))[1], float)
    if kind == "suede":
        n = cv2.GaussianBlur(rng.normal(0, 1, (h, w)), (0, 0), 18)
        n = n / (np.abs(n).max() or 1) * 18 + cv2.GaussianBlur(rng.normal(0, 1, (h, w)), (0, 0), 1.2) * 5
        a = base[None, None, :] + n[..., None]
    elif kind == "mesh":
        yy, xx = np.mgrid[0:h, 0:w]
        grid = ((xx % 9 < 2) | (yy % 9 < 2)).astype(float) * -22
        sheen = (np.sin((xx * 0.6 + yy) / max(w, h) * np.pi * 1.6) * 16)
        a = base[None, None, :] + (grid + sheen)[..., None]
    elif kind == "velvet":
        n = cv2.GaussianBlur(rng.normal(0, 1, (h, w)), (0, 0), 2) * 6
        grad = np.linspace(14, -6, w)[None, :]
        a = base[None, None, :] + (n + grad)[..., None]
    else:
        a = np.broadcast_to(base, (h, w, 3)).astype(float)
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))


def layers(st: Style, headline: str, sub: str, items: list[dict], footer: str = "") -> Image.Image:
    """An exploded cross-section: material sheets from outside (left) to inside (right), labelled, with
    the outside signal drawn stopping at the shielding."""
    st.start(headline, sub, items, footer)
    c = Image.new("RGB", (S, S), st.paper)
    d = ImageDraw.Draw(c)
    y = _header(c, d, st, headline, sub)
    items = items[:5]
    n = max(1, len(items))
    top = max(y + 120, 440)
    bottom = 1600 if footer else 1720
    sheet_w, skew = 140, 120                     # narrow sheets seen at an angle, never overlapping
    step = min(230, int(820 / n))
    x0 = 360
    h = bottom - top - skew - 60
    red = (200, 85, 61)
    shields = [i for i, it in enumerate(items) if layer_kind(it["title"]) == "mesh"]
    badge = []
    for i, it in enumerate(items):
        x = x0 + i * step
        poly = [(x, top + skew), (x + sheet_w, top), (x + sheet_w, top + h), (x, top + h + skew)]
        tex = _texture(layer_kind(it["title"]), sheet_w + 2, h + skew + 2, i + 3)
        m = Image.new("L", (sheet_w + 2, h + skew + 2), 0)
        ImageDraw.Draw(m).polygon([(px - x, py - top) for px, py in poly], fill=255)
        c.paste(tex, (x, top), m)
        d = ImageDraw.Draw(c)
        d.line([poly[0], poly[3]], fill=tuple(max(0, v - 80) for v in st.paper), width=7)   # cut edge
        d.line([poly[0], poly[1]], fill=tuple(max(0, v - 45) for v in st.paper), width=3)
        badge.append((x + sheet_w // 2, top + skew // 2 - 70))
    # the outside signal: waves that cross the outer layers and fade out inside the last shielding sheet
    if shields:
        wave = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        wd = ImageDraw.Draw(wave)
        first_x = x0 + shields[0] * step
        end_x = x0 + shields[-1] * step + sheet_w
        for frac in (0.32, 0.52, 0.72):
            yc = top + skew + (h - skew) * frac
            pts = [(xx, yc + 18 * np.sin(xx / 24) - max(0, xx - x0) * skew / sheet_w * 0.25) for xx in range(60, end_x, 5)]
            for p0, p1 in zip(pts, pts[1:]):
                fade = 1.0 if p0[0] < first_x else max(0.0, 1 - (p0[0] - first_x) / max(1, end_x - first_x))
                wd.line([p0, p1], fill=red + (int(235 * fade),), width=7)
        c.paste(wave, (0, 0), wave)
        d = ImageDraw.Draw(c)
        d.text((60, top + skew + (h - skew) * 0.32 - 150), "Outside", font=st.font("text", 44), fill=red)
        d.text((60, top + skew + (h - skew) * 0.32 - 98), "signal", font=st.font("text", 44), fill=red)
        sx = x0 + shields[-1] * step + sheet_w // 2
        d.line([(sx, top + h + skew + 18), (sx, top + h + skew + 48)], fill=red, width=4)
        d.text((sx, top + h + skew + 60), "Signal stops here", font=st.font("text", 44), fill=red, anchor="mt")
    for i, (bx, by) in enumerate(badge):
        d.ellipse([bx - 30, by - 30, bx + 30, by + 30], fill=st.ink)
        d.text((bx, by + 1), str(i + 1), font=st.font("num", 32), fill=st.paper, anchor="mm")
    d.text((x0, top + h + skew + 60), "Outside", font=st.font("light", 44), fill=st.muted, anchor="lt") if not shields else None
    # the key: numbered list on the right, same numbers as the sheets
    lx = x0 + (n - 1) * step + sheet_w + 120
    tw = S - lx - 70
    fh, fb = st.font("text", 56), st.font("light", 44)
    blocks = [(_wrap(d, it["title"], fh, tw - 80)[:2], _wrap(d, it.get("body", ""), fb, tw - 80)[:3]) for it in items]
    heights = [len(hl) * 64 + 10 + len(bl) * 56 for hl, bl in blocks]
    gap = max(36, (bottom - top - sum(heights)) // (n + 1))
    ly = top + gap
    for i, ((hl, bl), hh) in enumerate(zip(blocks, heights)):
        d.ellipse([lx, ly + 4, lx + 52, ly + 56], fill=st.ink)
        d.text((lx + 26, ly + 31), str(i + 1), font=st.font("num", 28), fill=st.paper, anchor="mm")
        yy = _text_block(d, (lx + 80, ly), hl, fh, st.ink, 64, anchor="lt")
        _text_block(d, (lx + 80, yy + 10), bl, fb, st.muted, 56, anchor="lt")
        ly += hh + gap
    if footer:
        _rule(d, 1740, st)
        f, lines = _fit(d, footer, st, "serif", 60, S - 300, max_lines=1, min_size=44)
        _text_block(d, (S // 2, 1772), lines, f, st.ink, 70)
        _logo(c, st, 1880, 190)
    else:
        _logo(c, st, 1860, 200)
    return c


# ---------------------------------------------------------------- listing video from the image set

VIDEO_FORMATS = {"16:9": (1920, 1080), "1:1": (1080, 1080), "9:16": (1080, 1920)}


def _still_clip(img: Path, out: Path, size: tuple[int, int], paper: tuple, seconds: float, zoom_in: bool,
                reveal: tuple | None = None) -> None:
    """One image as a slow push-in (or pull-out), centred on the paper colour.

    reveal=(fx, fy): open close up on that point (fractions of the image) and pull back to the whole
    image, eased, which makes a stronger first shot than a slow push-in."""
    from . import finishing
    w, h = size
    frames = int(seconds * 30)
    z = f"1+0.06*on/{frames}" if zoom_in else f"1.06-0.06*on/{frames}"
    xy = "x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
    if reveal:
        fx, fy = reveal
        t = f"(on/{frames})"
        e = f"({t}*{t}*(3-2*{t}))"                                   # ease in and out, no hold
        z = f"1.45-0.45*{e}"
        # keep the focus point where it sits in the full image while zooming out, clamped to the frame
        xy = (f"x='max(0,min(iw-iw/zoom,iw*{fx}-iw/zoom*{fx}))':y='max(0,min(ih-ih/zoom,ih*{fy}-ih/zoom*{fy}))'")
    col = "#%02x%02x%02x" % paper
    with Image.open(img) as im:
        iw, ih = im.size
    if reveal:
        # the opening photo fills the frame (cropped to shape), no bars
        vf = (f"scale={w * 2}:{h * 2}:force_original_aspect_ratio=increase,crop={w * 2}:{h * 2},"
              f"zoompan=z='{z}':{xy}:d={frames}:s={w}x{h}:fps=30,format=yuv420p")
    elif abs(iw / ih - w / h) < 0.02:
        # same shape as the frame (end cards): zoom the whole frame, keep its proportions
        vf = (f"scale={w * 2}:{h * 2},zoompan=z='{z}':{xy}"
              f":d={frames}:s={w}x{h}:fps=30,format=yuv420p")
    else:
        # a square listing image: zoom it at its own shape, then centre it on the bars
        side = min(w, h)
        vf = (f"scale={side * 2}:{side * 2}:force_original_aspect_ratio=decrease,pad={side * 2}:{side * 2}:(ow-iw)/2:(oh-ih)/2:color={col},"
              f"zoompan=z='{z}':{xy}:d={frames}:s={side}x{side}:fps=30,"
              f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color={col},format=yuv420p")
    finishing._run(finishing.FF + ["-loop", "1", "-i", str(img), "-vf", vf, "-t", f"{seconds:.2f}",
                                   "-c:v", "libx264", "-crf", "17", "-pix_fmt", "yuv420p", str(out)], "Image clip")


def _bar_colour(img: Path, st: Style) -> tuple:
    """Colour of the bars beside a square image in 16:9: white for a pure-white image (the main image),
    otherwise the brand's paper colour. Never a colour sampled from a photo, which can come out muddy."""
    a = np.asarray(Image.open(img).convert("RGB").resize((200, 200)))
    edge = np.concatenate([a[:, :3].reshape(-1, 3), a[:, -3:].reshape(-1, 3)])
    return (255, 255, 255) if (edge.min(axis=1) > 245).mean() > 0.95 else st.paper


def _trim(lg: Image.Image) -> Image.Image:
    """Crop the empty margin around a logo (transparent, or white on a flat logo)."""
    a = np.asarray(lg)
    ink = a[..., 3] > 10 if a[..., 3].min() < 250 else a[..., :3].min(axis=2) < 200
    ys, xs = np.where(ink)
    if not len(xs):
        return lg
    pad = 4
    return lg.crop((max(0, xs.min() - pad), max(0, ys.min() - pad), min(lg.width, xs.max() + pad), min(lg.height, ys.max() + pad)))


def end_card_image(st: Style, size: tuple[int, int], line: str = "", product: Path | None = None,
                   name: str = "", pill: bool = False) -> Image.Image:
    """Closing frame on the paper colour: the product (cut out) above the logo, or the logo alone. With no logo the
    brand's name is set as a wordmark, and pill draws the line as a button: a reel ended on a nearly blank card with a
    small grey "Shop now" (2026-12-11)."""
    w, h = size
    c = Image.new("RGB", (w, h), st.paper)
    logo_y = None
    if product:
        try:
            tile = _product_on(st, product, int(w * (0.5 if w > h else 0.62)), int(h * 0.56))
            c.paste(tile, ((w - tile.width) // 2, int(h * 0.1)))
            logo_y = int(h * 0.72)
        except Exception:  # noqa: BLE001 - fall back to the logo alone
            logo_y = None
    if st.logo:
        lw = int(min(w * 0.46, h * 0.72)) if logo_y is None else int(min(w * 0.34, h * 0.56))
        lg = _trim(ImageOps.exif_transpose(Image.open(st.logo)).convert("RGBA"))
        lg = lg.resize((lw, max(1, round(lg.height * lw / lg.width))), Image.LANCZOS)
        alpha = lg.getchannel("A") if lg.getextrema()[3][0] < 250 else \
            ImageChops.invert(lg.convert("L")).point(lambda v: min(255, int(v * 1.4)))
        y = logo_y if logo_y is not None else (h - lg.height) // 2 - (30 if line else 0)
        c.paste(Image.new("RGB", lg.size, st.ink), ((w - lw) // 2, y), alpha)
    d = ImageDraw.Draw(c)
    if not st.logo and name.strip():
        f, ls = _fit(d, name.strip(), st, "serif", int(min(w, h) * 0.11), int(w * 0.8), max_lines=1, min_size=int(min(w, h) * 0.06))
        d.text((w // 2, logo_y if logo_y is not None else h // 2 - int(min(w, h) * 0.06)), ls[0] if ls else name.strip(),
               font=f, fill=st.ink, anchor="ma")
    if line:
        y = int(h * 0.88) if logo_y else h // 2 + int(min(w, h) * 0.16)
        if pill:
            f = st.font("text", int(min(w, h) * 0.05))
            pw, ph = int(d.textlength(line, font=f)) + int(f.size * 2.4), int(f.size * 2.2)
            d.rounded_rectangle([(w - pw) // 2, y - ph // 2, (w + pw) // 2, y + ph // 2], radius=ph // 2, fill=st.ink)
            d.text((w // 2, y), line, font=f, fill=st.paper, anchor="mm")
        else:
            d.text((w // 2, y), line, font=st.font("light", int(min(w, h) * 0.045)), fill=st.muted, anchor="mt")
    return c


def _caption_overlay(st: Style, size: tuple[int, int], headline: str, line: str, out: Path) -> None:
    """A transparent frame with a paper band at the bottom carrying the headline, for fading in over video."""
    w, h = size
    c = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(c)
    sc = min(w, h) / S
    f, lines = _fit(d, headline, st, "serif", int(104 * sc), int(w * 0.86), max_lines=1, min_size=int(60 * sc))
    fs = st.font("light", int(44 * sc))
    sub = _wrap(d, line, fs, int(w * 0.86))[:1] if line else []
    band = int((60 + 112 + (66 if sub else 0) + 50) * sc)
    # on a tall frame the apps' caption and buttons cover the bottom fifth: the band sits above it (the reel's
    # headline sat in the Reels button zone, 2026-12-11)
    bottom = int(h * 0.78) if h > w * 1.5 else h
    d.rectangle([0, bottom - band, w, bottom], fill=st.paper + (242,))
    y = _text_block(d, (w // 2, bottom - band + int(50 * sc)), lines, f, st.ink + (255,), int(112 * sc))
    if sub:
        _text_block(d, (w // 2, y + int(6 * sc)), sub, fs, st.muted + (255,), int(56 * sc))
    c.save(out)


def slideshow(images: list[Path], st: Style, fmt: str, out: Path, music: Path | None, work: Path,
              seconds: list[float] | float = 3.6, crossfade: float = 0.6, end_line: str = "", opener: Path | None = None,
              opener_text: tuple = ("", ""), end_product: Path | None = None, end_name: str = "",
              end_pill: bool = False) -> float:
    """The listing images as a video: each one pushes in slowly, crossfades to the next, logo end card last.

    opener: a text-free scene photo shown first, full frame, pulling back from the product (the hook).
    Slides get shorter to make room for it, so the length stays the same."""
    from . import finishing
    size = VIDEO_FORMATS[fmt]
    work.mkdir(parents=True, exist_ok=True)
    clips = []
    if opener:
        # one shot: the scene pulls back from the product while the headline band fades in
        raw = work / f"openraw_{fmt.replace(':', 'x')}.mp4"
        _still_clip(opener, raw, size, st.paper, OPENER_S, True, reveal=product_focus(opener, band=False))
        clip = raw
        if opener_text[0]:
            ov = work / f"opencap_{fmt.replace(':', 'x')}.png"
            _caption_overlay(st, size, opener_text[0], opener_text[1], ov)
            clip = work / f"open_{fmt.replace(':', 'x')}.mp4"
            finishing._run(finishing.FF + ["-i", str(raw), "-loop", "1", "-i", str(ov), "-filter_complex",
                                           "[1]format=rgba,fade=in:st=0.6:d=0.6:alpha=1[o];[0][o]overlay=0:0:shortest=1,format=yuv420p",
                                           "-t", str(OPENER_S), "-c:v", "libx264", "-crf", "17", str(clip)], "Opening shot")
        clips.append(clip)
    durs = seconds if isinstance(seconds, list) else [seconds] * len(images)
    for i, img in enumerate(images):
        clip = work / f"c{i}_{fmt.replace(':', 'x')}.mp4"
        _still_clip(img, clip, size, _bar_colour(img, st), durs[i], zoom_in=(i % 2 == 0))
        clips.append(clip)
    card = work / f"card_{fmt.replace(':', 'x')}.png"
    end_card_image(st, size, end_line, end_product, end_name, end_pill).save(card)
    clip = work / f"cend_{fmt.replace(':', 'x')}.mp4"
    _still_clip(card, clip, size, st.paper, END_S, zoom_in=True)
    clips.append(clip)
    return finishing.sequence(clips, out, size, crossfade, music, False)


def video_order(slots: list[str]) -> list[str]:
    """Order for the video, which differs from the image gallery: open on the lifestyle scene (a hook),
    then the explaining images. The main image is left out: the closing frame shows the product with the logo."""
    first = [k for k in ("lifestyle",) if k in slots]
    return first + [k for k in slots if k not in first + ["main"]]


def product_focus(img: Path, band: bool = True) -> tuple:
    """Where the product sits in a scene image's picture area (fractions), for the opening reveal."""
    a = np.asarray(Image.open(img).convert("L").resize((200, 200)), float)
    if band:
        a = a[:150]                                         # ignore the headline band
    dark = a < np.percentile(a, 12)                         # velvet and key read darkest
    ys, xs = np.where(dark)
    if not len(xs):
        return (0.5, 0.4)
    return (float(np.median(xs)) / 200, float(np.median(ys)) / 200)


READ_WPS = 4.2          # words a viewer reads per second (brisk; titles are skimmed)
OPENER_S = 4.8
END_S = 3.0


def read_seconds(texts: list[str], minimum: float = 2.8, maximum: float = 5.5) -> float:
    """How long a slide stays up: a second to take in the picture, then time to read its words."""
    words = sum(len((t or "").split()) for t in texts)
    return round(min(maximum, max(minimum, 1.0 + words / READ_WPS)), 1)


def video_seconds(durations: list[float], opener: bool = False, crossfade: float = 0.6) -> float:
    clips = list(durations) + ([OPENER_S] if opener else []) + [END_S]
    return sum(clips) - crossfade * (len(clips) - 1)


# ---------------------------------------------------------------- people in scenes

PEOPLE = {
    "gender": {"any": "", "men": "a man", "women": "a woman", "mixed": "men and women"},
    "style": {
        "refined": "refined and well groomed: clean, trimmed nails, crisp neutral clothing (fine knit, tailored cuff), "
                   "minimal, discreet accessories, no tattoos; understated, modern and gender-neutral "
                   "in feel, so the product appeals to everyone",
        "casual": "relaxed and casual: soft everyday knitwear or cotton, natural grooming, easy and unposed",
        "sporty": "active and sporty: technical or athletic clothing, fit and energetic",
        "rugged": "outdoorsy and rugged: workwear and natural textures, weathered but tidy",
        "minimal": "minimal and architectural: monochrome clothing, clean lines, very little styling",
    },
    "age": {"any": "", "20s": "in their 20s", "30s-40s": "in their 30s to 40s", "50+": "aged 50 or over"},
}


def people_prompt(b: dict) -> str:
    """One sentence for scene prompts: who appears, from the brand kit's audience settings."""
    who = PEOPLE["gender"].get(b.get("people_gender") or "any", "")
    age = PEOPLE["age"].get(b.get("people_age") or "any", "")
    style = PEOPLE["style"].get(b.get("people_style") or "", "")
    notes = (b.get("people_notes") or "").strip().rstrip(".")
    if not (who or age or style or notes):
        return ""
    subj = " ".join(x for x in (who or "the person", age) if x)
    out = f"When a person or hands appear, they belong to {subj}"
    if style:
        out += f", {style}"
    if notes:
        out += f". {notes[0].upper() + notes[1:]}"
    return out + "."


# no objects named here: this goes into every product's scenes, and "polished car paint" (left from a key box's
# scenes) put a car beside a coffee mug in 4 of 6 pictures (2026-12-11)
# (no "neat, well-kept hands" here: the look goes to room shots too, and a hand came into one, 2026-12-12)
DEFAULT_LOOK = ("Premium brand photography for an online store: styled, calm and aspirational. Everything in frame "
                "is clean, new and well kept: spotless surfaces, tidy room, no clutter, dust, "
                "scratches or wear. Soft natural light, restrained neutral colours, shallow depth of field")
SHORT_LOOK = "Clean, premium and well kept: spotless surfaces, tidy rooms, soft natural light, restrained colours"


def brand_prompt(b: dict, short: bool = False) -> str:
    """What the brand kit adds to a generation prompt: the scene look, then who appears.

    short=True is for video prompts, which have a 1,000-character limit.
    """
    look = (b.get("scene_look") or "").strip().rstrip(".")
    if short:
        look = look[:220] if look else SHORT_LOOK
        who = PEOPLE["gender"].get(b.get("people_gender") or "any", "")
        age = PEOPLE["age"].get(b.get("people_age") or "any", "")
        style = (b.get("people_style") or "").replace("refined", "refined and well groomed")
        ppl = " ".join(x for x in (who, age) if x)
        tail = f". When people appear: {ppl}{', ' + style if style else ''}" if (ppl or style) else ""
        return look + tail + "."
    return (look or DEFAULT_LOOK) + ". " + people_prompt(b)


def people_summary(b: dict) -> str:
    parts = [b.get("people_gender") or "any gender", b.get("people_age") or "any age", b.get("people_style") or "no style set"]
    return ", ".join(parts) + (f"; {b['people_notes']}" if b.get("people_notes") else "")


# ---------------------------------------------------------------- checks

RISKY = [   # (pattern, why, where: "all" or "listing" for Amazon-image-only rules)
    (r"(\b100\s?%|\b(guarantee[ds]?|never fails?|theft[- ]?proof|unbreakable|blocks? (all|every))\b)",
     "Absolute claim: buyers and the platforms read this as a guarantee. Soften it or show the test behind it.", "all"),
    (r"\b(best|#\s?1|number one|top[- ]rated|award[- ]winning|cheapest)\b", "Ranking claim: needs proof you can show.", "all"),
    (r"\b(military[- ]grade|faraday[- ]certified|lab[- ]tested|clinically)\b", "Grade or test claim: only with a named standard and a test report you can show.", "all"),
    (r"\b(fda|ce|fcc|rohs|certified|approved)\b", "Certification named: only if you hold the certificate.", "all"),
    # Amazon's image rule: social and display ads may carry offers (Meta, Google, Kakao, Naver allow them); an offer
    # badge held back all 18 ads of a batch when this rule was applied to ads (2026-12-11)
    (r"\b(free shipping|sale|discount|\d+% off)\b", "Price or promo wording is not allowed in images.", "listing"),
    # Korean copy passed every check (2026-12-11): the same claims in Korean, plus what Korean ad rules single out for
    # cosmetics and food (treating or preventing illness, expert endorsement)
    (r"(최고(?!\s?급)|최초|유일(한|하게)?|1\s?위|넘버\s?원|국내\s?최대|업계\s?최초|No\.?\s?1)", "Ranking claim: needs proof you can show.", "all"),
    (r"(보장|무조건|완벽(한|하게|히)?|절대(로)?\s)", "Absolute claim: buyers and the platforms read this as a guarantee. Soften it or show the test behind it.", "all"),
    (r"(치료|(질병|질환|감기|노화|탈모|암)\s?예방|(피부|세포)\s?재생|염증|아토피|여드름\s?(개선|완화)|기미\s?(제거|개선)|탈모\s?(방지|개선)|의약품)",
     "Medical claim: cosmetics and food may not say they treat, prevent or cure (Korean labelling and advertising rules).", "all"),
    (r"((의사|피부과|전문의|약사)\s?(추천|인증|테스트|검증)|(의사|약사)가\s?만든)",
     "Expert endorsement: only with the named expert's consent and a record you can show.", "all"),
    (r"(인증|특허|임상\s?(완료|시험|테스트))", "Certification named: only if you hold the certificate.", "all"),
]


def set_checks(images: dict) -> list[dict]:
    """Feedback on the whole set rather than one image: what's missing and whether it all looks alike.

    images: slot -> path, in upload order.
    """
    out = []
    slots = list(images)
    secondary = [k for k in slots if k != "main"]
    if len(secondary) < 5:
        out.append({"level": "info", "text": f"{len(slots)} images. There is room for more: strong listings usually fill six or more slots."})
    missing = {"lifestyle": "No lifestyle image: show it where it lives.",
               "steps": "No how-to image: showing it in use answers 'does it work?'.",
               "size": "No size image: buyers check fit before they buy.",
               "layers": "No inside view: the feature that sets it apart isn't drawn."}
    for k, why in missing.items():
        if k not in slots:
            out.append({"level": "info", "text": why})
    stats = {}
    for k, p in images.items():
        g = np.asarray(Image.open(p).convert("L").resize((200, 200)), float)
        stats[k] = (g.mean(), g.std())
    if len(stats) >= 3:
        means = [m for m, _ in stats.values()]
        if max(means) - min(means) < 35:
            out.append({"level": "warn", "text": "Every image has about the same brightness, so the gallery reads as one "
                                                 "flat tone. One darker, high-contrast close-up would stand out."})
        if not any(k in slots for k in ("lifestyle", "steps")):
            out.append({"level": "warn", "text": "No picture shows the product in use or at home."})
    if not out:
        out.append({"level": "ok", "text": "The set covers the usual image types and has some range in tone."})
    return out


PHONE_W = 400          # roughly how wide a listing image shows on a phone search page


def phone_check(st: Style) -> list[dict]:
    """Warn when the headline or the smallest body text would be too small to read on a phone."""
    head = []
    if st.head and st.head * PHONE_W / S < HEAD_SMALL:
        head = [{"level": "warn", "text": f"On a phone (about {PHONE_W} px wide) the headline is about "
                                          f"{st.head * PHONE_W / S:.0f} px: it reads as body text, not as a headline. "
                                          "Shorten it" + ("." if st.text == "phone" else ", or switch the brand kit's listing text to the phone-readable look.")}]
    if not st.sizes:
        return head
    px = min(st.sizes) * PHONE_W / S
    if px < 8.5:
        return head + [{"level": "warn", "text": f"On a phone (about {PHONE_W} px wide) the smallest text is about {px:.0f} px: "
                                                 "hard to read. Shorten it or move it to the listing text."}]
    return head + [{"level": "ok", "text": f"Readable on a phone: the smallest text is about {px:.0f} px at {PHONE_W} px wide."}]


def text_checks(texts: list[str], where: str = "listing") -> list[dict]:
    """Risky claims in the words. where: "listing" (Amazon images: no promo wording) or "ad" (offers are allowed)."""
    out, seen = [], set()
    for t in texts:
        for rx, why, scope in RISKY:
            if scope != "all" and scope != where:
                continue
            for m in re.finditer(rx, t or "", re.I):
                if (m.group(0).lower(), why) not in seen:
                    seen.add((m.group(0).lower(), why))
                    out.append({"level": "warn", "text": f'"{m.group(0)}": {why}'})
    return out


def find_text(img: Image.Image) -> list[tuple[int, int, int, int]]:
    """Boxes of lines that look like printed text or icons with captions (MSER glyphs in a row).

    A heuristic, not OCR: it catches supplier watermarks, spec call-outs and badges; it can also flag the
    product's own printed branding, which Amazon allows on the product itself.
    """
    g = np.asarray(img.convert("L").resize((1000, 1000)))
    mser = cv2.MSER_create(5, 30, 2500)
    regions, boxes = mser.detectRegions(g)
    glyphs = []
    for (x, y, w, h) in boxes:
        if 8 <= h <= 60 and 0.15 <= w / h <= 1.3:
            patch = g[y:y + h, x:x + w]
            if patch.std() > 35:                     # ink on a ground, not soft shading
                glyphs.append((x, y, w, h))
    glyphs = sorted(set(glyphs), key=lambda b: (b[1] // 10, b[0]))
    lines, used = [], set()
    for i, a in enumerate(glyphs):
        if i in used:
            continue
        row = [a]
        for j in range(i + 1, len(glyphs)):
            b = glyphs[j]
            if j in used:
                continue
            last = row[-1]
            same_h = abs(b[3] - a[3]) <= max(4, a[3] * 0.35)
            same_y = abs((b[1] + b[3] / 2) - (a[1] + a[3] / 2)) <= a[3] * 0.4
            near = 0 <= b[0] - (last[0] + last[2]) <= a[3] * 1.2
            if same_h and same_y and near:
                row.append(b)
                used.add(j)
        if len(row) >= 4:
            x0 = min(r[0] for r in row); y0 = min(r[1] for r in row)
            x1 = max(r[0] + r[2] for r in row); y1 = max(r[1] + r[3] for r in row)
            lines.append((x0 * 2, y0 * 2, (x1 - x0) * 2, (y1 - y0) * 2))
    return lines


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
    txt = find_text(img)
    if txt:
        x, y, w, h = txt[0]
        out.append({"level": "warn", "text": f"Looks like text in {len(txt)} place(s), e.g. near x {x}, y {y}. Remove watermarks, "
                                             "captions and badges; the product's own printed branding is fine."})
    else:
        out.append({"level": "ok", "text": "No text or captions found in the image."})
    out.append({"level": "info", "text": "Check by eye: no logos you don't own, props or extra items in the frame."})
    return out
