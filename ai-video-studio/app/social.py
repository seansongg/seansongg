"""Social ad set: one scene (or the product photo) laid out as a feed square, a feed portrait and a
story, in the brand's fonts and colours, with the checks a paid social ad needs.

Layout rules (Meta's guidance for placements, checked 2026-12):
- Stories and Reels: keep the top ~14% and bottom ~20% free of text, logos and buttons; the app's own
  profile bar and reply box cover them.
- Feed: keep text off the outer edge (5%); text should cover a modest share of the picture.
"""
import re
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps

from . import listing

FORMATS = {
    "feed_1x1": {"size": (1080, 1080), "label": "Feed square 1:1", "safe": (0.05, 0.05)},
    "feed_4x5": {"size": (1080, 1350), "label": "Feed portrait 4:5", "safe": (0.05, 0.05)},
    "story_9x16": {"size": (1080, 1920), "label": "Story / Reels 9:16", "safe": (0.14, 0.20)},
    # wide display placements: Naver GFA and Google Display (1.91:1, also Meta's link ads) and YouTube / display 16:9.
    # A Cheil media plan has these; the studio made only Meta's three (2026-12-12)
    "wide_191": {"size": (1200, 628), "label": "Naver GFA / Google Display 1.91:1", "safe": (0.06, 0.06)},
    "wide_16x9": {"size": (1920, 1080), "label": "YouTube / display 16:9", "safe": (0.06, 0.08)},
}


# a social ad set is Meta's three sizes; the wide banners come from the ad batch, where they are picked (the set making
# all five sizes after the wide ones were added broke its layouts and versions, 2026-12-12)
SET_FORMATS = ("feed_1x1", "feed_4x5", "story_9x16")


# named ad looks, each with the reason to pick it; colours come from the brand kit, so the brand guide still passes.
# Every ad looked the same, a quiet photo over words, with no choice where taste decides (2026-12-12)
LOOKS = {
    "editorial": "Editorial: the photo with the words in the brand's ink; calm and premium.",
    "colour_block": "Colour block: a solid band of the brand colour carries the words; bold, reads at a glance in a feed.",
    "split": "Split: the photo on one side, the brand colour with the words on the other; clean and structured.",
    "sticker": "Promo sticker: the offer in a round badge on the picture; for a sale or a launch offer.",
}


def _recoloured(st, colour):
    import copy
    s2 = copy.copy(st)
    s2.paper = tuple(colour)
    s2.ink = (255, 255, 255) if _luma(colour) < 0.4 else (24, 24, 26)
    s2.look = "editorial"
    return s2


def _sticker(c, st, offer: str, fmt: str):
    """The offer in a filled round badge at the top right, inside the safe area."""
    w, h = c.size
    r = int(min(w, h) * 0.12)
    top = int(h * FORMATS[fmt]["safe"][0])
    cx, cy = w - int(w * 0.06) - r, top + int(h * 0.03) + r
    d = ImageDraw.Draw(c)
    fill = tuple(st.accent)
    ink = (255, 255, 255) if _luma(fill) < 0.4 else (24, 24, 26)
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=fill)
    size = int(r * 0.42)
    while size > 10:
        f = st.font("num", size)
        lines = listing._wrap(d, offer, f, int(r * 1.5))
        if len(lines) <= 3 and all(d.textlength(x, font=f) <= r * 1.55 for x in lines):
            break
        size -= 2
    lh = int(f.size * 1.1)
    y = cy - lh * len(lines) / 2 + lh / 2
    for ln in lines:
        d.text((cx, y), ln, font=f, fill=ink, anchor="mm")
        y += lh
    return [cx - r, cy - r, cx + r, cy + r]


def _unit(fmt: str) -> int:
    """The size the words are scaled from: the width. A wide banner is shown about as wide as a feed post, so its words
    need the same share of the width to stay readable on a phone (sized from its height, they came out 10 px)."""
    return FORMATS[fmt]["size"][0]
PHONE_W = 390          # a phone shows a feed or story picture about this wide


def _luma(rgb) -> float:
    def ch(c):
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = rgb
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def contrast(a, b) -> float:
    la, lb = sorted((_luma(a), _luma(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _logo(c: Image.Image, st: listing.Style, xy, width: int, colour) -> None:
    if not st.logo:
        return
    lg = ImageOps.exif_transpose(Image.open(st.logo)).convert("RGBA")
    lg = lg.resize((width, max(1, round(lg.height * width / lg.width))), Image.LANCZOS)
    if lg.getextrema()[3][0] < 250:
        alpha = lg.getchannel("A")
    else:
        alpha = ImageChops.invert(lg.convert("L")).point(lambda v: min(255, int(v * 1.4)))
    c.paste(Image.new("RGB", lg.size, colour), (xy[0] - width // 2, xy[1]), alpha)


def _words(d, st, width, headline, sub, offer, has_logo, fmt, side=False, scale=1.0):
    """Fonts, wrapped lines and the height of the word block for a column `width` wide."""
    w = _unit(fmt)
    big = {"story_9x16": 0.1, "feed_4x5": 0.085}.get(fmt, 0.072) * scale
    lines = 3 if side else 2
    hf, hl = listing._fit(d, headline, st, "serif", int(w * big), width, max_lines=lines, min_size=int(w * 0.05))
    sf = st.font("light", int(w * 0.034))
    sl = listing._wrap(d, sub, sf, width)[:3 if side else 2] if sub else []
    cf = st.font("text", int(w * 0.034))
    of = st.font("num", int(w * 0.03))
    pill_h = int(cf.size * 2.3)
    inline_offer = fmt == "feed_1x1" and not side   # square: the offer sits beside the button, saving a row
    parts = [int(w * (0.04 if fmt == "feed_1x1" else 0.05)) if has_logo else 0,
             (int(of.size * 1.9) + int(w * 0.025)) if offer and not inline_offer else 0,
             len(hl) * int(hf.size * 1.05),
             (len(sl) * int(sf.size * 1.35) + int(sf.size * 0.6)) if sl else 0,
             int(w * 0.035), pill_h]
    return sum(parts), dict(hf=hf, hl=hl, sf=sf, sl=sl, cf=cf, of=of, pill_h=pill_h, inline_offer=inline_offer)


def _draw_words(c, st, f, x, y, width, align, text_col, pill_fill, pill_text, offer, cta, fmt, parts=None, rects=None):
    """Logo, offer, headline, sub and button from (x, y). align 'center' (x = middle) or 'left'. Returns (bottom, ink area).
    `parts` moves a piece on its own: {"logo"|"text"|"button": (x, y)} in the same terms as (x, y); `rects` receives
    each piece's box [x0, y0, x1, y1]."""
    d = ImageDraw.Draw(c)
    w = _unit(fmt)
    # the font's ascender line, not the top of each line's own letters: a line without tall letters ("every") rode up
    # into the one above (2026-12-11)
    anchor = "ma" if align == "center" else "la"
    area = 0
    parts = parts or {}
    rects = rects if rects is not None else {}
    left = lambda cx: cx - width // 2 if align == "center" else cx

    def place(name, x, y):
        return parts.get(name, (x, y))
    if st.logo:
        lw = int(w * (0.14 if fmt == "feed_1x1" else 0.17))
        lx, ly = place("logo", x, y)
        _logo(c, st, (lx if align == "center" else lx + lw // 2, ly), lw, text_col)
        lh = int(w * (0.04 if fmt == "feed_1x1" else 0.05))
        cxl = lx if align == "center" else lx + lw // 2
        rects["logo"] = [cxl - lw // 2, ly, cxl + lw // 2, ly + lh]
        y += lh
    of, cf, pill_h = f["of"], f["cf"], f["pill_h"]
    x, y = place("text", x, y)
    t0 = y
    if offer and not f["inline_offer"]:
        ow = int(d.textlength(offer, font=of)) + int(of.size * 1.6)
        bx = x - ow // 2 if align == "center" else x
        d.rounded_rectangle([bx, y, bx + ow, y + int(of.size * 1.9)], radius=8, outline=text_col, width=2)
        d.text((bx + ow // 2, y + int(of.size * 0.95)), offer, font=of, fill=text_col, anchor="mm")
        y += int(of.size * 1.9) + int(w * 0.025)
    for ln in f["hl"]:
        d.text((x, y), ln, font=f["hf"], fill=text_col, anchor=anchor)
        b = d.textbbox((x, y), ln, font=f["hf"], anchor=anchor)
        area += (b[2] - b[0]) * (b[3] - b[1])
        y += int(f["hf"].size * 1.05)
    if f["sl"]:
        y += int(f["sf"].size * 0.6)
        for ln in f["sl"]:
            d.text((x, y), ln, font=f["sf"], fill=text_col, anchor=anchor)
            b = d.textbbox((x, y), ln, font=f["sf"], anchor=anchor)
            area += (b[2] - b[0]) * (b[3] - b[1])
            y += int(f["sf"].size * 1.35)
    rects["text"] = [left(x), t0, left(x) + width, y]
    y += int(w * 0.035)
    x, y = place("button", x, y)
    cta = (cta or "Shop now").strip()
    pw = int(d.textlength(cta, font=cf)) + int(cf.size * 2.4)
    ow = (int(d.textlength(offer, font=of)) + int(of.size * 1.6)) if offer and f["inline_offer"] else 0
    gap = int(w * 0.02) if ow else 0
    row = pw + gap + ow
    px = x - row // 2 if align == "center" else x
    d.rounded_rectangle([px, y, px + pw, y + pill_h], radius=pill_h // 2, fill=pill_fill)
    d.text((px + pw // 2, y + pill_h // 2), cta, font=cf, fill=pill_text, anchor="mm")
    area += pw * pill_h
    if ow:
        ox = px + pw + gap
        d.rounded_rectangle([ox, y + 4, ox + ow, y + pill_h - 4], radius=8, outline=text_col, width=2)
        d.text((ox + ow // 2, y + pill_h // 2), offer, font=of, fill=text_col, anchor="mm")
    rects["button"] = [px, y, px + row, y + pill_h]
    return y + pill_h, area


def _fit_box(img_w, img_h, box, frame_w, frame_h, keep_top, keep_bottom, margin):
    """Cover-crop offsets that keep the product box inside [keep_top, keep_bottom] and inside the width, or None."""
    sc = max(frame_w / img_w, frame_h / img_h)
    W, H = img_w * sc, img_h * sc
    bx0, by0, bx1, by1 = box[0] * W, box[1] * H, box[2] * W, box[3] * H
    if bx1 - bx0 > frame_w - 2 * margin or by1 - by0 > keep_bottom - keep_top:
        return None
    oy = min(max(by1 - keep_bottom, 0), H - frame_h)
    if by0 - oy < keep_top:
        oy = max(0, by0 - keep_top)
    if by1 - oy > keep_bottom or by0 - oy < keep_top - 1:
        return None
    ox = min(max((bx0 + bx1) / 2 - frame_w / 2, 0), W - frame_w)
    if bx0 - ox < margin - 1 or bx1 - ox > frame_w - margin + 1:
        return None
    return sc, int(ox), int(oy)


def clean_adj(adj) -> dict:
    """A person's layout changes for one ad, kept to known keys and sane ranges."""
    if not isinstance(adj, dict):
        return {}
    num = lambda v, lo, hi: min(hi, max(lo, float(v)))
    out = {}
    wd = adj.get("words")
    if isinstance(wd, dict) and "x" in wd and "y" in wd:
        out["words"] = {"x": num(wd["x"], 0, 1), "y": num(wd["y"], 0, 1)}
    ph = adj.get("photo")
    if isinstance(ph, dict) and {"zoom", "cx", "cy"} <= ph.keys():
        out["photo"] = {"zoom": num(ph["zoom"], 1, 4), "cx": num(ph["cx"], 0, 1), "cy": num(ph["cy"], 0, 1)}
    if adj.get("scale") is not None:
        out["scale"] = num(adj["scale"], 0.6, 1.5)
    if adj.get("align") in ("center", "left"):
        out["align"] = adj["align"]
    if adj.get("tone") in ("light", "dark"):
        out["tone"] = adj["tone"]
    pa = adj.get("parts")
    if isinstance(pa, dict):
        keep = {k: {"x": num(v["x"], 0, 1), "y": num(v["y"], 0, 1)} for k, v in pa.items()
                if k in ("logo", "text", "button") and isinstance(v, dict) and "x" in v and "y" in v}
        if keep:
            out["parts"] = keep
    return out


def map_adj(adj: dict, src: str, dst: str) -> dict:
    """The same layout on another size: the words keep their place within the part of the frame where words may
    go (a story's top and bottom bars are left out), the photo keeps its centre and zoom."""
    out = dict(adj)
    if "words" in adj:
        (t0, b0), (t1, b1) = FORMATS[src]["safe"], FORMATS[dst]["safe"]
        rel = (adj["words"]["y"] - t0) / max(0.01, 1 - t0 - b0)
        out["words"] = {"x": adj["words"]["x"], "y": t1 + min(1, max(0, rel)) * (1 - t1 - b1)}
    if "parts" in adj:
        (t0, b0), (t1, b1) = FORMATS[src]["safe"], FORMATS[dst]["safe"]
        out["parts"] = {k: {"x": v["x"], "y": t1 + min(1, max(0, (v["y"] - t0) / max(0.01, 1 - t0 - b0))) * (1 - t1 - b1)}
                        for k, v in adj["parts"].items()}
    return out


def script_checks(st: listing.Style) -> list[dict]:
    """Which font drew the words when the brand's has no letters for them, and a stop when none could."""
    if st.missing:
        return [{"level": "warn", "text": st.script_note or "No font on this computer has these letters: the words would show as empty boxes."}]
    return [{"level": "info", "text": st.script_note}] if st.script_note else []


def guide(brand: dict) -> dict:
    """The brand's rules for every ad, from its kit: palette, words never to use, a line every ad must carry,
    the logo's smallest size and its clear space (both as % of the ad's width). Empty when none are set."""
    hexes = re.findall(r"#[0-9a-fA-F]{6}", brand.get("guide_colors") or "")
    num = lambda k: max(0.0, min(50.0, float(brand.get(k) or 0)))
    return {"colors": [tuple(int(h[i:i + 2], 16) for i in (1, 3, 5)) for h in hexes],
            "banned": [w.strip() for w in re.split(r"[\n,]", brand.get("guide_banned") or "") if w.strip()],
            "required": (brand.get("guide_required") or "").strip(),
            "logo_min": num("guide_logo_min"), "logo_clear": num("guide_logo_clear")}


def guide_checks(g: dict, texts: list[str], st: listing.Style, info: dict | None) -> list[dict]:
    """An ad against the brand's guide, so an art director doesn't have to catch these by eye."""
    out = []
    said = " ".join(t for t in texts if t).casefold()
    for w in g.get("banned") or []:
        if w.casefold() in said:
            out.append({"level": "warn", "text": f"Brand guide: \u201c{w}\u201d is on the brand's do-not-use list."})
    if g.get("required") and g["required"].casefold() not in said:
        out.append({"level": "warn", "text": f"Brand guide: every ad must say \u201c{g['required']}\u201d."})
    if g.get("colors"):
        for name, rgb in (("text", st.ink), ("background", st.paper)):
            if min(sum((a - b) ** 2 for a, b in zip(rgb, c)) ** 0.5 for c in g["colors"]) > 30:
                out.append({"level": "warn", "text": f"Brand guide: the {name} colour #{''.join(f'{v:02x}' for v in rgb)} "
                                                     "isn't in the brand palette."})
    rects = (info or {}).get("parts") or {}
    w = ((info or {}).get("size") or [0])[0]
    logo = rects.get("logo")
    if logo and w:
        share = (logo[2] - logo[0]) / w * 100
        if g.get("logo_min") and share < g["logo_min"] - 0.5:
            out.append({"level": "warn", "text": f"Brand guide: the logo is {share:.0f}% of the width; the guide asks "
                                                 f"for at least {g['logo_min']:.0f}%."})
        pad = g.get("logo_clear", 0) * w / 100
        if pad:
            zone = (logo[0] - pad, logo[1] - pad, logo[2] + pad, logo[3] + pad)
            if any(_overlap(zone, r) for k, r in rects.items() if k != "logo" and r):
                out.append({"level": "warn", "text": "Brand guide: words or the button sit inside the logo's clear space."})
    return out


def _overlap(a, b) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def compose(fmt: str, scene: Path | None, product: Path, st: listing.Style, headline: str, sub: str = "",
            cta: str = "Shop now", offer: str = "", box: tuple | None = None, adj: dict | None = None,
            info: dict | None = None, bare: bool = False) -> tuple[Image.Image, list[dict]]:
    """Lay out one ad. The words never sit on the product. With the product's box in the scene (from Claude),
    the photo can fill the frame (words below or beside it); without it the photo is never cropped into.
    `adj` is a person's layout (clean_adj): where the words go, how the photo is framed, the headline's size,
    alignment and text colour; the checks then judge their layout the same way. `info` receives the geometry
    an editor needs (the word block, the photo's framing)."""
    adj = clean_adj(adj)
    look = getattr(st, "look", "editorial")
    if look in LOOKS and look != "editorial" and not adj and not bare:
        w0, h0 = FORMATS[fmt]["size"]
        if look == "sticker":
            st2 = _recoloured(st, st.paper); st2.paper, st2.ink = st.paper, st.ink
            c, checks = compose(fmt, scene, product, st2, headline, sub, cta, "" if offer else offer, box, info=info)
            if offer:
                badge = _sticker(c, st, offer, fmt)
                if info is not None:
                    info.setdefault("parts", {})["offer"] = badge
            else:
                checks.append({"level": "info", "text": "Promo sticker needs an offer; laid out without the badge."})
            return c, checks + [{"level": "info", "text": "Look: " + LOOKS[look].split(":")[0] + "."}]
        st2 = _recoloured(st, st.accent)
        if look == "split" and w0 <= h0 * 1.4 and h0 <= w0 * 1.3:      # a story is too narrow to split: colour block
            st2.force_side = True
        c, checks = compose(fmt, scene, product, st2, headline, sub, cta, offer, None, info=info)
        return c, checks + [{"level": "info", "text": "Look: " + LOOKS[look].split(":")[0] + "."}]
    if adj and scene is None:
        adj.pop("photo", None)
    if adj and not bare:
        return _compose_adjusted(fmt, scene, product, st, headline, sub, cta, offer, box, adj, info)
    spec = FORMATS[fmt]
    w, h = spec["size"]
    top_safe, bottom_safe = int(h * spec["safe"][0]), int(h * spec["safe"][1])
    st.start(headline, sub, cta, offer)
    probe = ImageDraw.Draw(Image.new("RGB", (w, h)))
    margin = int(w * 0.07)
    block_h, f = _words(probe, st, w - 2 * margin, headline, sub, offer, bool(st.logo), fmt)
    y_end = h - bottom_safe - int(h * 0.025)
    y0 = y_end - block_h
    ink, paper = st.ink, st.paper
    layout, text_col = "plain", ink
    words_x, words_y, words_w, align = w // 2, y0, w - 2 * margin, "center"

    wide = w > h * 1.2 or getattr(st, "force_side", False)   # banners (and the split look): photo left, words right
    if scene is not None:
        img = ImageOps.exif_transpose(Image.open(scene)).convert("RGB")
        fit = _fit_box(img.width, img.height, box, w, h, max(top_safe, int(h * 0.03)), y0 - int(h * 0.05), margin // 2) if box and not wide else None
        if fit:                                      # full-bleed photo, words on a soft scrim below the product
            sc, ox, oy = fit
            c = img.resize((round(img.width * sc), round(img.height * sc)), Image.LANCZOS).crop((ox, oy, ox + w, oy + h))
            grad_top = max(0, y0 - int(h * 0.16))
            ramp = np.clip((np.arange(h) - grad_top) / max(1, (y0 + block_h * 0.25) - grad_top), 0, 1)
            mask = Image.fromarray((ramp * 200).astype("uint8")[:, None].repeat(w, 1), "L")
            if not bare:
                c = Image.composite(Image.new("RGB", (w, h), tuple(int(v * 0.45) for v in ink)), c, mask)
            layout, text_col = "bleed", paper
            product_bottom = int(box[3] * img.height * sc - oy)
        else:
            side = None
            if box and (fmt == "feed_1x1" or wide):      # photo on the left, words on the right
                pw = int(w * (0.52 if wide else 0.56))
                side = _fit_box(img.width, img.height, box, pw, h, int(h * 0.04), h - int(h * 0.04), int(pw * 0.04))
            if side:
                sc, ox, oy = side
                c = Image.new("RGB", (w, h), paper)
                c.paste(img.resize((round(img.width * sc), round(img.height * sc)), Image.LANCZOS).crop((ox, oy, ox + pw, oy + h)), (0, 0))
                col_x, col_w = pw + int(w * 0.05), w - pw - int(w * 0.09)
                block_h, f = _words(probe, st, col_w, headline, sub, offer, bool(st.logo), fmt, side=True)
                layout, words_x, words_y, words_w, align = "side", col_x, (h - block_h) // 2, col_w, "left"
                product_bottom = -1
            elif wide:                               # a banner without the product's box: the whole photo, uncropped
                pw = int(w * 0.52)
                c = Image.new("RGB", (w, h), paper)
                pad = int(h * 0.06)
                s2 = min((pw - 2 * pad) / img.width, (h - 2 * pad) / img.height)
                im2 = img.resize((max(1, round(img.width * s2)), max(1, round(img.height * s2))), Image.LANCZOS)
                c.paste(im2, ((pw - im2.width) // 2, (h - im2.height) // 2))
                col_x, col_w = pw + int(w * 0.04), w - pw - int(w * 0.08)
                block_h, f = _words(probe, st, col_w, headline, sub, offer, bool(st.logo), fmt, side=True)
                layout, words_x, words_y, words_w, align = "side", col_x, (h - block_h) // 2, col_w, "left"
                product_bottom = -1
            else:                                    # no reliable box: never crop into the photo
                panel_h = y0 - int(h * 0.04)
                c = Image.new("RGB", (w, h), paper)
                # the share of the photo kept when it fills the panel's width; over 1 it is shorter than the panel
                # and filling would leave black bands above and below it (2026-12-12)
                keep = (panel_h / w) * img.width / img.height
                pfit = _fit_box(img.width, img.height, box, w, panel_h, int(panel_h * 0.03), panel_h - int(panel_h * 0.03), margin // 2) if box else None
                if pfit:                                 # full-width panel, cropped around the product's known box
                    sc2, ox2, oy2 = pfit
                    c.paste(img.resize((round(img.width * sc2), round(img.height * sc2)), Image.LANCZOS).crop((ox2, oy2, ox2 + w, oy2 + panel_h)), (0, 0))
                elif 0.97 <= keep <= 1.0:
                    sc2 = w / img.width
                    im2 = img.resize((w, round(img.height * sc2)), Image.LANCZOS)
                    oy2 = (im2.height - panel_h) // 2
                    c.paste(im2.crop((0, oy2, w, oy2 + panel_h)), (0, 0))
                else:
                    pad = int(h * 0.04)        # a photo may run under the story's top bar; only words must avoid it
                    ph = panel_h - pad
                    pw2 = min(w - 2 * int(w * 0.06), round(img.width * ph / img.height))
                    ph = round(img.height * pw2 / img.width)
                    c.paste(img.resize((pw2, ph), Image.LANCZOS), ((w - pw2) // 2, pad + (panel_h - pad - ph) // 2))
                layout = "panel"
                product_bottom = panel_h
    elif wide:                                       # a banner on the brand colour: product left, words right
        pw = int(w * 0.5)
        c = Image.new("RGB", (w, h), paper)
        on = listing._product_on(st, product, pw, int(h * 0.88))
        c.paste(on, ((pw - on.width) // 2, (h - on.height) // 2))
        col_x, col_w = pw + int(w * 0.04), w - pw - int(w * 0.08)
        block_h, f = _words(probe, st, col_w, headline, sub, offer, bool(st.logo), fmt, side=True)
        layout, words_x, words_y, words_w, align = "side", col_x, (h - block_h) // 2, col_w, "left"
        product_bottom = -1
    else:
        c = Image.new("RGB", (w, h), paper)
        zone_top = max(top_safe, int(h * 0.05))
        avail = y0 - int(h * 0.03) - zone_top
        on = listing._photo_on_paper(st, product, w, avail) or listing._product_on(st, product, w, avail)
        c.paste(on, (0, zone_top))
        diff = np.abs(np.asarray(on, float) - np.array(paper, float)).sum(2) > 40
        ys = np.where(diff.any(1))[0]
        product_bottom = zone_top + int(ys.max()) if len(ys) else zone_top + avail

    pill_fill, pill_text = (paper, ink) if layout == "bleed" else (ink, paper)
    if bare:                                         # the picture alone, for a layout arranged by hand
        return c, []
    rects = {}
    bottom, area = _draw_words(c, st, f, words_x, words_y, words_w, align, text_col, pill_fill, pill_text, offer, cta, fmt,
                               None, rects)
    if info is not None:
        info["parts"], info["anchors"] = rects, _anchors(rects, align)
        x0 = words_x - words_w // 2 if align == "center" else words_x
        info.update(size=[w, h], layout=layout, block=[x0, words_y, x0 + words_w, bottom], align=align,
                    words={"x": (x0 + words_w / 2) / w, "y": words_y / h}, safe=list(spec["safe"]),
                    photo=(_framing(img, w, h, fit) if layout == "bleed" else None), has_scene=scene is not None,
                    product_bottom=product_bottom)
    checks = layout_checks(c, st, fmt, words_y, bottom, top_safe, bottom_safe, text_col, layout == "bleed",
                           (0, 0, w, product_bottom), area / (w * h), words_x if align == "left" else None)
    checks.append({"level": "info", "text": {"bleed": "Layout: photo fills the frame, words below the product.",
                                             "side": "Layout: photo on the left, words on the right.",
                                             "panel": "Layout: the whole photo above the words (no crop into the product).",
                                             "plain": "Layout: the product on your brand colour."}[layout]})
    return c, checks + script_checks(st)


def _framing(img, w, h, fit) -> dict:
    """The automatic full-bleed framing as zoom and centre, so an editor starts from what the ad shows."""
    sc, ox, oy = fit
    sc0 = max(w / img.width, h / img.height)
    W, H = img.width * sc, img.height * sc
    return {"zoom": sc / sc0, "cx": (ox + w / 2) / W, "cy": (oy + h / 2) / H, "span": [W, H]}


def _compose_adjusted(fmt, scene, product, st, headline, sub, cta, offer, box, adj, info):
    """An ad laid out by hand: the automatic layout's look, with the person's word position, photo framing,
    headline size, alignment and text colour. Checks still run: words on the product, the story's bars,
    contrast, size."""
    spec = FORMATS[fmt]
    w, h = spec["size"]
    top_safe, bottom_safe = int(h * spec["safe"][0]), int(h * spec["safe"][1])
    st.start(headline, sub, cta, offer)
    auto = {}
    compose(fmt, scene, product, st, headline, sub, cta, offer, box, info=auto)   # where the automatic layout put things
    probe = ImageDraw.Draw(Image.new("RGB", (w, h)))
    margin = int(w * 0.07)
    align = adj.get("align", "left" if auto["layout"] == "side" else "center")
    words_w = auto["block"][2] - auto["block"][0] if auto["layout"] == "side" else w - 2 * margin
    block_h, f = _words(probe, st, words_w, headline, sub, offer, bool(st.logo), fmt, side=auto["layout"] == "side",
                        scale=adj.get("scale", 1.0))
    ink, paper = st.ink, st.paper
    product_rect = None
    if "photo" in adj:                               # the person frames the photo: it fills the frame
        img = ImageOps.exif_transpose(Image.open(scene)).convert("RGB")
        sc = max(w / img.width, h / img.height) * adj["photo"]["zoom"]
        W, H = round(img.width * sc), round(img.height * sc)
        ox = int(min(max(adj["photo"]["cx"] * W - w / 2, 0), W - w))
        oy = int(min(max(adj["photo"]["cy"] * H - h / 2, 0), H - h))
        c = img.resize((W, H), Image.LANCZOS).crop((ox, oy, ox + w, oy + h))
        layout, photo = "bleed", {**adj["photo"], "span": [W, H]}
        if box:
            product_rect = (box[0] * W - ox, box[1] * H - oy, box[2] * W - ox, box[3] * H - oy)
    else:                                            # the automatic background, words taken off it
        layout, photo = auto["layout"], auto.get("photo")
        c, _ = compose(fmt, scene, product, st, headline, sub, cta, offer, box, bare=True)
        if layout == "bleed" and box and photo:
            W, H = photo["span"]
            ox, oy = photo["cx"] * W - w / 2, photo["cy"] * H - h / 2
            product_rect = (box[0] * W - ox, box[1] * H - oy, box[2] * W - ox, box[3] * H - oy)
        elif layout in ("panel", "plain"):
            product_rect = (0, 0, w, auto["product_bottom"])
        elif layout == "side":
            product_rect = (0, 0, auto["block"][0] - int(w * 0.05), h)
    tone = adj.get("tone") or ("light" if layout == "bleed" else "dark")
    text_col = paper if tone == "light" else ink
    pill_fill, pill_text = (paper, ink) if tone == "light" else (ink, paper)
    if "words" in adj:
        cx, top = adj["words"]["x"] * w, adj["words"]["y"] * h
    else:
        cx, top = (auto["block"][0] + auto["block"][2]) / 2, auto["block"][1]
    cx = min(max(cx, words_w / 2), w - words_w / 2)
    top = int(min(max(top, 0), h - block_h))
    x0 = int(cx - words_w / 2)
    wx = int(cx) if align == "center" else x0
    parts = None
    if "parts" in adj:                              # each piece where the person put it
        parts = {k: (int(v["x"] * w), int(v["y"] * h)) for k, v in adj["parts"].items()}
    probe_rects = {}
    _draw_words(c.copy(), st, f, wx, top, words_w, align, text_col, pill_fill, pill_text, offer, cta, fmt, parts, probe_rects)
    if parts:                                       # keep every piece inside the frame
        for k, (px, py) in list(parts.items()):
            r = probe_rects.get(k)
            if r:
                dx = -min(0, r[0]) - max(0, r[2] - w)
                dy = -min(0, r[1]) - max(0, r[3] - h)
                parts[k] = (px + dx, py + dy)
        probe_rects = {}
        _draw_words(c.copy(), st, f, wx, top, words_w, align, text_col, pill_fill, pill_text, offer, cta, fmt, parts, probe_rects)
    if layout == "bleed" and tone == "light":       # a soft dark band behind each piece, not over the whole photo
        ys = np.arange(h)
        ramp = np.zeros(h)
        for r in probe_rects.values():
            a0, a1 = max(0, r[1] - int(h * 0.12)), min(h, r[3] + int(h * 0.06))
            ramp = np.maximum(ramp, np.clip((ys - a0) / max(1, r[1] - a0), 0, 1) * np.clip((a1 - ys) / max(1, int(h * 0.06)), 0, 1))
        mask = Image.fromarray((ramp * 200).astype("uint8")[:, None].repeat(w, 1), "L")
        c = Image.composite(Image.new("RGB", (w, h), tuple(int(v * 0.45) for v in ink)), c, mask)
    rects = {}
    bottom, area = _draw_words(c, st, f, wx, top, words_w, align, text_col, pill_fill, pill_text, offer, cta, fmt, parts, rects)
    block = [min(r[0] for r in rects.values()), min(r[1] for r in rects.values()),
             max(r[2] for r in rects.values()), max(r[3] for r in rects.values())]
    checks = layout_checks(c, st, fmt, block[1], block[3], top_safe, bottom_safe, text_col, layout == "bleed", None,
                           area / (w * h), max(0, block[0]), by_hand=True)
    if product_rect is not None:
        hit = any(_overlap(product_rect, (r[0] + 4, r[1] + 4, r[2] - 4, r[3] - 4)) for r in rects.values())
        checks.insert(0, {"level": "warn" if hit else "ok",
                          "text": "The words sit on the product: move them, or frame the photo so the product is elsewhere."
                          if hit else "The words stay clear of the product."})
    if parts:                                       # pieces moved on their own must not land on each other
        names = sorted(rects)
        crossed = [(a, b) for i, a in enumerate(names) for b in names[i + 1:]
                   if _overlap(rects[a], (rects[b][0] + 2, rects[b][1] + 2, rects[b][2] - 2, rects[b][3] - 2))]
        if crossed:
            # a button dragged onto the line under the headline passed every check (2026-12-10)
            checks.insert(0, {"level": "warn", "text": "Two pieces overlap (" + ", ".join(f"{a} and {b}" for a, b in crossed)
                              + "): move them apart."})
    checks.append({"level": "info", "text": "Layout: arranged by hand."})
    if info is not None:
        info.update(size=[w, h], layout=layout, block=block, align=align, words={"x": cx / w, "y": top / h},
                    safe=list(spec["safe"]), photo=photo, has_scene=scene is not None,
                    product=[round(v) for v in product_rect] if product_rect else None,
                    parts=rects, anchors=_anchors(rects, align))
    return c, checks + script_checks(st)


def _anchors(rects: dict, align: str) -> dict:
    """Where each piece is, as the editor stores it: its anchor (centre, or left edge when left-aligned) and top."""
    def ax(k, r):
        if align == "center" or k == "logo":
            return (r[0] + r[2]) / 2 if align == "center" else r[0]
        return r[0]
    return {k: [ax(k, r), r[1]] for k, r in rects.items()}


def layout_checks(img: Image.Image, st: listing.Style, fmt: str, text_top: int, text_bottom: int,
                  top_safe: int, bottom_safe: int, text_col, on_photo: bool, product_box=None, ink_share: float = 0.0,
                  col_x: int | None = None, by_hand: bool = False) -> list[dict]:
    w, h = img.size
    out = []
    if product_box and col_x is None:
        covered = product_box[3] > text_top + 4
        out.append({"level": "warn" if covered else "ok",
                    "text": ("The words may sit on the product. " + ("Use a scene where the product is higher in the frame, or a calmer lower third."
                             if on_photo else "Shorten the words.")) if covered else "The words stay clear of the product."})
    if fmt.startswith("story"):
        ok = text_top >= top_safe and text_bottom <= h - bottom_safe
        out.append({"level": "ok" if ok else "warn",
                    "text": "Text and button sit inside the story safe area (top 14%, bottom 20% kept clear)." if ok
                    else "Text reaches into the top 14% or bottom 20%, where the app's own bars cover it. "
                    + ("Move the words between the dotted lines." if by_hand else "Shorten the headline.")})
    out.append({"level": "ok" if ink_share <= 0.2 else "warn",
                "text": f"Words and button cover {ink_share:.0%} of the picture." + ("" if ink_share <= 0.2 else " Over 20% tends to reach fewer people: shorten it.")})
    # contrast of the text against what is actually behind it
    x0, x1 = (col_x, w - int(w * 0.04)) if col_x is not None else (int(w * 0.1), int(w * 0.9))
    region = np.asarray(img.crop((x0, text_top, x1, max(text_top + 1, text_bottom))).convert("RGB")).reshape(-1, 3).astype(float)
    far = np.abs(region - np.array(text_col, float)).sum(1) > 120          # leave the letters out of the background
    bg = tuple(int(v) for v in np.median(region[far] if far.any() else region, axis=0))
    cr = contrast(text_col, bg)
    out.append({"level": "ok" if cr >= 4.5 else "warn",
                "text": f"Text contrast {cr:.1f}:1 against the background." + ("" if cr >= 4.5 else " Below 4.5:1 is hard to read; use a calmer photo.")})
    if st.sizes:
        px = min(st.sizes) * PHONE_W / w
        out.append({"level": "ok" if px >= 11 else "warn",
                    "text": f"Smallest text is about {px:.0f} px on a phone." + ("" if px >= 11 else " Too small: shorten the line under the headline.")})
    return out
