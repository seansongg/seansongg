"""Put a see-through product picture (a rendered 3D angle) into a background, on this computer.

The product's pixels are never redrawn: only scaled, given shadows on the surface it stands on, and (if asked) a
light tint toward the scene's colour of light. So the shape is exactly the 3D file's, every time; only the
background was ever generated. Free.
"""
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

LIGHT = {"off": 0.0, "subtle": 0.18}
SHADOWS = ("auto", "left", "right", "back", "none")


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
          shadow: str = "auto", light: str = "subtle", width: int | None = None) -> tuple[Image.Image, dict]:
    """The product with its foot at (x, y) of the frame (fractions), `height` of the frame tall.

    Returns the picture and what was done (box, light side, tint), so a check or a person can see it."""
    if shadow not in SHADOWS or light not in LIGHT:
        raise ValueError("Unknown shadow or light setting.")
    bg = bg.convert("RGB")
    if width and width < bg.width:
        bg = bg.resize((width, round(bg.height * width / bg.width)), Image.LANCZOS)
    W, H = bg.size
    p = product.convert("RGBA")
    a = np.asarray(p)[:, :, 3]
    ys, xs = np.where(a > 8)
    if not len(ys):
        raise ValueError("The product picture is empty: save the angle again.")
    p = p.crop((xs.min(), ys.min(), xs.max() + 1, ys.max() + 1))
    sc = max(0.02, min(0.95, height)) * H / p.height
    p = p.resize((max(1, round(p.width * sc)), max(1, round(p.height * sc))), Image.LANCZOS)
    pa = np.asarray(p)[:, :, 3]
    bottom, fl, fr = _base(pa)
    ox = round(x * W - (fl + fr) / 2)
    oy = round(y * H - bottom)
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
                                      ox + fr + foot_w * 0.12 + shift, oy + bottom + hgt * 0.6], fill=105)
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
                    "size": [W, H]}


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


def horizon(bg: Image.Image) -> float | None:
    """Where the back edge of the surface (table, counter, floor line) crosses the frame, as a fraction of its height,
    or None for a seamless backdrop. The strongest straight change in brightness from one row to the next, taken as
    the median across the frame so a lamp or a plant on one side doesn't decide it."""
    g = np.asarray(bg.convert("L").resize((240, 180)).filter(ImageFilter.GaussianBlur(1.2)), dtype=np.float32)
    d = np.abs(g[3:] - g[:-3])                       # change over three rows, per column
    score = np.median(d, axis=1)
    lo, hi = int(len(score) * 0.12), int(len(score) * 0.9)
    i = lo + int(np.argmax(score[lo:hi]))
    if score[i] < 5:
        return None
    return round((i + 1.5) / g.shape[0], 3)


VIEWS = [(78, "eye level"), (62, "a little above"), (45, "above"), (0, "high above")]


def camera_for(bg: Image.Image) -> dict:
    """How high the camera seems to stand in a background, as the 3D viewer's angle from straight above (phi: 90 is
    eye level, 0 looks straight down). Product scenes are framed with the surface's back edge lower in the frame the
    nearer to eye level the camera is; this maps that edge's height to an angle. A seamless backdrop gets "a little
    above", the usual packshot. A rule of thumb to start from, not a measurement: the person can still turn it."""
    h = horizon(bg)
    if h is None:
        phi = 70.0
    else:
        phi = float(np.clip(35 + (h - 0.15) * (82 - 35) / (0.62 - 0.15), 30, 84))
    label = next(name for lim, name in VIEWS if phi >= lim)
    return {"horizon": h, "phi": round(phi), "view": label}
