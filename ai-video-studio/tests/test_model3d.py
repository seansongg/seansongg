"""3D product files: a .glb is checked and described, rendered angles become product photos, frames become a turntable.
Synthetic models and frames only."""
import io
import json
import struct

from PIL import Image

from app import media, model3d


def _png(colour=(0, 120, 120, 255), size=(64, 64)):
    im = Image.new("RGBA", size, (0, 0, 0, 0))
    for x in range(16, 48):
        for y in range(16, 48):
            im.putpixel((x, y), colour)
    b = io.BytesIO(); im.save(b, "PNG")
    return b.getvalue()


def _with_json(path, change):
    """The same .glb with its scene description changed (padding and lengths kept right)."""
    raw = path.read_bytes()
    clen = struct.unpack_from("<I", raw, 12)[0]
    doc = json.loads(raw[20:20 + clen])
    change(doc)
    js = json.dumps(doc).encode(); js += b" " * (-len(js) % 4)
    rest = raw[20 + clen:]
    body = struct.pack("<II", len(js), 0x4E4F534A) + js + rest
    path.write_bytes(b"glTF" + struct.pack("<II", 2, 12 + len(body)) + body)
    return path


def test_a_3d_model_is_uploaded_and_described_with_its_real_size(client, tmp_path):
    p = model3d.mug(tmp_path / "mug.glb")
    r = client.post("/api/assets", files={"file": ("mug.glb", p.read_bytes(), "model/gltf-binary")})
    assert r.status_code == 200, r.text
    a = r.json()
    assert a["kind"] == "model" and a["parts"] == 1 and a["triangles"] > 500
    assert abs(a["size_m"][1] - 0.095) < 0.001          # 9.5 cm tall, from the file itself
    assert client.get(a["url"]).status_code == 200


def test_a_3d_file_that_would_reach_outside_itself_or_is_broken_is_refused(client, tmp_path):
    """A .glb naming other files or addresses would make the viewer fetch them; a compressed one needs a decoder from
    the internet. Both are refused, so a model never makes the studio load anything from outside."""
    def up(path):
        return client.post("/api/assets", files={"file": ("m.glb", path.read_bytes(), "model/gltf-binary")})
    linked = _with_json(model3d.mug(tmp_path / "a.glb"), lambda d: d["buffers"][0].update(uri="https://example.com/x.bin"))
    assert up(linked).status_code == 400 and "other files" in up(linked).json()["detail"]
    tex = _with_json(model3d.mug(tmp_path / "b.glb"), lambda d: d.update(images=[{"uri": "../studio.db"}]))
    assert up(tex).status_code == 400
    draco = _with_json(model3d.mug(tmp_path / "c.glb"), lambda d: d.update(extensionsUsed=["KHR_draco_mesh_compression"]))
    assert up(draco).status_code == 400 and "compressed" in up(draco).json()["detail"]
    cut = tmp_path / "d.glb"; cut.write_bytes(model3d.mug(tmp_path / "e.glb").read_bytes()[:-10])
    assert up(cut).status_code == 400
    fake = tmp_path / "f.glb"; fake.write_bytes(b"not a model at all, just text" * 4)
    assert up(fake).status_code == 400


def test_rendered_angles_become_see_through_product_photos(client, tmp_path):
    a = client.post("/api/assets", files={"file": ("mug.glb", model3d.mug(tmp_path / "m.glb").read_bytes(), "x")}).json()
    r = client.post(f"/api/models3d/{a['id']}/stills", data={"angles": ["Front", "Side"], "background": "none"},
                    files=[("frames", ("a.png", _png(), "image/png")), ("frames", ("b.png", _png(), "image/png"))])
    assert r.status_code == 200, r.text
    shots = r.json()["stills"]
    assert [s["angle"] for s in shots] == ["Front", "Side"] and all(s["kind"] == "image" for s in shots)
    im = Image.open(io.BytesIO(client.get(shots[0]["url"]).content))
    assert im.mode == "RGBA" and im.getpixel((0, 0))[3] == 0 and im.getpixel((32, 32))[3] == 255
    # on a colour: the corners take it
    r = client.post(f"/api/models3d/{a['id']}/stills", data={"background": "#ffffff"},
                    files=[("frames", ("a.png", _png(), "image/png"))])
    im = Image.open(io.BytesIO(client.get(r.json()["stills"][0]["url"]).content)).convert("RGB")
    assert im.getpixel((0, 0)) == (255, 255, 255)
    # not a model, not a PNG, a bad colour: refused
    photo = client.post("/api/assets", files={"file": ("p.png", _png(), "image/png")}).json()
    assert client.post(f"/api/models3d/{photo['id']}/stills", files=[("frames", ("a.png", _png(), "image/png"))]).status_code == 400
    jpg = io.BytesIO(); Image.new("RGB", (8, 8)).save(jpg, "JPEG")
    assert client.post(f"/api/models3d/{a['id']}/stills", files=[("frames", ("a.png", jpg.getvalue(), "image/png"))]).status_code == 400
    assert client.post(f"/api/models3d/{a['id']}/stills", data={"background": "red; x"},
                       files=[("frames", ("a.png", _png(), "image/png"))]).status_code == 400


def test_a_turn_of_frames_becomes_a_turntable_clip_of_the_right_length(client, tmp_path):
    a = client.post("/api/assets", files={"file": ("mug.glb", model3d.mug(tmp_path / "m.glb").read_bytes(), "x")}).json()
    frames = [("frames", (f"f{i}.png", _png((i * 10, 120, 120, 255), (65, 63)), "image/png")) for i in range(24)]
    r = client.post(f"/api/models3d/{a['id']}/turntable", data={"fps": "12"}, files=frames)
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["kind"] == "video"
    from app.config import INPUTS
    info = media.probe(INPUTS / v["file"])
    assert abs(info["seconds"] - 2.0) < 0.15 and info["width"] % 2 == 0 and info["height"] % 2 == 0
    assert client.post(f"/api/models3d/{a['id']}/turntable", files=frames[:1]).status_code == 400


def test_the_demo_mug_opens_without_any_real_product_file(client):
    a = client.post("/api/models3d/demo").json()
    assert a["kind"] == "model" and a["origin"] == "3d:demo" and client.get(a["url"]).content[:4] == b"glTF"


def _angle(size=(200, 300)):
    """A see-through product: a solid rounded block, lit a little brighter on one side."""
    im = Image.new("RGBA", size, (0, 0, 0, 0))
    from PIL import ImageDraw
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([40, 40, 160, 280], 18, fill=(10, 110, 110, 255))
    d.rectangle([100, 60, 150, 260], fill=(20, 140, 140, 255))
    return im


def test_a_placed_product_keeps_its_exact_pixels_and_stands_on_its_shadow():
    """With colours kept, every product pixel is the 3D render's (only scaled); the surface right under the foot is
    darker than the surface beside it; the shadow leans away from the light."""
    import numpy as np
    from app import place
    prod = _angle()
    bg = Image.new("RGB", (1000, 800), (200, 200, 200))
    out, info = place.place(prod, bg, 0.5, 0.8, 0.3, shadow="back", light="off")
    x, y, w, h = info["box"]
    scaled = prod.crop(prod.getbbox()).resize((w, h), Image.LANCZOS)
    a = np.asarray(scaled)
    solid = a[:, :, 3] == 255
    got = np.asarray(out.crop((x, y, x + w, y + h)))[solid]
    assert np.abs(got.astype(int) - a[:, :, :3][solid].astype(int)).max() == 0
    foot = y + h                                    # the row just under the product
    under = np.asarray(out)[foot + 2, x + w // 2].astype(int).sum()
    beside = np.asarray(out)[foot + 2, 50].astype(int).sum()
    assert under < beside - 40
    # light from the right (right half brighter): more shadow on the left of the foot than on the right
    lit = Image.new("RGB", (1000, 800), (150, 150, 150))
    lit.paste((235, 235, 235), (500, 0, 1000, 800))
    assert place.light_side(lit) > 0.5
    flat = Image.new("RGB", (1000, 800), (200, 200, 200))
    out_l, info = place.place(prod, flat, 0.5, 0.8, 0.3, shadow="right", light="off")
    out_r, _ = place.place(prod, flat, 0.5, 0.8, 0.3, shadow="left", light="off")
    x, y, w, h = info["box"]
    row = lambda im, cx: int(np.asarray(im)[y + h - 2, cx].astype(int).sum())
    left_edge, right_edge = x - w // 6, x + w + w // 6
    assert row(out_l, left_edge) < row(out_l, right_edge)       # light set on the right: shadow falls left
    assert row(out_r, right_edge) < row(out_r, left_edge)


def test_a_saved_angle_is_placed_in_a_demo_scene_and_saved(client, tmp_path):
    a = client.post("/api/assets", files={"file": ("mug.glb", model3d.mug(tmp_path / "m.glb").read_bytes(), "x")}).json()
    buf = io.BytesIO(); _angle().save(buf, "PNG")
    shot = client.post(f"/api/models3d/{a['id']}/stills", files=[("frames", ("a.png", buf.getvalue(), "image/png"))]).json()["stills"][0]
    bgs = client.post("/api/place/demo-backgrounds").json()["backgrounds"]
    assert len(bgs) == 3 and client.post("/api/place/demo-backgrounds").json()["backgrounds"][0]["id"] == bgs[0]["id"]  # made once
    body = {"product": shot["id"], "background": bgs[0]["id"], "x": 0.5, "y": 0.8, "height": 0.4}
    p = client.post("/api/place", json=body | {"preview": True})
    assert p.status_code == 200 and p.json()["image"].startswith("data:image/jpeg")
    r = client.post("/api/place", json=body)
    assert r.status_code == 200 and r.json()["kind"] == "image"
    im = Image.open(io.BytesIO(client.get(r.json()["url"]).content))
    assert im.size == (1600, 1200)
    # a photo without see-through, a model as background, an unknown setting: refused
    flat = io.BytesIO(); Image.new("RGB", (50, 50)).save(flat, "PNG")
    photo = client.post("/api/assets", files={"file": ("p.png", flat.getvalue(), "image/png")}).json()
    assert client.post("/api/place", json=body | {"product": photo["id"]}).status_code == 400
    assert client.post("/api/place", json=body | {"background": a["id"]}).status_code == 400
    assert client.post("/api/place", json=body | {"shadow": "sideways"}).status_code == 400


def test_the_backgrounds_camera_height_is_read_from_its_table_line():
    """The surface's back edge is found even with something standing on one side; the lower it sits, the nearer to
    eye level the suggested 3D angle. A seamless backdrop has no edge and gets the usual packshot height."""
    from PIL import ImageDraw
    from app import place
    def scene(line):
        im = Image.new("RGB", (1200, 900), (225, 215, 200))
        d = ImageDraw.Draw(im)
        d.rectangle([0, int(900 * line), 1200, 900], fill=(150, 105, 70))
        d.rectangle([80, 200, 260, int(900 * line) + 60], fill=(60, 90, 60))      # a plant on the left
        return im
    for line in (0.35, 0.5, 0.65):
        assert abs(place.horizon(scene(line)) - line) < 0.02
    phis = [place.camera_for(scene(line))["phi"] for line in (0.3, 0.45, 0.62)]
    assert phis == sorted(phis) and phis[-1] >= 78 and phis[0] <= 55
    sweep = place.demo_backgrounds()[2][1]
    assert place.horizon(sweep) is None and place.camera_for(sweep)["view"] == "a little above"
