"""Reading a background's light, and the light map the 3D viewer renders the product with.

The person picks a background; this module says, in words, where its main light comes from ("Light from the left"),
and how strong and what colour it is, or that the picture shows no clear light direction (then the person chooses).
From that, a light map holding only that light (a soft window, achromatic) is served to the viewer as Radiance .hdr;
the viewer renders the saved angle with it, and app/relight.py mixes that render with today's studio render.
Free, offline: everything is computed here from the picture.

Viewer convention (measured independently three times in the vendored <model-viewer> 4.1.0 with calibration renders):
a light at scene azimuth `az` (0 = from the camera, +90 = from the picture's right, 180 = from behind the product,
-90 = from the left) and elevation `el`, with the camera at orbit theta, sits at u = (0.75 - (az + theta)/360) mod 1,
v = 0.5 - el/180 of the equirectangular map (row 0 = straight up).

The thresholds were tuned on two generated photos and about fifteen synthetic or demo scenes: a reading is shown in
words and nothing happens without a click, so a wrong reading costs a click, not a picture.
"""
import math
import re
from functools import lru_cache

import numpy as np
from PIL import Image, ImageFilter

CLEAR = 0.40            # unclear readings measured <= 0.33, clear ones >= 0.61
KEY_DEG = 28.0          # the key light's angular radius: a soft window
MAP_W, MAP_H = 512, 256

OPTIONS = [             # value, label, azimuth, elevation (None for the stock studio: no key light)
    ("auto", "Auto (as read)", None, None),
    ("front-left", "Front left", -60, 35),
    ("front-right", "Front right", 60, 35),
    ("left", "From the left", -90, 30),
    ("right", "From the right", 90, 30),
    ("above", "From above", 0, 70),
    ("behind-left", "Behind left", -150, 35),
    ("behind-right", "Behind right", 150, 35),
    ("studio", "Studio light (as saved)", None, None),
]
CHOICES = {v for v, *_ in OPTIONS}
CONTRAST = ("soft", "natural", "strong")
PRESET_RATIO = 2.4


def to_lin(x):
    x = np.asarray(x, np.float32)
    return np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)


def luma(rgb):
    return rgb[..., 0] * 0.2126 + rgb[..., 1] * 0.7152 + rgb[..., 2] * 0.0722


def _unit(c):
    c = np.asarray(c, np.float64)
    return c / max(1e-4, float(luma(c)))


def estimate(bg: Image.Image, foot=(0.5, 0.75), horizon: float | None = None) -> dict:
    """Where the scene's main light comes from, how strong it is against the room's light, its colour, and how sure
    the reading is. `foot` is where the product stands (fractions); `horizon` the surface's back edge if known.

    Evidence: 1. light sources, the brightest near-clipped areas above the product's foot (windows, lamps; bright
    pixels on the surface in front are white stone or glare); 2. the falloff across the surface the product stands on;
    3. which half of the upper frame is brighter; 4. sources straight behind the product (backlight); 5. a much
    brighter top band (overhead light)."""
    W0, H0 = bg.size
    w, h = 160, max(60, round(160 * H0 / W0))
    s = np.asarray(bg.convert("RGB").resize((w, h), Image.BILINEAR), np.float32) / 255
    lin = to_lin(s)
    L = luma(lin)
    sl = luma(s)
    xs = (np.arange(w) + 0.5) / w * 2 - 1
    ys = (np.arange(h) + 0.5) / h
    X, Y = np.meshgrid(xs, ys)
    fx, fy = foot
    hz = horizon if horizon is not None else max(0.15, fy - 0.25)

    thr = max(0.86, float(np.quantile(sl, 0.985)) - 0.03)
    med = float(np.median(L))
    src = (sl >= thr) & (L > 1.15 * med + 0.02) & (Y < fy)
    wgt = np.where(src, (sl - 0.85) * 10, 0) ** 2
    mass = float(wgt.sum())
    area = float(src.mean())
    if mass > 0:
        sx = float((wgt * X).sum() / mass)
        sy = float((wgt * Y).sum() / mass)
        centre = float((wgt * ((np.abs(X - (fx * 2 - 1)) < 0.35) & (Y < fy - 0.15))).sum() / mass)
    else:
        sx, sy, centre = 0.0, 0.5, 0.0

    r0, r1 = int(np.clip(hz, 0.05, 0.9) * h), int(np.clip(fy + 0.08, 0.1, 1.0) * h)
    if r1 - r0 < 4:
        r0, r1 = int(h * 0.5), h
    band = np.where(src[r0:r1], np.nan, L[r0:r1])
    with np.errstate(all="ignore"):
        cols = np.nanmedian(band, axis=0) if np.isfinite(band).any() else np.full(w, np.nan)
    cut = (np.abs(xs) < 0.85) & np.isfinite(cols)
    if cut.sum() > 10:
        slope, icpt = np.polyfit(xs[cut], cols[cut], 1)
        g = float(slope / max(1e-3, icpt))
        q = float(max(1e-3, icpt + abs(slope) * 0.7) / max(1e-3, icpt - abs(slope) * 0.7))
    else:
        g, q = 0.0, 1.0

    top = float(np.median(L[: max(2, int(h * 0.2))]))
    mid = float(np.median(L[r0:r1])) if r1 > r0 else top
    vert = float(np.clip((top - mid) / max(0.02, top + mid), -1, 1))

    upper = L[: max(2, int(h * min(0.6, fy)))]
    ul, ur = float(upper[:, : w // 3].mean()), float(upper[:, -(w // 3):].mean())
    up_side = float(np.clip((ur - ul) / max(0.02, (ur + ul) / 2) * 1.5, -1, 1))

    src_side = float(np.clip(sx * 1.6, -1, 1)) * min(1.0, area / 0.01)
    grad_side = float(np.clip(g * 2.5, -1, 1))
    side = float(np.clip(0.45 * src_side + 0.35 * grad_side + 0.2 * up_side, -1, 1))
    if src_side and grad_side and np.sign(src_side) != np.sign(grad_side):
        side *= 0.5                                    # the two disagree: a weaker reading
    back = float(np.clip(centre * min(1.0, area / 0.01) * 1.2, 0, 1))
    az = math.degrees(math.atan2(side, 0.35 * (1 - abs(side)) - 0.9 * back))
    el = 32.0
    if mass > 0:
        el = float(np.clip(18 + 55 * (hz - sy) / max(0.2, hz), 20, 65))
    if vert > 0.25 and abs(side) < 0.35:
        el = max(el, 60.0)
    conf = float(np.clip(max(abs(side), back, max(0.0, vert - 0.15) * 2) * min(1.0, (q - 1) / 0.25 + area / 0.01), 0, 1))
    lit_level = float(np.quantile(L[~src], 0.98)) if (~src).sum() > 50 else float(L.max())
    fill_level = float(L.mean()) / max(1e-3, lit_level)
    ratio = float(np.clip(0.5 / max(0.15, fill_level) + 0.5 * min(q, 4.0), 1.4, 5.0))

    # colours: the key = the brightest pixels that aren't clipped, pulled half way to white (a warm wall in the light
    # looks like warm light); more so when the frame has clipped areas (a clipped window is white daylight). The fill
    # = the whole frame's mean colour (light bounced off the room), mostly white.
    s8 = s * 255
    ok = (s8.max(-1) < 250) & (L >= np.quantile(L, 0.90))
    key = _unit(lin[ok].mean(0)) if ok.sum() > 20 else np.ones(3)
    if float((s8.max(-1) >= 250).mean()) > 0.01:
        key = 0.5 * key + 0.5
    key = _unit(0.5 * key + 0.5)
    fill = _unit(0.6 * _unit(lin.reshape(-1, 3).mean(0)) + 0.4)
    return {"azimuth": round(az, 1), "elevation": round(el, 1), "ratio": round(ratio, 2), "confidence": round(conf, 2),
            "clear": conf >= CLEAR, "key": [round(float(v), 3) for v in key], "fill": [round(float(v), 3) for v in fill],
            "evidence": {"source_side": round(src_side, 2), "falloff_side": round(grad_side, 2), "back": round(back, 2),
                         "top": round(vert, 2), "upper_side": round(up_side, 2), "fill": round(fill_level, 2),
                         "source_area": round(area, 4), "lit_far_ratio": round(q, 2)}}


def describe(est: dict) -> str:
    """The reading in words: "Light from the left", "Light from behind", "Light from above, a little from the right"."""
    if not est["clear"]:
        return "No clear light direction"
    a, e = math.radians(est["azimuth"]), est["elevation"]
    sx, fz = math.sin(a), math.cos(a)
    side = "the left" if sx < -0.4 else "the right" if sx > 0.4 else ""
    depth = "behind" if fz < -0.5 else "the front" if fz > 0.5 else ""
    if e >= 58:
        return "Light from above" + (f", a little from {side}" if side else ", a little from behind" if depth == "behind" else "")
    return "Light from " + (" and ".join(x for x in (side, depth) if x) or "the front")


def q5(v: float) -> int:
    return int(round(v / 5.0) * 5)


def render_light(est: dict | None, choice: str, contrast: str = "natural"):
    """(azimuth, elevation, ratio) the light is rendered with, or None for the stock studio. Auto only works on a clear
    reading; side light is held within 60 degrees of the camera and backlight at 150 (a light exactly beside or behind
    leaves the side the camera sees dark); presets give the exact sides."""
    if choice not in CHOICES or contrast not in CONTRAST:
        raise ValueError("Unknown light or contrast setting.")
    if choice == "studio":
        return None
    if choice == "auto":
        if not est or not est["clear"]:
            raise ValueError("No clear light direction in this picture: choose where the light comes from.")
        az = est["azimuth"]
        az = math.copysign(min(abs(az), 60), az) if abs(az) <= 120 else math.copysign(150, az if az else 1)
        el, r_est = est["elevation"], est["ratio"]
    else:
        _, _, az, el = next(o for o in OPTIONS if o[0] == choice)
        r_est = PRESET_RATIO
    nat = float(np.clip(1 + 0.6 * (r_est - 1), 1.6, 3.0))
    r = {"natural": nat, "soft": 1 + 0.5 * (nat - 1), "strong": float(np.clip(1 + 1.6 * (nat - 1), 1.6, 5.0))}[contrast]
    return q5(az), q5(el), round(r, 3)


def _dirs(w=MAP_W, h=MAP_H):
    u = (np.arange(w) + 0.5) / w
    v = (np.arange(h) + 0.5) / h
    lon, lat = np.meshgrid((u - 0.5) * 2 * np.pi, (0.5 - v) * np.pi)
    d = np.stack([np.cos(lat) * np.cos(lon), np.sin(lat), np.cos(lat) * np.sin(lon)], -1)
    dw = (2 * np.pi / w) * (np.pi / h) * np.cos(lat)
    return d, dw


def light_dir(az: float, el: float, theta: float = 0.0) -> np.ndarray:
    b, e = math.radians(az + theta), math.radians(el)
    return np.array([math.cos(e) * math.sin(b), math.sin(e), math.cos(e) * math.cos(b)])


def light_map(az: float, el: float, theta: float = 0.0, w: int = MAP_W, h: int = MAP_H) -> np.ndarray:
    """Linear radiance (h, w, 3), the same in every channel: a soft round window only, scaled so a surface facing it
    receives what a uniform white studio would give (irradiance pi)."""
    d, dw = _dirs(w, h)
    L = light_dir(az, el, theta)
    rad = np.exp(-(np.arccos(np.clip(d @ L, -1, 1)) / math.radians(KEY_DEG)) ** 2)
    rad *= math.pi / float((rad * np.clip(d @ L, 0, None) * dw).sum())
    return np.repeat(rad[..., None], 3, -1).astype(np.float32)


def hdr_bytes(rad: np.ndarray) -> bytes:
    """Radiance RGBE with flat scanlines (what the viewer's .hdr loader reads)."""
    rad = np.maximum(rad, 0).astype(np.float64)
    m = rad.max(-1)
    e = np.where(m > 1e-32, np.floor(np.log2(np.maximum(m, 1e-32))) + 1, 0)
    sc = np.where(m > 1e-32, 256.0 / np.exp2(e), 0)
    rgb = np.clip(np.floor(rad * sc[..., None]), 0, 255).astype(np.uint8)
    ex = np.where(m > 1e-32, e + 128, 0).astype(np.uint8)
    px = np.concatenate([rgb, ex[..., None]], -1)
    bad = (px[:, 0, 0] == 2) & (px[:, 0, 1] == 2)      # a scanline starting 2,2 would be read as run-length encoded
    px[bad, 0, 0] = 3
    h, w = rad.shape[:2]
    return b"#?RADIANCE\nFORMAT=32-bit_rle_rgbe\n\n" + f"-Y {h} +X {w}\n".encode() + px.tobytes()


@lru_cache(64)
def light_hdr(az: int, el: int, theta: int) -> bytes:
    return hdr_bytes(light_map(az, el, theta))


GLOSS_WORDS = re.compile(r"\b(marble|granite|quartz|glass|lacquer(?:ed)?|polished|glossy|gloss|acrylic|epoxy|mirror|"
                         r"chrome|wet|tiled?|porcelain)\b", re.I)


def gloss_from_pixels(bg: Image.Image, foot=(0.5, 0.75), horizon: float | None = None) -> float:
    """0..1: how polished the surface the product stands on looks. Polished stone, lacquer and glass show sheen:
    smooth, near-white, colourless patches clearly brighter than the surface around them; wood, fabric and an even
    sweep have none. Only ever a suggestion."""
    W0, H0 = bg.size
    w, h = 200, max(60, round(200 * H0 / W0))
    s = np.asarray(bg.convert("RGB").resize((w, h), Image.BILINEAR), np.float32) / 255
    fx, fy = foot
    hz = horizon if horizon is not None else max(0.1, fy - 0.3)
    r0, r1 = int(np.clip(max(hz, fy - 0.15) + 0.01, 0, 1) * h), int(np.clip(fy + 0.25, 0, 1) * h)
    c0, c1 = int(0.08 * w), int(0.92 * w)
    band = s[r0:max(r0 + 2, r1), c0:max(c0 + 2, c1)]
    sl = luma(band)
    sat = band.max(-1) - band.min(-1)
    med = float(np.median(sl))
    g = np.asarray(Image.fromarray((sl * 255).astype(np.uint8)).filter(ImageFilter.FIND_EDGES), np.float32) / 255
    sheen = (sl > max(0.9, med * 1.1)) & (sat < 0.08) & (g < 0.04)
    spread = float(np.quantile(sl, 0.98) - np.quantile(sl, 0.5))
    return float(np.clip(sheen.mean() / 0.04, 0, 1) * np.clip(spread / 0.12, 0, 1))


def hints(bg: Image.Image, foot=(0.5, 0.75), horizon: float | None = None, prompt: str | None = None) -> dict:
    """Suggestions, never decisions: whether a reflection fits (a polished surface), and a light side the background's
    description names (used to preselect a choice when the picture itself is unclear)."""
    gloss = {"suggest": False, "why": ""}
    m = GLOSS_WORDS.search(prompt or "")
    if m:
        gloss = {"suggest": True, "why": f"{m.group(1).lower()} in the description"}
    elif gloss_from_pixels(bg, foot, horizon) >= 0.5:
        gloss = {"suggest": True, "why": "the surface looks polished"}
    word = None
    p = (prompt or "").lower()
    if re.search(r"\bfrom the left\b", p):
        word = "left"
    elif re.search(r"\bfrom the right\b", p):
        word = "right"
    elif re.search(r"\b(backlit|from behind)\b", p):
        word = "behind"
    elif re.search(r"\b(overhead|from above)\b", p):
        word = "above"
    return {"gloss": gloss, "light_word": word}
