"""Amazon A+ (Basic) content: clean module images plus the copy for every text field, checked against
Amazon's rules before upload.

Sources (checked 2026-12-08):
- Amazon's own guide, sell.amazon.com/blog/a-plus-content-design-guide: up to five Basic modules per ASIN,
  images no larger than 2 MB, no low-resolution or animated images, "avoid embedding text in images so mobile
  customers can read all the details", no "best-selling"/"top-rated" claims, no warranty or guarantee
  information in text, no pricing, promotional or shipping details, QR codes, links or contact information,
  never reference or compare with competitors, awards and endorsements need the certifying body and year.
- Module sizes and character limits are not on Amazon's public page; they come from two third-party guides
  that agree with each other (greenonion.ai, listimo.ai, both 2026). A+ Content Manager is the final word.
"""
import io
import re
from pathlib import Path

from PIL import Image, ImageFilter, ImageOps

from . import listing

# module: (width, height) at Amazon's listed size; exported at 2x (accepted when the ratio is kept, < 2 MB)
SIZES = {"header": (970, 600), "tile": (300, 300), "highlight": (300, 300)}
SCALE = 2
MAX_BYTES = 2_000_000

# Brand Story background (desktop): its size, and where Amazon lays its cards over it, as fractions of the picture
# (x0, y0, x1, y1). Their place is not published: measured from Seller Central's own preview. The story is a row of
# cards: one card sat about 32-57% across (2026-12-16); with a second card the row ran to about 86% (2026-12-17), so
# only the left ~30% and a sliver at the right edge stay in view. The zone is the whole row.
BRAND_STORY = {"size": (1464, 625), "card": (0.32, 0.23, 0.86, 0.89)}
CARD_MARGIN = 0.04            # the product keeps at least this much of the width clear of the card


def overlay_checks(size: tuple[int, int], product: list | tuple | None, spec: dict = BRAND_STORY) -> list[dict]:
    """A picture something will be laid over: is it the size asked for, and does the product stand clear of the card?
    product: its box as fractions (x0, y0, x1, y1), from locate.find or a person's mark; None says it must be marked.
    A background whose box began at 47% went out and Amazon's card covered its left end (2026-12-16); a remake at 63-92%
    then sat under the story's second card (2026-12-17)."""
    out = []
    if tuple(size) != tuple(spec["size"]):
        out.append({"level": "warn", "text": f"It is {size[0]} x {size[1]} px; this slot takes exactly {spec['size'][0]} x {spec['size'][1]}."})
    if product is None:
        out.append({"level": "warn", "text": "The product could not be found in the picture: mark it, so its place under the text card can be checked."})
        return out
    x0, y0, x1, y1 = product
    c0, cy0, c1, cy1 = spec["card"]
    under = x0 < c1 + CARD_MARGIN and x1 > c0 - CARD_MARGIN and y0 < cy1 and y1 > cy0
    if under:
        side = "right" if (x0 + x1) / 2 > (c0 + c1) / 2 else "left"
        need = round((c1 + CARD_MARGIN) * 100) if side == "right" else round((c0 - CARD_MARGIN) * 100)
        out.append({"level": "warn", "text": f"The text card (about {round(c0 * 100)}-{round(c1 * 100)}% across) covers part of the product, "
                                             f"which spans {round(x0 * 100)}-{round(x1 * 100)}%. Keep the product "
                                             + (f"from {need}% across onwards." if side == "right" else f"within the first {need}% across.")})
    else:
        out.append({"level": "ok", "text": f"The product ({round(x0 * 100)}-{round(x1 * 100)}% across) stands clear of the text card "
                                           f"({round(c0 * 100)}-{round(c1 * 100)}%)."})
    return out


def with_card(img: Image.Image, spec: dict = BRAND_STORY) -> Image.Image:
    """The picture with a white card where Amazon puts its text, to look at before it goes out."""
    from PIL import ImageDraw
    out = img.convert("RGB").copy()
    w, h = out.size
    c0, cy0, c1, cy1 = spec["card"]
    ImageDraw.Draw(out).rectangle([c0 * w, cy0 * h, c1 * w, cy1 * h], fill=(250, 250, 250), outline=(200, 200, 200), width=2)
    return out


LIMITS = {
    "aplus_header_headline": 150, "aplus_header_sub": 150, "aplus_header_body": 6000,
    "aplus_tile1_title": 160, "aplus_tile1_body": 1000, "aplus_tile2_title": 160, "aplus_tile2_body": 1000,
    "aplus_tile3_title": 160, "aplus_tile3_body": 1000,
    "aplus_hl_headline": 160, "aplus_hl_body": 1000, "aplus_description": 6000,
}
BULLET_MAX, BULLETS_MAX = 100, 8

BANNED = [
    (r"\b(best[- ]?sell(?:ing|er)|top[- ]?rated|#\s?1|number one|no\.\s?1)\b", "rank claims like best-selling or top-rated are not allowed"),
    (r"\b(warrant(?:y|ies|ied)|guarantee[ds]?|money[- ]back|satisfaction)\b", "no warranty or guarantee information in A+ text"),
    (r"(\$\s?\d|\b\d+\s?(?:usd|dollars|pounds|eur)\b|\bprice[ds]?\b|\bcheap(?:est)?\b|\bsale\b|\bdiscount\b|\b\d+\s?% off\b|\bdeal\b)", "no pricing or promotions"),
    (r"\b(free (?:shipping|delivery|returns)|ships? (?:free|fast|today)|prime delivery|next[- ]day)\b", "no shipping details"),
    (r"(https?://|www\.|\.com\b|@[a-z0-9-]+\.[a-z]|\bqr code\b|\bcall us\b|\bcontact us\b|\bemail us\b)", "no links, QR codes or contact details"),
    (r"\b(compared (?:to|with)|unlike (?:other|competing)|better than|vs\.?|versus|other brands?)\b", "never compare with competitors"),
    (r"\b(eco[- ]?friendly|biodegradable|environmentally friendly)\b", "environmental claims are not allowed without proof"),
    (r"\b(award[- ]winning|as seen on|endorsed by)\b", "awards and endorsements need the certifying body and year"),
]


def fit(src: Path, w: int, h: int) -> Image.Image:
    """Fill w x h without cutting into the subject: crop only a little; otherwise show the whole photo over a
    soft, blurred version of itself (no empty bars)."""
    im = ImageOps.exif_transpose(Image.open(src)).convert("RGB")
    keep_w = min(1.0, (w / h) * im.height / im.width)
    keep_h = min(1.0, (h / w) * im.width / im.height)
    if min(keep_w, keep_h) >= 0.85:
        return listing._cover(im, w, h, (0.5, 0.45))
    back = listing._cover(im, w, h).filter(ImageFilter.GaussianBlur(max(w, h) // 30))
    back = Image.blend(back, Image.new("RGB", (w, h), (246, 246, 244)), 0.25)
    sc = min(w / im.width, h / im.height)
    fg = im.resize((round(im.width * sc), round(im.height * sc)), Image.LANCZOS)
    back.paste(fg, ((w - fg.width) // 2, (h - fg.height) // 2))
    return back


def product_tile(st: listing.Style, product: Path, w: int, h: int) -> Image.Image:
    on = listing._photo_on_paper(st, product, w, h)
    return on if on is not None else listing._product_on(st, product, w, h)


def save_jpeg(img: Image.Image, path: Path) -> int:
    """Save under Amazon's 2 MB limit, stepping quality down if needed. Returns the size in bytes."""
    for q in (92, 88, 84, 80, 75):
        buf = io.BytesIO()
        img.convert("RGB").save(buf, "JPEG", quality=q, optimize=True)
        if buf.tell() <= MAX_BYTES:
            break
    path.write_bytes(buf.getvalue())
    return buf.tell()


def image_checks(img: Image.Image, size: int, module: str) -> list[dict]:
    out = []
    boxes = listing.find_text(img)
    out.append({"level": "warn" if boxes else "ok",
                "text": f"{module}: text-like marks found in the image; Amazon asks for words in the text fields, not the picture."
                if boxes else f"{module}: no text in the image."})
    out.append({"level": "ok" if size <= MAX_BYTES else "block", "text": f"{module}: {size / 1e6:.1f} MB (limit 2 MB)."})
    return out


def copy_checks(fields: dict, bullets: list[str], card_check) -> list[dict]:
    out = []
    for k, lim in LIMITS.items():
        v = (fields.get(k) or "").strip()
        if len(v) > lim:
            out.append({"level": "block", "text": f"{LABELS.get(k, k)} is {len(v)} characters; the limit is {lim}."})
    if len(bullets) > BULLETS_MAX:
        out.append({"level": "block", "text": f"{len(bullets)} highlights; the module takes {BULLETS_MAX}."})
    for b in bullets:
        if len(b) > BULLET_MAX:
            out.append({"level": "block", "text": f"Highlight \"{b[:40]}…\" is {len(b)} characters; the limit is {BULLET_MAX}."})
    texts = [(LABELS.get(k, k), fields.get(k) or "") for k in LIMITS] + [("Highlight", b) for b in bullets]
    seen = set()
    for label, t in texts:
        for rx, why in BANNED:
            for m in re.finditer(rx, t, re.I):
                key = (label, m.group(0).lower())
                if key not in seen:
                    seen.add(key)
                    out.append({"level": "block", "text": f"{label}: \"{m.group(0)}\" – {why}."})
    out += card_check([t for _, t in texts])
    if not any(c["level"] == "block" for c in out):
        out.append({"level": "ok", "text": "Copy is within every limit and free of the claims Amazon rejects."})
    return out


LABELS = {
    "aplus_header_headline": "Header headline", "aplus_header_sub": "Header subheadline", "aplus_header_body": "Header text",
    "aplus_tile1_title": "Feature 1 title", "aplus_tile1_body": "Feature 1 text", "aplus_tile2_title": "Feature 2 title",
    "aplus_tile2_body": "Feature 2 text", "aplus_tile3_title": "Feature 3 title", "aplus_tile3_body": "Feature 3 text",
    "aplus_hl_headline": "Highlights headline", "aplus_hl_body": "Highlights text", "aplus_description": "Description",
}


def copy_sheet(fields: dict, bullets: list[str], files: dict) -> str:
    """Plain-text sheet to paste into A+ Content Manager, module by module, with the image to upload."""
    g = lambda k: (fields.get(k) or "").strip()
    lines = ["A+ CONTENT (Basic) - paste each field into A+ Content Manager", ""]
    lines += ["MODULE 1  Standard image header with text", f"  Image: {files.get('header', '')}",
              f"  Headline: {g('aplus_header_headline')}", f"  Subheadline: {g('aplus_header_sub')}", f"  Body: {g('aplus_header_body')}", ""]
    lines += ["MODULE 2  Standard three images and text"]
    for i in (1, 2, 3):
        lines += [f"  Image {i}: {files.get(f'tile{i}', '')}", f"  Title {i}: {g(f'aplus_tile{i}_title')}", f"  Text {i}: {g(f'aplus_tile{i}_body')}"]
    lines += ["", "MODULE 3  Standard single image and highlights", f"  Image: {files.get('highlight', '')}",
              f"  Headline: {g('aplus_hl_headline')}", f"  Body: {g('aplus_hl_body')}"]
    lines += [f"  Highlight: {b}" for b in bullets]
    lines += ["", "MODULE 4  Standard product description text", f"  Body: {g('aplus_description')}", "",
              "Image alt text: describe what each picture shows in plain words (no claims, no keywords stuffing)."]
    return "\n".join(lines) + "\n"


def preview(st: listing.Style, imgs: dict, fields: dict, bullets: list[str], width: int = 970) -> Image.Image:
    """Roughly how the modules read on Amazon's desktop page, stacked top to bottom, with the words where
    Amazon shows them (next to or under the pictures). For checking only; never uploaded."""
    from PIL import ImageDraw
    g = lambda k: (fields.get(k) or "").strip()
    pad, ink, muted = 24, (17, 17, 17), (86, 89, 89)
    tf = st.font("text", 22)
    hf = st.font("text", 30)
    bf = st.font("light", 17)
    probe = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    blocks = []

    def text_block(lines_spec, w):
        h = 0
        for font, txt, _ in lines_spec:
            if txt:
                h += len(listing._wrap(probe, txt, font, w)) * int(font.size * 1.35) + 8
        return h

    # module 1: header image, then its headline and text under it
    hdr = imgs["header"].resize((width, round(width * 600 / 970)), Image.LANCZOS)
    spec = [(hf, g("aplus_header_headline"), ink), (tf, g("aplus_header_sub"), muted), (bf, g("aplus_header_body"), muted)]
    blocks.append(("header", hdr, spec, text_block(spec, width - 2 * pad)))
    # module 2: three tiles with title and text under each
    tw = (width - 4 * pad) // 3
    tiles = [imgs[f"tile{i}"].resize((tw, tw), Image.LANCZOS) for i in (1, 2, 3)]
    specs = [[(tf, g(f"aplus_tile{i}_title"), ink), (bf, g(f"aplus_tile{i}_body"), muted)] for i in (1, 2, 3)]
    blocks.append(("tiles", tiles, specs, max(text_block(s, tw) for s in specs) + tw))
    # module 3: image left, headline, text and highlights right
    hw = 300
    spec3 = [(hf, g("aplus_hl_headline"), ink), (bf, g("aplus_hl_body"), muted)] + [(bf, "• " + b, ink) for b in bullets]
    blocks.append(("highlight", imgs["highlight"].resize((hw, hw), Image.LANCZOS), spec3, max(hw, text_block(spec3, width - hw - 3 * pad))))
    # module 4: description text
    spec4 = [(bf, g("aplus_description"), ink)]
    blocks.append(("desc", None, spec4, text_block(spec4, width - 2 * pad)))

    head_h = 56
    total = head_h + sum((b[1].height if b[0] == "header" else 0) + b[3] + 2 * pad for b in blocks) + pad
    c = Image.new("RGB", (width, total), (255, 255, 255))
    d = ImageDraw.Draw(c)
    d.rectangle([0, 0, width, head_h - 1], fill=(240, 240, 238))
    d.text((pad, head_h // 2), "From the brand (A+ preview, desktop; not for upload)", font=st.font("text", 18), fill=muted, anchor="lm")

    def draw_spec(spec, x, y, w):
        for font, txt, col in spec:
            if not txt:
                continue
            for ln in listing._wrap(d, txt, font, w):
                d.text((x, y), ln, font=font, fill=col)
                y += int(font.size * 1.35)
            y += 8
        return y

    y = head_h + pad
    for kind, img, spec, th in blocks:
        if kind == "header":
            c.paste(img, (0, y))
            y = draw_spec(spec, pad, y + img.height + 14, width - 2 * pad) + pad
        elif kind == "tiles":
            for i, (t, s) in enumerate(zip(img, spec)):
                x = pad + i * (tw + pad)
                c.paste(t, (x, y))
                draw_spec(s, x, y + tw + 12, tw)
            y += th + 2 * pad
        elif kind == "highlight":
            c.paste(img, (pad, y))
            draw_spec(spec, pad * 2 + hw, y, width - hw - 3 * pad)
            y += th + 2 * pad
        else:
            y = draw_spec(spec, pad, y, width - 2 * pad) + pad
        d.line([(pad, y - pad // 2), (width - pad, y - pad // 2)], fill=(230, 230, 228))
    return c.crop((0, 0, width, min(total, y + pad)))
