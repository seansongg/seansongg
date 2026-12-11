"""Put a see-through product picture (a rendered 3D angle) into a background, on this computer.

The product's pixels are never redrawn: only scaled, given shadows on the surface it stands on, and (if asked) a
light tint toward the scene's colour of light. So the shape is exactly the 3D file's, every time; only the
background was ever generated. Free.
"""
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

LIGHT = {"off": 0.0, "subtle": 0.18}
SHADOWS = ("auto", "left", "right", "back", "none")
REFLECT = {"none": 0.0, "faint": 0.6, "clear": 1.0}


def schlick(phi_deg: float, f0: float = 0.04) -> float:
    """How much a polished (dielectric) surface reflects seen phi degrees from straight above (90 = grazing):
    about 0.34 at eye level (78), 0.05 from well above (50)."""
    c = np.cos(np.radians(phi_deg))
    return float(f0 + (1 - f0) * (1 - c) ** 5)


def light_side(bg: Image.Image) -> float:
    """Where the light comes from, -1 (left) to 1 (right), from how much brighter one side of the scene is."""
    g = np.asarray(bg.convert("L").resize((96, 96)), dtype=np.float32)
    left, right = g[:, :32].mean(), g[:, 64:].mean()
    d = (right - left) / max(1.0, (right + left) / 2)
    return float(np.clip(d * 4, -1, 1))


def _base(alpha: np.ndarray) -> tuple[int, int, int]:
    """The bottom row of the product and the left and right ends of its foot (the lowest 4% of its height)."""
    ys, xs = np.where(alpha > 127)
    if not len(ys):
        raise ValueError("The product picture is empty: save the angle again.")
    top, bottom = ys.min(), ys.max()
    foot = alpha[max(top, bottom - max(2, (bottom - top) // 25)):bottom + 1] > 127
    cols = np.where(foot.any(0))[0]
    return int(bottom), int(cols.min()), int(cols.max())


def place(product: Image.Image, bg: Image.Image, x: float = 0.5, y: float = 0.8, height: float = 0.45,
          shadow: str = "auto", light: str = "subtle", width: int | None = None, mirror: Image.Image | None = None,
          reflection: str = "none", phi: float = 75.0, zoom: float = 2.2,
          light_az: float | None = None) -> tuple[Image.Image, dict]:
    """The product with its foot at (x, y) of the frame (fractions), `height` of the frame tall.

    mirror: the viewer's render of the same angle from the camera mirrored in the surface (wider lens by `zoom`); with
    reflection "faint" or "clear" it is laid on the surface under the product, as a polished top reflects (stronger
    seen from eye level, fading and blurring with distance). light_az: the light's azimuth when the product was
    relit to match the scene; the automatic shadow then falls away from that light.
    Returns the picture and what was done (box, light side, tint), so a check or a person can see it."""
    if shadow not in SHADOWS or light not in LIGHT or reflection not in REFLECT:
        raise ValueError("Unknown shadow, light or reflection setting.")
    if reflection != "none" and mirror is None:
        raise ValueError("Match the light first: the reflection is rendered from below the surface.")
    bg = bg.convert("RGB")
    if width and width < bg.width:
        bg = bg.resize((width, round(bg.height * width / bg.width)), Image.LANCZOS)
    W, H = bg.size
    p = product.convert("RGBA")
    a = np.asarray(p)[:, :, 3]
    ys, xs = np.where(a > 8)
    if not len(ys):
        raise ValueError("The product picture is empty: save the angle again.")
    still_w, still_h = p.size
    x0, y0 = int(xs.min()), int(ys.min())
    p = p.crop((xs.min(), ys.min(), xs.max() + 1, ys.max() + 1))
    sc = max(0.02, min(0.95, height)) * H / p.height
    p = p.resize((max(1, round(p.width * sc)), max(1, round(p.height * sc))), Image.LANCZOS)
    pa = np.asarray(p)[:, :, 3]
    bottom, fl, fr = _base(pa)
    ox = round(x * W - (fl + fr) / 2)
    oy = round(y * H - bottom)
    fwd = 0.0
    if shadow == "auto" and light_az is not None:
        side = float(np.sin(np.radians(light_az)))
        fwd = max(0.0, -float(np.cos(np.radians(light_az))))      # backlight throws the shadow toward the camera
    else:
        side = light_side(bg) if shadow == "auto" else {"left": -1.0, "right": 1.0, "back": 0.0, "none": 0.0}[shadow]

    canvas = bg.copy()
    if shadow != "none":
        foot_w = max(4, fr - fl)
        # soft shadow on the surface, wider than the foot and leaning away from the light. (A silhouette laid flat
        # behind the product peeked out past it as a hard-cornered block at eye level, so it isn't used.)
        cast = Image.new("L", (W, H), 0)
        shift = -side * foot_w * 0.35
        hgt = foot_w * 0.11
        ImageDraw.Draw(cast).ellipse([ox + fl - foot_w * 0.12 + shift, oy + bottom - hgt * 1.2,
                                      ox + fr + foot_w * 0.12 + shift, oy + bottom + hgt * (0.6 + 1.4 * fwd)], fill=105)
        cast = cast.filter(ImageFilter.GaussianBlur(max(3, foot_w * 0.09)))
        # contact shadow: the product's own lowest band, nudged down and blurred, so it follows a curved or
        # uneven foot (a flat ellipse at the lowest point left a round base looking afloat at its sides)
        band = max(3, p.height // 12)
        low = np.zeros_like(pa)
        low[max(0, bottom - band):bottom + 1] = pa[max(0, bottom - band):bottom + 1]
        ct = Image.new("L", (W, H), 0)
        ct.paste(Image.fromarray((low > 127).astype(np.uint8) * 200), (ox, oy + max(2, foot_w // 60)))
        ct = ct.filter(ImageFilter.GaussianBlur(max(1.5, foot_w * 0.018)))
        dark = np.maximum(np.asarray(cast, dtype=np.float32), np.asarray(ct, dtype=np.float32)) / 255
        c = np.asarray(canvas, dtype=np.float32) * (1 - dark[:, :, None] * 0.85)
        canvas = Image.fromarray(np.clip(c, 0, 255).astype(np.uint8))

    refl = {}
    if reflection != "none":
        canvas, refl = _reflect(canvas, mirror, still_w, still_h, x0, y0, sc, ox, oy, oy + bottom, p.height,
                                REFLECT[reflection], phi, zoom)

    tint = [1.0, 1.0, 1.0]
    k = LIGHT[light]
    if k:
        # the scene's colour of light around where the product stands, as a gentle multiply (never a repaint)
        x0, x1 = max(0, ox - p.width // 2), min(W, ox + p.width * 3 // 2)
        y0, y1 = max(0, oy - p.height // 2), min(H, oy + p.height * 3 // 2)
        if x1 > x0 and y1 > y0:
            m = np.asarray(bg.crop((x0, y0, x1, y1)), dtype=np.float32).reshape(-1, 3).mean(0)
            rel = m / max(1.0, m.mean())
            tint = [float(1 + k * (r - 1)) for r in rel]
            rgb = np.asarray(p, dtype=np.float32)
            rgb[:, :, :3] = np.clip(rgb[:, :, :3] * np.array(tint, dtype=np.float32), 0, 255)
            p = Image.fromarray(rgb.astype(np.uint8), "RGBA")
    canvas.paste(p, (ox, oy), p)
    return canvas, {"box": [ox, oy, p.width, p.height], "light_side": round(side, 2), "tint": [round(t, 3) for t in tint],
                    "size": [W, H], **refl}


def _reflect(canvas, mirror, still_w, still_h, x0, y0, sc, ox, oy, contact, ph, level, phi, zoom):
    """The mirror render flipped and laid under the product: it lines up with the product along the surface because it
    was rendered from the camera's mirror image with a lens `zoom` times wider, about the same canvas centre."""
    W, H = canvas.size
    r = mirror.convert("RGBA")
    if r.size != (still_w, still_h):
        r = r.resize((still_w, still_h), Image.LANCZOS)
    r = r.transpose(Image.FLIP_TOP_BOTTOM)
    k = zoom * sc
    big = r.resize((max(1, round(r.width * k)), max(1, round(r.height * k))), Image.LANCZOS)
    px = round(ox + (-(zoom - 1) * still_w / 2 - x0) * sc)
    py = round(oy + (-(zoom - 1) * still_h / 2 - y0) * sc)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    layer.paste(big, (px, py), big)
    edge = py + big.height
    rows = np.arange(H, dtype=np.float32)[:, None]
    d = np.clip((rows - contact) / max(1, ph), 0, None)
    below = (rows >= contact - 0.25 * ph).astype(np.float32)     # the product itself covers the rest
    blurs = [np.asarray(layer, np.float32) / 255]
    for rad in (max(1.0, ph * 0.01), max(2.0, ph * 0.03)):      # sharp at the contact, softer further away
        blurs.append(np.asarray(layer.filter(ImageFilter.GaussianBlur(rad)), np.float32) / 255)
    wnear = np.exp(-d / 0.08)
    wmid = np.clip(np.exp(-d / 0.25) - wnear, 0, 1)
    wfar = np.clip(1 - wnear - wmid, 0, 1)
    mix = blurs[0] * wnear[..., None] + blurs[1] * wmid[..., None] + blurs[2] * wfar[..., None]
    cut = np.clip((edge - rows) / max(1.0, 0.12 * ph), 0, 1)       # fade out before the rendered canvas ends
    strength = min(0.6, level * schlick(phi))
    alpha = mix[..., 3] * below * np.exp(-d / 0.45) * strength * cut
    rgb = mix[..., :3] / np.maximum(mix[..., 3:4], 1e-4)
    b = np.asarray(canvas, np.float32) / 255
    out = b * (1 - alpha[..., None]) + rgb * alpha[..., None]
    return (Image.fromarray(np.clip(out * 255 + 0.5, 0, 255).astype(np.uint8)),
            {"reflection": round(strength, 3), "fresnel": round(schlick(phi), 3)})


def demo_backgrounds(size=(1600, 1200)) -> list[tuple[str, Image.Image]]:
    """Three plain made-up scenes for trying placement offline: a wall and wooden table lit from the left, a pale
    stone counter lit from the right, and a soft studio sweep. Stand-ins for generated backgrounds."""
    W, H = size
    rng = np.random.default_rng(7)
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    out = []
    # 1 wall and wood
    img = np.zeros((H, W, 3), np.float32)
    line = int(H * 0.62)
    wall = np.array([226, 214, 196], np.float32) * (1.08 - 0.22 * xx[:line] / W)[:, :, None]
    img[:line] = wall
    grain = (np.sin(yy[line:] * 0.08 + np.sin(xx[line:] * 0.003) * 4 + np.sin(xx[line:] * 0.021) * 0.6) * 0.5 + 0.5)[:, :, None]
    wood = np.array([150, 104, 66], np.float32) * (0.9 + 0.12 * grain) * (1.08 - 0.25 * xx[line:] / W)[:, :, None]
    img[line:] = wood
    out.append(("Wall and wooden table", img))
    # 2 stone counter: soft cloudy marble from blurred noise, lit from the right
    img = np.zeros((H, W, 3), np.float32)
    line = int(H * 0.55)
    img[:line] = np.array([205, 210, 214], np.float32) * (0.86 + 0.2 * xx[:line] / W)[:, :, None]
    cloud = np.asarray(Image.fromarray((rng.random((H // 40, W // 40)) * 255).astype(np.uint8)).resize(
        (W, H - line), Image.BICUBIC).filter(ImageFilter.GaussianBlur(30)), np.float32) / 255
    stone = (226 + 22 * cloud)[:, :, None] * np.array([1.0, 0.99, 0.97], np.float32)
    img[line:] = stone * (0.88 + 0.16 * xx[line:] / W)[:, :, None]
    out.append(("Stone counter", img))
    # 3 studio sweep
    t = np.clip((yy - H * 0.35) / (H * 0.5), 0, 1)[:, :, None]
    r = np.sqrt(((xx - W / 2) / W) ** 2 + ((yy - H * 0.7) / H) ** 2)[:, :, None]
    img = (np.array([236, 230, 238], np.float32) * (1 - t) + np.array([246, 242, 240], np.float32) * t) * (1.02 - 0.3 * r)
    out.append(("Studio sweep", img))
    return [(name, Image.fromarray(np.clip(i + rng.normal(0, 1.2, i.shape), 0, 255).astype(np.uint8))) for name, i in out]


def _edges(bg: Image.Image) -> np.ndarray:
    """Per row (180 rows), how sharply brightness changes to the rows below, as the median across the frame, so a
    lamp or a plant on one side doesn't decide it."""
    g = np.asarray(bg.convert("L").resize((240, 180)).filter(ImageFilter.GaussianBlur(1.2)), dtype=np.float32)
    return np.median(np.abs(g[3:] - g[:-3]), axis=1)


def horizon(bg: Image.Image, below: float | None = None) -> float | None:
    """Where the back edge of the surface (table, counter, floor line) crosses the frame, as a fraction of its height,
    or None for a seamless backdrop. With `below` (where the product stands), the nearest clear edge above that
    point the strongest edge above it: in a real photo the strongest edge overall was the table's front edge, under the
    spot, and the nearest one above was a seam between planks (2026-12-11)."""
    score = _edges(bg)
    n = len(score)
    lo, hi = int(n * 0.12), int(n * 0.9)
    top = float(score[lo:hi].max())
    if top < 5:
        return None
    if below is not None:
        # only edges above the spot count (seams on the tabletop are weaker than its back edge)
        stop = min(hi, int(below * 180) - 2)
        if stop <= lo or score[lo:stop].max() < 5:
            return None
        return round((lo + int(np.argmax(score[lo:stop])) + 1.5) / 180, 3)
    i = lo + int(np.argmax(score[lo:hi]))
    return round((i + 1.5) / 180, 3)


def vanishing_horizon(bg: Image.Image) -> float | None:
    """The horizon from lines that recede into the picture (counter and table edges, floorboards): where they meet,
    as a fraction of the height (may be above the frame). None when too few receding lines are found, e.g. a table
    seen square-on."""
    import cv2
    g = np.asarray(bg.convert("L"))
    sc = 900 / max(g.shape)
    g = cv2.resize(g, (round(g.shape[1] * sc), round(g.shape[0] * sc)))
    h, w = g.shape
    e = cv2.Canny(cv2.GaussianBlur(g, (5, 5), 0), 30, 100)
    found = cv2.HoughLinesP(e, 1, np.pi / 360, 50, minLineLength=w * 0.08, maxLineGap=8)
    segs = []
    for x1, y1, x2, y2 in (found.reshape(-1, 4).astype(float) if found is not None else []):
        ang = abs(np.degrees(np.arctan2(y2 - y1, x2 - x1))) % 180
        if 8 < min(ang, 180 - ang) < 75:          # neither flat across nor upright: receding
            segs.append((x1, y1, x2, y2, np.hypot(x2 - x1, y2 - y1)))
    ys, wts = [], []
    for i in range(len(segs)):
        for j in range(i + 1, len(segs)):
            x1, y1, x2, y2, l1 = segs[i]
            x3, y3, x4, y4, l2 = segs[j]
            da = abs(np.degrees(np.arctan2(y2 - y1, x2 - x1) - np.arctan2(y4 - y3, x4 - x3))) % 180
            d = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
            if min(da, 180 - da) < 6 or abs(d) < 1e-6:
                continue
            py = ((x1 * y2 - y1 * x2) * (y3 - y4) - (y1 - y2) * (x3 * y4 - y3 * x4)) / d
            # where receding edges meet lies beyond both, above them; a meeting on a line is a corner (a table's
            # far edge, slightly tilted, met its side edges there and pulled the horizon down to the table)
            if -2 * h < py < min(y1, y2, y3, y4) - 0.02 * h:
                ys.append(py)
                wts.append(min(l1, l2))
    if len(ys) < 2:            # one counter's two receding edges (often found as a few pieces) are enough
        return None
    o = np.argsort(ys)
    cw = np.cumsum(np.array(wts)[o])
    return round(float(np.array(ys)[o][np.searchsorted(cw, cw[-1] / 2)] / h), 3)


VIEWS = [(78, "eye level"), (62, "a little above"), (45, "above"), (0, "high above")]
FOCAL = 1.37        # focal length in frame widths: a 50 mm lens on full frame, the usual product-shot framing


def camera_for(bg: Image.Image, foot: float = 0.75) -> dict:
    """How high the camera seems to stand where the product will be (`foot`, a fraction of the height), as the 3D
    viewer's angle from straight above (phi: 90 is eye level, 0 looks straight down).

    1. Lines receding into the picture meet on the horizon; the angle down from it to the product's spot, for a
       usual lens, is how far the camera looks down there. 2. Without such lines, the surface's back edge above the
       spot: the lower in the frame, the nearer to eye level. 3. A seamless backdrop gets "a little above", the
       usual packshot. A starting point, not a measurement: the person can still turn the model."""
    W, H = bg.size
    hv = vanishing_horizon(bg)
    if hv is not None and hv < foot:
        down = np.degrees(np.arctan((foot - hv) * H / (FOCAL * W)))
        phi, how, h = float(np.clip(90 - down, 20, 88)), "lines", hv
    else:
        h = horizon(bg, below=foot)
        if h is None:
            phi, how = 70.0, "backdrop"
        else:
            phi, how = float(np.clip(35 + (h - 0.15) * (82 - 35) / (0.62 - 0.15), 30, 84)), "edge"
    label = next(name for lim, name in VIEWS if phi >= lim)
    return {"horizon": h, "phi": round(phi), "view": label, "how": how}
