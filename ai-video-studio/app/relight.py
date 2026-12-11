"""Relighting a saved 3D angle to match a background, from two renders of the same camera: TODAY (the viewer's stock
studio light, exactly the saved still) and KEY (the scene's window light alone, app/scenelight.py's light map).

Rendering is linear in light, so after undoing the viewer's tone map (Khronos PBR Neutral, its default) the two are
mixed: out = TM(e * (alpha * KEY + TODAY)). TODAY is the fill. alpha sets the contrast (where the window hits fully it
adds ratio - 1 times today's light); e is solved so the product's average brightness stays as today's (the mug read
darker than the scene, 2026-12-11). Guards: no more diffuse highlights pushed to white than today has; the far side
keeps at least half of today's shadow detail (the contrast is softened until it does); with the scene's colour of
light, the product's hue moves at most 7 degrees. The shape is the renders' own (both alphas are checked equal), and
"Studio light" returns today's pixels untouched.
"""
from functools import lru_cache

import numpy as np
from PIL import Image

Y = np.array([0.2126, 0.7152, 0.0722])
C_TODAY = 1.3           # the stock studio with the viewer's own x1.3 gives ~1.3x a uniform white studio (measured)
HUE_BUDGET = 7.0        # degrees of OKLab hue the scene's colour of light may move the product by
_S, _D = 0.8 - 0.04, 0.15          # NeutralToneMapping: start of highlight compression, desaturation


def to_lin(a):
    a = np.asarray(a, np.float64) / 255.0
    return np.where(a <= 0.04045, a / 12.92, ((a + 0.055) / 1.055) ** 2.4)


def to_srgb(l):
    l = np.clip(l, 0, 1)
    return np.where(l <= 0.0031308, 12.92 * l, 1.055 * np.power(l, 1 / 2.4) - 0.055) * 255


def neutral(c):
    """three.js / model-viewer NeutralToneMapping."""
    c = np.asarray(c, np.float64)
    x = c.min(-1, keepdims=True)
    c = c - np.where(x < 0.08, x - 6.25 * x * x, 0.04)
    peak = c.max(-1, keepdims=True)
    d = 1 - _S
    newp = 1 - d * d / (peak + d - _S)
    g = 1 - 1 / (_D * (peak - newp) + 1)
    comp = c * (newp / np.maximum(peak, 1e-9)) * (1 - g) + newp * g
    return np.where(peak < _S, c, comp)


def neutral_inv(o):
    """The inverse of neutral() for outputs below 1."""
    o = np.asarray(o, np.float64)
    hi = (o.max(-1, keepdims=True) >= _S)[..., 0]
    c = o.copy()
    if hi.any():
        oh = o[hi]
        newp = np.minimum(oh.max(-1, keepdims=True), 1 - 1e-6)
        d = 1 - _S
        peak = d * d / (1 - newp) - d + _S
        g = 1 - 1 / (_D * (peak - newp) + 1)
        c[hi] = (oh - newp * g) / np.maximum(1 - g, 1e-9) * (peak / newp)
    xo = c.min(-1, keepdims=True)
    x = np.where(xo < 0.04, np.sqrt(np.maximum(xo, 0) / 6.25), xo + 0.04)
    return c + (x - xo)


def exposure(im: Image.Image, g: float) -> Image.Image:
    """The render as if the viewer's exposure had been g times higher."""
    a = np.asarray(im.convert("RGBA"), np.float64)
    out = a.copy()
    out[..., :3] = to_srgb(neutral(neutral_inv(to_lin(a[..., :3])) * g))
    return Image.fromarray(np.clip(out + 0.5, 0, 255).astype(np.uint8), "RGBA")


def oklab(lin):
    lin = np.asarray(lin, np.float64)
    m1 = np.array([[0.4122214708, 0.5363325363, 0.0514459929], [0.2119034982, 0.6806995451, 0.1073969566],
                   [0.0883024619, 0.2817188376, 0.6299787005]])
    m2 = np.array([[0.2104542553, 0.7936177850, -0.0040720468], [1.9779984951, -2.4285922050, 0.4505937099],
                   [0.0259040371, 0.7827717662, -0.8086757660]])
    return np.cbrt(np.maximum(lin @ m1.T, 0)) @ m2.T


def _hue_chroma(lin):
    lab = oklab(lin)
    return np.degrees(np.arctan2(lab[..., 2], lab[..., 1])), np.hypot(lab[..., 1], lab[..., 2])


def hue_shift(a_lin, b_lin) -> float:
    """Median OKLab hue difference (degrees) over pixels with some colour."""
    ha, ca = _hue_chroma(a_lin)
    hb, _ = _hue_chroma(b_lin)
    m = ca > 0.02
    if not m.any():
        return 0.0
    d = np.abs((ha - hb + 180) % 360 - 180)
    return float(np.median(d[m]))


def _lin(im: Image.Image):
    a = np.asarray(im.convert("RGBA"), np.float64)
    return neutral_inv(to_lin(a[..., :3])), a[..., 3]


def _stats(tm, mask=None):
    m = slice(None) if mask is None else mask
    y = tm[m] @ Y
    if not len(y):
        return 0.0, 0.0, 0.0
    return float(y.mean()), float(np.percentile(y, 5)), float((tm[m].max(-1) > 0.985).mean())


def _unit(c):
    c = np.asarray(c, np.float64)
    return c / max(1e-4, float(c @ Y))


def _bisect(ok, lo=0.02, hi=16.0):
    """The largest e in [lo, hi] for which ok(e) holds (ok holds for small e)."""
    for _ in range(22):
        e = (lo * hi) ** 0.5
        lo, hi = (e, hi) if ok(e) else (lo, e)
    return lo


def relight(today: Image.Image, key: Image.Image, ratio: float, colour: str = "off", est: dict | None = None,
            stops: float = 0.0):
    """The relit product (RGBA, today's alpha), the parameters to apply the same light to the mirror renders, and info
    (exposure, contrast used, notes, how it compares with today)."""
    if colour not in ("off", "subtle"):
        raise ValueError("Unknown colour setting.")
    K, a = _lin(key)
    T, _ = _lin(today)
    m = a > 250
    idx = np.flatnonzero(m.ravel())
    if not len(idx):
        raise ValueError("The render has no solid product pixels.")
    idx = idx[:: max(1, len(idx) // 30000)]
    Ks, Ts = K.reshape(-1, 3)[idx], T.reshape(-1, 3)[idx]
    tmT = neutral(Ts)
    t_mean, t_p05, t_hi = _stats(tmT)
    notes = []

    kc = fc = np.ones(3)
    if colour == "subtle" and est:
        kc = _unit(1 + 0.5 * (np.asarray(est.get("key", [1, 1, 1])) - 1))
        fc = _unit(1 + 0.5 * (np.asarray(est.get("fill", [1, 1, 1])) - 1))

    def solve(r, kc, fc):
        alpha = (r - 1) * C_TODAY            # a constant, never scaled by how bright the key render is (chrome)
        f = lambda e: neutral(e * (alpha * Ks * kc + fc * Ts))
        e_mean = _bisect(lambda e: _stats(f(e))[0] <= t_mean)
        # a highlight that is the window's own reflection may be white, as on real chrome; diffuse areas may not
        spec = (alpha * Ks @ Y) > 2 * r * np.maximum(Ts @ Y, 1e-6)
        e_hi = _bisect(lambda e: _stats(f(e), ~spec)[2] <= max(t_hi, 0.005)) if (~spec).any() else 16.0
        return alpha, f, e_mean, e_hi

    r = float(ratio)
    for _ in range(10):
        alpha, f, e_mean, e_hi = solve(r, kc, fc)
        e = min(e_mean, e_hi)
        if _stats(f(e))[1] < 0.5 * t_p05 and r > 1.05:
            r = 1 + 0.75 * (r - 1)             # soften the contrast until the far side keeps its detail
            continue
        break
    if r < ratio - 1e-6:
        notes.append("contrast softened to keep shadow detail")
    if e_hi < e_mean:
        notes.append("held back so highlights don't turn white")

    hue = 0.0
    if colour == "subtle":
        white = neutral(e * (alpha * Ks + Ts))
        for _ in range(5):
            hue = hue_shift(f(e), white)
            if hue <= HUE_BUDGET:
                break
            kc, fc = _unit(1 + 0.5 * (kc - 1)), _unit(1 + 0.5 * (fc - 1))
            alpha, f, e_mean, e_hi = solve(r, kc, fc)
            e = min(e_mean, e_hi)
        hue = hue_shift(f(e), white)

    e *= 2 ** float(stops)
    params = {"alpha": alpha, "e": e, "kc": [float(v) for v in kc], "fc": [float(v) for v in fc], "ratio": r}
    out = apply(today, key, params)
    tm = neutral(e * (alpha * K[m] * kc + fc * T[m]))
    mean, p05, hi_frac = _stats(tm)
    tmt_full = neutral(T[m])
    tm_mean, tm_p05, _ = _stats(tmt_full)
    info = {"ratio": round(r, 2), "exposure": round(e, 3), "notes": notes, "hue_deg": round(hue, 2),
            "mean_vs_today": round(mean / max(1e-6, tm_mean), 3), "p05_vs_today": round(p05 / max(1e-6, tm_p05), 3),
            "white_px": round(100 * hi_frac, 2)}
    return out, params, info


def apply(today: Image.Image, key: Image.Image, params: dict) -> Image.Image:
    """The same light on another pair of renders (the mirror renders for the reflection), with no solve."""
    K, a = _lin(key)
    T, _ = _lin(today)
    lin = params["e"] * (params["alpha"] * K * np.asarray(params["kc"]) + np.asarray(params["fc"]) * T)
    o = np.concatenate([to_srgb(neutral(lin)), a[..., None]], -1)
    return Image.fromarray(np.clip(o + 0.5, 0, 255).astype(np.uint8), "RGBA")


def check(today: Image.Image, relit: Image.Image, az: float | None = None) -> dict:
    """Numbers saying whether the relit product agrees with the light: lean (brighter on the right is +), how many
    stops the lit third is above the far third, brightness and shadow detail against today, white pixels, hue and
    chroma movement, and pixels whose shape changed (must be 0)."""
    t = np.asarray(today.convert("RGBA"), np.float64)
    o = np.asarray(relit.convert("RGBA"), np.float64)
    m = o[..., 3] > 250
    if not m.any():
        return {}
    lo, lt = to_lin(o[..., :3]), to_lin(t[..., :3])
    yo, yt = lo @ Y, lt @ Y
    xs = np.where(m.any(0))[0]
    x0, x1 = xs.min(), xs.max() + 1
    wd = x1 - x0
    cols = np.arange(o.shape[1])
    left = m & (cols < x0 + 0.4 * wd)[None, :]
    right = m & (cols >= x1 - 0.4 * wd)[None, :]
    mean = float(yo[m].mean())
    lean = (float(yo[right].mean()) - float(yo[left].mean())) / max(1e-6, mean) if left.any() and right.any() else 0.0
    third = wd / 3
    lt_mask = m & (cols < x0 + third)[None, :]
    rt_mask = m & (cols >= x1 - third)[None, :]
    a, b = (rt_mask, lt_mask) if (az is not None and np.sin(np.radians(az)) > 0) or (az is None and lean > 0) else (lt_mask, rt_mask)
    lit_far = float(np.log2(max(1e-6, float(yo[a].mean())) / max(1e-6, float(yo[b].mean())))) if a.any() and b.any() else 0.0
    _, ct = _hue_chroma(lt[m])
    _, co = _hue_chroma(lo[m])
    sel = ct > 0.02
    return {"lean": round(lean, 3), "lit_far_stops": round(lit_far, 2),
            "mean_vs_today": round(mean / max(1e-6, float(yt[m].mean())), 3),
            "p05_vs_today": round(float(np.percentile(yo[m], 5)) / max(1e-6, float(np.percentile(yt[m], 5))), 3),
            "white_px": round(100 * float((o[..., :3][m].max(-1) >= 254).mean()), 2),
            "hue_deg": round(hue_shift(lo[m], lt[m]), 2),
            "chroma_ratio": round(float(np.median(co[sel] / np.maximum(ct[sel], 1e-6))), 3) if sel.any() else 1.0,
            "shape_px": int((np.abs(t[..., 3] - o[..., 3]) > 16).sum())}


def shape_changed(a: Image.Image, b: Image.Image) -> int:
    """Pixels whose coverage differs between two renders of the same camera (they must line up exactly)."""
    x = np.asarray(a.convert("RGBA"))[..., 3].astype(int)
    y = np.asarray(b.convert("RGBA"))[..., 3].astype(int)
    return int((np.abs(x - y) > 16).sum()) if x.shape == y.shape else -1


@lru_cache(16)
def cached(today_path: str, key_path: str, ratio: float, colour: str, est_key: tuple, est_fill: tuple, stops: float):
    est = {"key": list(est_key), "fill": list(est_fill)}
    with Image.open(today_path) as t, Image.open(key_path) as k:
        return relight(t.copy(), k.copy(), ratio, colour, est, stops)
