"""Matching a placed 3D product to the background's light: reading the light, the light map the viewer renders with,
relighting from two renders, the reflection and the shadow. Synthetic renders and backgrounds only (no WebGL, no photos).

The placed mug looked pasted on (2026-12-11): flat front light in a scene lit by a window, darker than the scene, and
no reflection on polished marble."""
import io
import json
import math
import re
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from app import model3d, place, relight, scenelight

Y = np.array([0.2126, 0.7152, 0.0722])


def _render(lin_rgb, alpha):
    """A fake viewer render: linear light -> the viewer's tone map -> 8-bit RGBA."""
    o = relight.to_srgb(relight.neutral(lin_rgb))
    return Image.fromarray(np.clip(np.concatenate([o, alpha[..., None]], -1) + 0.5, 0, 255).astype(np.uint8), "RGBA")


def _cylinder(albedo, light, size=160):
    """A product-like upright cylinder seen from the front, lit by light(nx) (nx: -1 left edge .. 1 right edge)."""
    yy, xx = np.mgrid[0:size, 0:size]
    nx = (xx - size / 2) / (size * 0.4)
    alpha = ((np.abs(nx) < 1) & (yy > 10) & (yy < size - 10)).astype(np.float64) * 255
    irr = light(np.clip(nx, -1, 1))
    return np.asarray(albedo)[None, None, :] * irr[..., None], alpha


def _png(im):
    b = io.BytesIO()
    im.save(b, "PNG")
    return b.getvalue()


def _scene(kind, W=1200, H=900):
    """Wall and table, the light from a chosen place."""
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    X = xx / W
    line = int(H * 0.55)
    img = np.zeros((H, W, 3), np.float32)
    wall = np.array([200, 192, 180], np.float32)
    top = np.array([150, 104, 66], np.float32) * 1.4
    if kind in ("left", "right"):
        g = (1.15 - 0.55 * X) if kind == "left" else (0.6 + 0.55 * X)
        img[:line] = wall * g[:line, :, None] * 0.9
        img[line:] = top * g[line:, :, None]
        im = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8))
        x0, x1 = (0, int(W * 0.12)) if kind == "left" else (int(W * 0.88), W)
        ImageDraw.Draw(im).rectangle([x0, int(H * 0.05), x1, int(H * 0.5)], fill=(253, 253, 250))
    elif kind == "overhead":
        v = 1.25 - 0.6 * yy / H
        img[:line] = wall * v[:line, :, None] * 0.8
        img[line:] = top * (0.8 + 0.2 * (1 - np.abs(X[line:] - 0.5)))[:, :, None]
        im = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8))
        ImageDraw.Draw(im).rectangle([int(W * 0.3), 0, int(W * 0.7), int(H * 0.06)], fill=(255, 255, 252))
    elif kind == "back":
        img[:line] = wall * 0.55
        img[line:] = top * (0.45 + 0.35 * (1 - (yy[line:] - line) / (H - line)))[:, :, None]
        im = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8))
        ImageDraw.Draw(im).rectangle([int(W * 0.35), int(H * 0.08), int(W * 0.65), int(H * 0.5)], fill=(254, 254, 252))
    elif kind == "flat":
        im = Image.fromarray(np.full((H, W, 3), [228, 226, 224], np.uint8))
    elif kind == "trap":
        # a window off-frame on the left: the far wall facing it is brighter on the right, the table darker to the right,
        # and no light source in the picture: no reading to trust
        img[:line] = np.array([200, 190, 175], np.float32) * (0.75 + 0.3 * X[:line])[:, :, None]
        img[line:] = np.array([170, 120, 80], np.float32) * (1.05 - 0.15 * X[line:])[:, :, None]
        im = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8))
    elif kind == "white_counter":
        img[:line] = 150
        img[line:] = [250, 250, 248]
        im = Image.fromarray(img.astype(np.uint8))
    else:
        raise ValueError(kind)
    a = np.asarray(im, np.float32) + np.random.default_rng(1).normal(0, 1.5, (H, W, 3))
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(1))


def _read(kind, foot=(0.5, 0.75)):
    bg = _scene(kind)
    return scenelight.estimate(bg, foot, place.horizon(bg, below=foot[1]))


# ---------------------------------------------------------------- the viewer's tone map

def test_the_viewers_tone_map_is_undone_exactly():
    rng = np.random.default_rng(0)
    c = rng.random((5000, 3)) * rng.choice([0.03, 0.3, 1.0, 2.5], (5000, 1))
    o = relight.neutral(c)
    keep = o.max(-1) < 0.999
    assert np.abs(relight.neutral_inv(o)[keep] - c[keep]).max() < 1e-6


def test_a_server_brightness_change_equals_the_viewers_exposure():
    """A plain gain on the picture is wrong for dark colours (the tone map's toe): a server change must equal rendering
    again with the exposure raised."""
    lin, a = _cylinder((0.02, 0.05, 0.08), lambda nx: 0.6 + 0.3 * nx)
    got = np.asarray(relight.exposure(_render(lin, a), 2.0), float)
    want = np.asarray(_render(lin * 2.0, a), float)
    m = a > 250
    assert np.abs(got - want)[m].max() <= 2
    lin8 = relight.to_lin(np.asarray(_render(lin, a), float)[..., :3]) * 2.0          # a plain gain, for comparison
    naive = relight.to_srgb(lin8)
    assert np.abs(naive - want[..., :3])[m].max() > 4


# ---------------------------------------------------------------- relighting from two renders

def test_without_a_key_light_the_relit_product_is_todays_render():
    lin, a = _cylinder((0.6, 0.02, 0.03), lambda nx: 1.0 + 0.1 * nx)
    today = _render(lin, a)
    out, _, _ = relight.relight(today, _render(np.zeros_like(lin), a), 1.0)
    assert np.abs(np.asarray(out, float) - np.asarray(today, float))[a > 250].max() <= 1


def test_the_key_light_brightens_its_side_and_the_average_stays_as_today():
    lin_t, a = _cylinder((0.004, 0.13, 0.13), lambda nx: np.ones_like(nx))           # today: flat studio light
    lin_k, _ = _cylinder((0.004, 0.13, 0.13), lambda nx: np.clip(-nx, 0, 1))         # a window on the left
    today = _render(lin_t, a)
    out, _, info = relight.relight(today, _render(lin_k, a), 2.5)
    o = relight.to_lin(np.asarray(out, float)[..., :3]) @ Y
    t = relight.to_lin(np.asarray(today, float)[..., :3]) @ Y
    m = a > 250
    half = np.zeros_like(m)
    half[:, :80] = True
    assert o[m & half].mean() > 1.15 * o[m & ~half].mean()
    assert abs(o[m].mean() / t[m].mean() - 1) < 0.02                                   # not darker than today
    assert relight.check(today, out, -90)["lean"] < -0.15


def test_white_light_keeps_the_products_colour_and_scene_light_stays_within_7_degrees(monkeypatch):
    lin_t, a = _cylinder((0.004, 0.13, 0.13), lambda nx: np.ones_like(nx))
    lin_k, _ = _cylinder((0.004, 0.13, 0.13), lambda nx: np.clip(nx, 0, 1))
    T, K = _render(lin_t, a), _render(lin_k, a)

    def chroma(im):
        l = relight.neutral_inv(relight.to_lin(np.asarray(im, float)[..., :3]))
        return l / np.maximum(l.sum(-1, keepdims=True), 1e-9)
    m = (a > 250) & (relight.to_lin(np.asarray(T, float)[..., 1]) > 0.02)
    white, _, _ = relight.relight(T, K, 2.5, "off")
    assert np.abs(chroma(white) - chroma(T))[m].max() < 0.01
    room = {"key": [1.0, 1.0, 1.0], "fill": [4.0, 0.8, 0.3]}                          # a strongly orange room
    _, _, kept = relight.relight(T, K, 2.5, "subtle", room)
    assert kept["hue_deg"] <= 7.0
    monkeypatch.setattr(relight, "HUE_BUDGET", 999.0)                                  # the same room, no budget
    _, _, wild = relight.relight(T, K, 2.5, "subtle", room)
    assert wild["hue_deg"] > 14


def test_a_white_product_is_not_pushed_to_flat_white():
    lin_t, a = _cylinder((0.85, 0.85, 0.83), lambda nx: np.full_like(nx, 1.0))
    lin_k, _ = _cylinder((0.85, 0.85, 0.83), lambda nx: np.clip(-nx, 0, 1))
    out, _, _ = relight.relight(_render(lin_t, a), _render(lin_k, a), 5.0)
    o = np.asarray(out, float)[..., :3][a > 250]
    assert (o.max(-1) >= 254).mean() <= 0.006
    lum = o @ Y
    assert np.percentile(lum, 95) - np.percentile(lum, 5) > 15                          # still light and shade


def test_a_dark_product_keeps_detail_on_its_far_side():
    lin_t, a = _cylinder((0.02, 0.02, 0.022), lambda nx: np.ones_like(nx))
    lin_k, _ = _cylinder((0.02, 0.02, 0.022), lambda nx: np.clip(nx, 0, 1) ** 2)
    out, _, info = relight.relight(_render(lin_t, a), _render(lin_k, a), 4.0)
    assert info["p05_vs_today"] >= 0.5 and "contrast softened to keep shadow detail" in info["notes"]


def test_a_chrome_product_keeps_its_brightness():
    """On chrome the window is one small highlight: the key's strength must not be scaled by how bright the key render
    is (that turned a metal mug white in a prototype)."""
    lin_t, a = _cylinder((0.9, 0.9, 0.9), lambda nx: 0.35 + 0.3 * (np.abs(np.sin(nx * 9)) > 0.8))
    lin_k, _ = _cylinder((0.9, 0.9, 0.9), lambda nx: 4.0 * (np.abs(nx + 0.6) < 0.05))
    out, params, info = relight.relight(_render(lin_t, a), _render(lin_k, a), 2.4)
    assert params["alpha"] < 5 and 0.9 < info["mean_vs_today"] < 1.1
    o = np.asarray(out, float)[..., :3]
    nx = (np.arange(160) - 80) / 64.0
    away = (np.abs(nx + 0.6) > 0.15)[None, :] & (a > 250)
    assert (o[away].max(-1) >= 254).mean() == 0


# ---------------------------------------------------------------- the light map

def test_the_light_map_puts_the_key_where_the_light_is_for_any_camera_turn():
    d, dw = scenelight._dirs()
    for az, el, theta in ((-90, 30, 0), (90, 30, 0), (180, 35, 0), (0, 35, 0), (-90, 30, 40), (-90, 30, 90)):
        rad = scenelight.light_map(az, el, theta)
        j, i = np.unravel_index(rad[..., 0].argmax(), rad.shape[:2])
        u, v = (i + 0.5) / rad.shape[1], (j + 0.5) / rad.shape[0]
        want_u = (0.75 - (az + theta) / 360) % 1
        assert min(abs(u - want_u), 1 - abs(u - want_u)) < 0.01
        assert abs(v - (0.5 - el / 180)) < 0.01
        L = scenelight.light_dir(az, el, theta)
        E = float((rad[..., 0] * np.clip(d @ L, 0, None) * dw).sum())
        assert abs(E - math.pi) / math.pi < 0.02                                         # a white studio's light
        assert np.abs(rad[..., 0] - rad[..., 1]).max() < 1e-6 and np.abs(rad[..., 1] - rad[..., 2]).max() < 1e-6


def test_the_light_map_is_served_as_hdr_from_a_same_origin_path(client):
    url = "/api/place/light/-60/35/40.hdr"
    assert re.search(r"\.hdr(\.js)?$", url)                     # what the viewer's loader needs to read true levels
    r = client.get(url)
    assert r.status_code == 200 and r.headers["content-type"].startswith("image/vnd.radiance")
    body = r.content
    head = b"#?RADIANCE\nFORMAT=32-bit_rle_rgbe\n\n-Y 256 +X 512\n"
    assert body.startswith(head) and len(body) == len(head) + 512 * 256 * 4
    px = np.frombuffer(body[len(head):], np.uint8).reshape(256, 512, 4).astype(np.float64)
    dec = px[..., :3] * np.exp2(px[..., 3:4] - 136) * (px[..., 3:4] > 0)
    want = scenelight.light_map(-60, 35, 40)
    big = want > want.max() * 0.05
    assert (np.abs(dec - want)[big] / want[big]).max() < 0.015
    assert client.get("/api/place/light/-62/35/40.hdr").status_code == 400
    assert client.get(url).content == body


# ---------------------------------------------------------------- reading the light

def test_light_is_read_from_where_the_scene_is_lit():
    left, right, over, back, flat = (_read(k) for k in ("left", "right", "overhead", "back", "flat"))
    assert left["azimuth"] < -45 and scenelight.describe(left) == "Light from the left"
    assert right["azimuth"] > 45 and right["clear"]
    assert over["elevation"] >= 58
    assert abs(back["azimuth"]) > 125
    assert not flat["clear"] and scenelight.describe(flat) == "No clear light direction"
    # no source in the picture, only a brighter wall over a darker table: no reading to trust (it read 0.33, and the
    # first threshold of 0.25 would have trusted it)
    assert not _read("trap")["clear"]
    assert not _read("white_counter")["clear"]                  # white stone in front is not a window


def test_auto_light_is_held_toward_the_camera_and_presets_are_exact():
    est = {"azimuth": -95.0, "elevation": 40.0, "ratio": 3.0, "clear": True}
    assert scenelight.render_light(est, "auto")[:2] == (-60, 40)
    est["azimuth"] = 170.0
    assert scenelight.render_light(est, "auto")[:2] == (150, 40)
    assert scenelight.render_light(est, "left")[:2] == (-90, 30)
    assert scenelight.render_light(est, "studio") is None
    soft, nat, strong = (scenelight.render_light(est, "left", c)[2] for c in ("soft", "natural", "strong"))
    assert soft < nat < strong
    try:
        scenelight.render_light({**est, "clear": False}, "auto")
        raise AssertionError("auto must not run on an unclear reading")
    except ValueError:
        pass


def _bg_asset(client, im):
    return client.post("/api/assets", files={"file": ("bg.png", _png(im), "image/png")}).json()


def test_the_light_endpoint_gives_words_and_options(client):
    left = _bg_asset(client, _scene("left"))
    r = client.get(f"/api/place/light?background={left['id']}&x=0.5&y=0.75").json()
    assert r["says"] == "Light from the left" and r["clear"] and r["auto"]["az"] == -60
    assert any(o["value"] == "studio" for o in r["options"])
    flat = _bg_asset(client, _scene("flat"))
    r = client.get(f"/api/place/light?background={flat['id']}").json()
    assert not r["clear"] and r["auto"] is None and r["says"] == "No clear light direction"


# ---------------------------------------------------------------- light sets (the four renders)

def _model(client, tmp_path):
    return client.post("/api/assets", files={"file": ("m.glb", model3d.mug(tmp_path / "m.glb").read_bytes(), "x")}).json()


def _pair():
    lin_t, a = _cylinder((0.004, 0.13, 0.13), lambda nx: np.ones_like(nx))
    lin_k, _ = _cylinder((0.004, 0.13, 0.13), lambda nx: np.clip(-nx, 0, 1))
    return _render(lin_t, a), _render(lin_k, a), a


def test_a_lightset_with_a_changed_shape_is_refused_and_a_good_one_is_relit(client, tmp_path):
    m = _model(client, tmp_path)
    bg = _bg_asset(client, _scene("left"))
    today, key, a = _pair()
    fields = {"theta": "40", "phi": "78", "zoom": "2.2", "choice": "left", "contrast": "natural", "light": "off",
              "background": bg["id"], "x": "0.5", "y": "0.75", "az": "-90", "el": "30"}
    bad = np.asarray(key).copy()
    bad[60:64, 60:64, 3] = 0                                     # one 4x4 block missing in the key render
    files = lambda k: [("today", ("t.png", _png(today), "image/png")), ("key", ("k.png", _png(k), "image/png")),
                       ("mirror_today", ("mt.png", _png(today), "image/png")), ("mirror_key", ("mk.png", _png(key), "image/png"))]
    r = client.post(f"/api/models3d/{m['id']}/lightset", data=fields, files=files(Image.fromarray(bad, "RGBA")))
    assert r.status_code == 400 and "shape changed" in r.json()["detail"]
    r = client.post(f"/api/models3d/{m['id']}/lightset", data=fields | {"az": "-60"}, files=files(key))
    assert r.status_code == 400 and "light changed" in r.json()["detail"]
    r = client.post(f"/api/models3d/{m['id']}/lightset", data=fields, files=files(key))
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["lightset"].startswith("ls_") and got["says"] == "From the left"
    lit = Image.open(io.BytesIO(client.get(got["still"]["url"]).content))
    assert np.array_equal(np.asarray(lit)[..., 3], np.asarray(today)[..., 3])            # the shape is the render's
    small = today.resize((80, 80))
    r = client.post(f"/api/models3d/{m['id']}/lightset", data=fields,
                    files=[("today", ("t.png", _png(small), "image/png")), ("key", ("k.png", _png(key), "image/png")),
                           ("mirror_today", ("mt.png", _png(today), "image/png")), ("mirror_key", ("mk.png", _png(key), "image/png"))])
    assert r.status_code == 400


def test_studio_light_returns_todays_pixels_exactly(client, tmp_path):
    m = _model(client, tmp_path)
    bg = _bg_asset(client, _scene("flat"))
    today, _, _ = _pair()
    r = client.post(f"/api/models3d/{m['id']}/lightset",
                    data={"theta": "0", "phi": "78", "choice": "studio", "background": bg["id"]},
                    files=[("today", ("t.png", _png(today), "image/png")), ("mirror_today", ("mt.png", _png(today), "image/png"))])
    assert r.status_code == 200, r.text
    lid = r.json()["lightset"]
    meta = json.loads(_lightset_path(lid).read_text())
    body = {"product": meta["parts"]["today"], "background": bg["id"], "x": 0.5, "y": 0.8, "height": 0.4, "light": "off", "preview": True}
    with_set = client.post("/api/place", json=body | {"lightset": lid}).json()["image"]
    without = client.post("/api/place", json=body).json()["image"]
    assert with_set == without


def _lightset_path(lid):
    from app.config import INPUTS
    return INPUTS / "lightsets" / f"{lid}.json"


# ---------------------------------------------------------------- reflection and shadow

def _plain_product():
    p = Image.new("RGBA", (200, 200), (0, 0, 0, 0))
    ImageDraw.Draw(p).rectangle([70, 40, 130, 180], fill=(0, 110, 110, 255))
    return p


def test_fresnel():
    assert abs(place.schlick(0) - 0.04) < 1e-6
    assert abs(place.schlick(78) - 0.34) < 0.03
    vals = [place.schlick(p) for p in range(0, 91, 5)]
    assert all(b > a for a, b in zip(vals, vals[1:]))


def test_a_reflection_only_when_asked_never_touches_the_product_and_is_stronger_at_eye_level():
    bg = Image.new("RGB", (400, 300), (235, 235, 235))
    prod = _plain_product()
    mirror = prod.copy()
    base, info = place.place(prod, bg, 0.5, 0.6, 0.4, shadow="none", light="off")
    same, _ = place.place(prod, bg, 0.5, 0.6, 0.4, shadow="none", light="off", mirror=mirror, reflection="none")
    assert np.array_equal(np.asarray(base), np.asarray(same))
    eye, _ = place.place(prod, bg, 0.5, 0.6, 0.4, shadow="none", light="off", mirror=mirror, reflection="faint", phi=78)
    high, _ = place.place(prod, bg, 0.5, 0.6, 0.4, shadow="none", light="off", mirror=mirror, reflection="faint", phi=50)
    x, y, w, h = info["box"]
    foot = y + h
    near = slice(foot + int(0.05 * h), foot + int(0.15 * h))
    d_eye = np.abs(np.asarray(eye, float) - np.asarray(base, float))[near].mean()
    d_high = np.abs(np.asarray(high, float) - np.asarray(base, float))[near].mean()
    assert d_eye > 3 * d_high and np.abs(np.asarray(eye, float) - 235)[near].max() > 3
    far = slice(foot + int(0.4 * h), foot + int(0.45 * h))
    assert np.abs(np.asarray(eye, float) - 235)[far].mean() < np.abs(np.asarray(eye, float) - 235)[near].mean()
    solid = np.asarray(prod.crop(prod.getbbox()).resize((w, h), Image.LANCZOS))[..., 3] == 255
    assert np.array_equal(np.asarray(eye)[y:y + h, x:x + w][solid], np.asarray(base)[y:y + h, x:x + w][solid])
    try:
        place.place(prod, bg, 0.5, 0.6, 0.4, reflection="faint")
        raise AssertionError("a reflection needs the mirror render")
    except ValueError:
        pass


def test_a_reflection_without_a_matched_light_or_an_unknown_one_is_refused(client, tmp_path):
    m = _model(client, tmp_path)
    shot = client.post(f"/api/models3d/{m['id']}/stills", files=[("frames", ("a.png", _png(_plain_product()), "image/png"))]).json()["stills"][0]
    bg = _bg_asset(client, _scene("flat"))
    body = {"product": shot["id"], "background": bg["id"], "preview": True}
    assert client.post("/api/place", json=body | {"reflection": "faint"}).status_code == 400
    assert client.post("/api/place", json=body | {"reflection": "sideways"}).status_code == 400
    assert client.post("/api/place", json=body | {"contrast": "wild"}).status_code == 400
    assert client.post("/api/place", json=body).status_code == 200


def test_the_auto_shadow_follows_the_light():
    bg = Image.new("RGB", (600, 400), (220, 220, 220))
    prod = _plain_product()
    def dark(im):
        d = np.maximum(0, 220 - np.asarray(im.convert("L"), float))
        return d
    base, info = place.place(prod, bg, 0.5, 0.7, 0.4, light="off")
    x, y, w, h = info["box"]
    foot = y + h
    def centroid(im):
        d = dark(im)[foot - 5:foot + 40]
        d[:, x:x + w] *= 0                                       # outside the product's own columns only
        cols = np.arange(d.shape[1])
        return float((d.sum(0) * cols).sum() / max(1e-6, d.sum()))
    from_right, _ = place.place(prod, bg, 0.5, 0.7, 0.4, light="off", light_az=90)
    from_left, _ = place.place(prod, bg, 0.5, 0.7, 0.4, light="off", light_az=-90)
    mid = x + w / 2
    assert centroid(from_right) < mid < centroid(from_left)
    back, _ = place.place(prod, bg, 0.5, 0.7, 0.4, light="off", light_az=180)
    front, _ = place.place(prod, bg, 0.5, 0.7, 0.4, light="off", light_az=0)
    below = lambda im: dark(im)[foot + 8:foot + 40, x:x + w].sum()
    assert below(back) > below(front)
    again, _ = place.place(prod, bg, 0.5, 0.7, 0.4, light="off", light_az=None)
    assert np.array_equal(np.asarray(again), np.asarray(base))


def test_gloss_and_light_words():
    h = scenelight.hints(_scene("flat"), prompt="Photograph of an empty white marble kitchen counter, daylight from the right")
    assert h["gloss"] == {"suggest": True, "why": "marble in the description"} and h["light_word"] == "right"
    # a polished counter: smooth near-white sheen patches on the surface below its back edge
    im = Image.new("RGB", (1200, 900), (120, 110, 100))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 500, 1200, 900], fill=(200, 200, 198))
    for x0 in (250, 520, 800):
        d.ellipse([x0, 560, x0 + 160, 640], fill=(252, 252, 252))
    im = im.filter(ImageFilter.GaussianBlur(4))
    assert scenelight.hints(im, (0.5, 0.75), 0.55)["gloss"]["suggest"]
    wood = _scene("left")
    assert not scenelight.hints(wood, (0.5, 0.75), 0.55)["gloss"]["suggest"]
    for _, demo in place.demo_backgrounds():
        assert not scenelight.hints(demo, (0.5, 0.8))["gloss"]["suggest"]


def test_the_capture_code_keeps_full_size_and_waits_for_the_light():
    root = Path(__file__).resolve().parents[1]
    js = (root / "static" / "model3d.js").read_text()
    assert "minimumRenderScale = 1" in js and "environment-change" in js and "Infinity 180deg" in js
    assert re.search(r"\$\{o\.radius\}m", js)                   # the mirror camera keeps the exact distance
    # after the mirror pass the automatic distance came back shorter and the next light set was rendered zoomed in and
    # cropped (2026-12-11): the framing is recomputed when the camera is restored
    restore = js[js.index("async function renderLightSet"):js.index("function addResults")]
    assert "await v.updateFraming()" in restore.split("finally")[1]
    assert not re.search(r"environmentImage\s*=\s*[^;]*\?", js)  # a query string would miss the .hdr loader
    ko = (root / "static" / "i18n.js").read_text()
    es = (root / "static" / "i18n-es.js").read_text()
    for s in set(re.findall(r"(?<![\w.])t\('((?:[^'\\]|\\.)+)'\)", js)):
        keys = ("'" + s + "'", '"' + s.replace("\\'", "'") + '"')
        assert any(k in ko for k in keys) and any(k in es for k in keys), s
