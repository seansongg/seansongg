"""Social ad set: one scene (or the product photo) laid out as a feed square, a feed portrait and a
story, in the brand's fonts and colours, with the checks a paid social ad needs.

Layout rules (Meta's guidance for placements, checked 2026-12):
- Stories and Reels: keep the top ~14% and bottom ~20% free of text, logos and buttons; the app's own
  profile bar and reply box cover them.
- Feed: keep text off the outer edge (5%); text should cover a modest share of the picture.
"""
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps

from . import listing

FORMATS = {
    "feed_1x1": {"size": (1080, 1080), "label": "Feed square 1:1", "safe": (0.05, 0.05)},
    "feed_4x5": {"size": (1080, 1350), "label": "Feed portrait 4:5", "safe": (0.05, 0.05)},
    "story_9x16": {"size": (1080, 1920), "label": "Story / Reels 9:16", "safe": (0.14, 0.20)},
}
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


def _text_block_height(d, st, w, headline, sub, offer, has_logo, fmt):
    big = {"story_9x16": 0.1, "feed_4x5": 0.085}.get(fmt, 0.072)
    hf, hl = listing._fit(d, headline, st, "serif", int(w * big), int(w * 0.86), max_lines=2, min_size=int(w * 0.055))
    sf = st.font("light", int(w * 0.036))
    sl = listing._wrap(d, sub, sf, int(w * 0.86))[:2] if sub else []
    cf = st.font("text", int(w * 0.034))
    of = st.font("num", int(w * 0.03))
    pill_h = int(cf.size * 2.3)
    parts = {
        "logo": int(w * 0.05) if has_logo else 0,
        "offer": int(of.size * 1.9) + int(w * 0.025) if offer else 0,
        "head": len(hl) * int(hf.size * 1.05),
        "sub": (len(sl) * int(sf.size * 1.35) + int(sf.size * 0.6)) if sl else 0,
        "gap": int(w * 0.04),
        "pill": pill_h,
    }
    return sum(parts.values()), (hf, hl, sf, sl, cf, of, pill_h)


def compose(fmt: str, scene: Path | None, product: Path, st: listing.Style, headline: str, sub: str = "",
            cta: str = "Shop now", offer: str = "") -> tuple[Image.Image, list[dict]]:
    """Product (or scene) in the upper zone, words in their own zone below, never on top of the product."""
    spec = FORMATS[fmt]
    w, h = spec["size"]
    top_safe, bottom_safe = int(h * spec["safe"][0]), int(h * spec["safe"][1])
    st.start()
    probe = ImageDraw.Draw(Image.new("RGB", (w, h)))
    block_h, (hf, hl, sf, sl, cf, of, pill_h) = _text_block_height(probe, st, w, headline, sub, offer, bool(st.logo), fmt)
    y_end = h - bottom_safe - int(h * 0.025)
    y0 = y_end - block_h                          # top of the words
    ink, paper = st.ink, st.paper
    on_photo = scene is not None

    if on_photo:
        img = ImageOps.exif_transpose(Image.open(scene)).convert("RGB")
        sc = max(w / img.width, h / img.height)
        im = img.resize((max(w, round(img.width * sc)), max(h, round(img.height * sc))), Image.LANCZOS)
        fx, fy = listing.product_focus(scene, band=False)
        target_y = max(top_safe, int(h * 0.06)) + (y0 - max(top_safe, int(h * 0.06))) * 0.62
        oy = int(min(max(fy * im.height - target_y, 0), im.height - h))
        ox = int(min(max(fx * im.width - w / 2, 0), im.width - w))
        c = im.crop((ox, oy, ox + w, oy + h))
        product_y = fy * im.height - oy                               # where the product now sits
        if product_y > y0 - h * 0.08:
            # the words would cover the product: scene in its own panel above, words on paper below
            panel_h = y0 - int(h * 0.04)
            c = Image.new("RGB", (w, h), paper)
            keep = min(1.0, (panel_h / w) * img.width / img.height)   # share of the photo's height a full-width crop keeps
            if keep >= 0.8:
                sc2 = max(w / img.width, panel_h / img.height)
                im2 = img.resize((max(w, round(img.width * sc2)), max(panel_h, round(img.height * sc2))), Image.LANCZOS)
                oy2 = int(min(max(fy * im2.height - panel_h * 0.66, 0), im2.height - panel_h))
                ox2 = int(min(max(fx * im2.width - w / 2, 0), im2.width - w))
                c.paste(im2.crop((ox2, oy2, ox2 + w, oy2 + panel_h)), (0, 0))
            else:
                # cropping would cut the product: show the whole photo, framed on the paper
                pad = int(h * 0.04)
                ph = panel_h - pad
                pw = min(w - 2 * int(w * 0.07), round(img.width * ph / img.height))
                ph = round(img.height * pw / img.width)
                c.paste(img.resize((pw, ph), Image.LANCZOS), ((w - pw) // 2, pad + (panel_h - pad - ph) // 2))
            on_photo = False
    if on_photo:
        # soft dark scrim under the words so they read on any photo
        grad_top = max(0, y0 - int(h * 0.16))
        ramp = np.clip((np.arange(h) - grad_top) / max(1, (y0 + block_h * 0.25) - grad_top), 0, 1)
        mask = Image.fromarray((ramp * 200).astype("uint8")[:, None].repeat(w, 1), "L")
        c = Image.composite(Image.new("RGB", (w, h), tuple(int(v * 0.45) for v in ink)), c, mask)
        text_col = paper
        product_box = (0, int(product_y) - 1, w, int(product_y) + 1)
    elif scene is not None:
        text_col = ink
        product_box = (0, 0, w, y0 - int(h * 0.04))                    # the scene panel ends above the words
    else:
        c = Image.new("RGB", (w, h), paper)
        zone_top = max(top_safe, int(h * 0.05))
        avail = y0 - int(h * 0.03) - zone_top
        on = listing._photo_on_paper(st, product, w, avail) or listing._product_on(st, product, w, avail)
        c.paste(on, (0, zone_top))
        text_col = ink
        # the product's own extent, from where it differs from the paper
        diff = np.abs(np.asarray(on, float) - np.array(paper, float)).sum(2) > 40
        ys = np.where(diff.any(1))[0]
        product_box = (0, zone_top + int(ys.min()), w, zone_top + int(ys.max())) if len(ys) else (0, zone_top, w, zone_top + avail)

    d = ImageDraw.Draw(c)
    ink_area = 0
    pill_fill, pill_text = (paper, ink) if on_photo else (ink, paper)
    y = y0
    if st.logo:
        _logo(c, st, (w // 2, y), int(w * 0.17), text_col)
        y += int(w * 0.05)
    if offer:
        ow = int(d.textlength(offer, font=of)) + int(of.size * 1.6)
        d.rounded_rectangle([(w - ow) // 2, y, (w + ow) // 2, y + int(of.size * 1.9)], radius=8, outline=text_col, width=2)
        d.text((w // 2, y + int(of.size * 0.95)), offer, font=of, fill=text_col, anchor="mm")
        y += int(of.size * 1.9) + int(w * 0.025)
    for ln in hl:
        d.text((w // 2, y), ln, font=hf, fill=text_col, anchor="mt")
        b = d.textbbox((w // 2, y), ln, font=hf, anchor="mt")
        ink_area += (b[2] - b[0]) * (b[3] - b[1])
        y += int(hf.size * 1.05)
    if sl:
        y += int(sf.size * 0.6)
        for ln in sl:
            d.text((w // 2, y), ln, font=sf, fill=text_col, anchor="mt")
            b = d.textbbox((w // 2, y), ln, font=sf, anchor="mt")
            ink_area += (b[2] - b[0]) * (b[3] - b[1])
            y += int(sf.size * 1.35)
    y += int(w * 0.04)
    cta = (cta or "Shop now").strip()
    pw = int(d.textlength(cta, font=cf)) + int(cf.size * 2.4)
    d.rounded_rectangle([(w - pw) // 2, y, (w + pw) // 2, y + pill_h], radius=pill_h // 2, fill=pill_fill)
    ink_area += pw * pill_h
    d.text((w // 2, y + pill_h // 2), cta, font=cf, fill=pill_text, anchor="mm")

    checks = layout_checks(c, st, fmt, y0, y + pill_h, top_safe, bottom_safe, text_col, on_photo, product_box, ink_area / (w * h))
    return c, checks


def layout_checks(img: Image.Image, st: listing.Style, fmt: str, text_top: int, text_bottom: int,
                  top_safe: int, bottom_safe: int, text_col, on_photo: bool, product_box=None, ink_share: float = 0.0) -> list[dict]:
    w, h = img.size
    out = []
    if product_box:
        covered = product_box[3] > text_top + 4
        out.append({"level": "warn" if covered else "ok",
                    "text": ("The words may sit on the product. " + ("Use a scene where the product is higher in the frame, or a calmer lower third."
                             if on_photo else "Shorten the words.")) if covered else "The words stay clear of the product."})
    if fmt.startswith("story"):
        ok = text_top >= top_safe and text_bottom <= h - bottom_safe
        out.append({"level": "ok" if ok else "warn",
                    "text": "Text and button sit inside the story safe area (top 14%, bottom 20% kept clear)." if ok
                    else "Text reaches into the top 14% or bottom 20%, where the app's own bars cover it. Shorten the headline."})
    out.append({"level": "ok" if ink_share <= 0.2 else "warn",
                "text": f"Words and button cover {ink_share:.0%} of the picture." + ("" if ink_share <= 0.2 else " Over 20% tends to reach fewer people: shorten it.")})
    # contrast of the text against what is actually behind it
    region = np.asarray(img.crop((int(w * 0.1), text_top, int(w * 0.9), max(text_top + 1, text_bottom))).convert("RGB")).reshape(-1, 3).astype(float)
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
