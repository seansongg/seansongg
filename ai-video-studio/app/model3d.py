"""3D product files (.glb): read what's in one, refuse ones that would reach outside themselves, and turn rendered
frames into product photos and turntable clips.

The browser renders the model (the studio's 3D viewer); this module only checks the file and assembles what the viewer
sends back. Nothing leaves the server and no credits are used. A rendered angle is the real product shape, so it can
stand in for a product photo in every paid flow, which then only has to make the background (the "6 of 6" path).
"""
import json
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path

from fastapi import HTTPException

MODEL_EXT = {".glb"}
MAX_TRIANGLES = 3_000_000        # past this a laptop browser struggles to turn the model
MAX_FRAMES = 240                 # 20 s at 12 frames a second
MAX_SIDE = 4096
OUTSIDE_DECODERS = {"KHR_draco_mesh_compression", "KHR_texture_basisu", "EXT_meshopt_compression"}

_JSON, _BIN = 0x4E4F534A, 0x004E4942
_COUNT = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}


def inspect(path: Path) -> dict:
    """What a .glb holds: parts, triangles, materials and its size in the file's units (metres in glTF).

    Refuses a file that isn't a whole binary glTF 2.0, and one that names other files or web addresses: the viewer
    would fetch them, so a model could make the studio load anything (only data embedded in the file is allowed)."""
    raw = path.read_bytes()
    if len(raw) < 20 or raw[:4] != b"glTF":
        raise HTTPException(400, "That isn't a .glb 3D file. Export the model as binary glTF (.glb).")
    version, length = struct.unpack_from("<II", raw, 4)
    if version != 2:
        raise HTTPException(400, f"That .glb is glTF version {version}; export it as glTF 2.0.")
    if length != len(raw):
        raise HTTPException(400, "That .glb is cut short or has extra bytes. Export it again.")
    clen, ctype = struct.unpack_from("<II", raw, 12)
    if ctype != _JSON or 20 + clen > len(raw):
        raise HTTPException(400, "That .glb has no readable scene description. Export it again.")
    try:
        doc = json.loads(raw[20:20 + clen].decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise HTTPException(400, "That .glb's scene description can't be read. Export it again.") from None
    for what in ("buffers", "images"):
        for item in doc.get(what) or []:
            uri = item.get("uri")
            if uri and not str(uri).startswith("data:"):
                raise HTTPException(400, "That 3D file points to other files. Export it as one self-contained .glb "
                                         "(textures embedded).")
    used = set(doc.get("extensionsUsed") or []) | set(doc.get("extensionsRequired") or [])
    if used & OUTSIDE_DECODERS:
        # the viewer would download a decoder for these from Google's servers: nothing should leave the studio
        raise HTTPException(400, "That .glb is compressed (Draco, Basis or meshopt), which needs a decoder from the "
                                 "internet. Export it again without mesh or texture compression.")
    acc = doc.get("accessors") or []
    tris, lo, hi = 0, [float("inf")] * 3, [float("-inf")] * 3
    meshes = doc.get("meshes") or []
    for m in meshes:
        for p in m.get("primitives") or []:
            if p.get("mode", 4) != 4:          # points and lines draw no surface
                continue
            pos = p.get("attributes", {}).get("POSITION")
            ix = p.get("indices")
            n = acc[ix]["count"] if isinstance(ix, int) and ix < len(acc) else (
                acc[pos]["count"] if isinstance(pos, int) and pos < len(acc) else 0)
            tris += n // 3
            if isinstance(pos, int) and pos < len(acc) and acc[pos].get("min") and acc[pos].get("max"):
                lo = [min(a, b) for a, b in zip(lo, acc[pos]["min"])]
                hi = [max(a, b) for a, b in zip(hi, acc[pos]["max"])]
    if not meshes or tris == 0:
        raise HTTPException(400, "That .glb has no surfaces to show.")
    if tris > MAX_TRIANGLES:
        raise HTTPException(400, f"That model has {tris:,} triangles; over {MAX_TRIANGLES:,} is too heavy to turn in "
                                 "a browser. Reduce it (decimate) and export again.")
    size = [round(h - l, 4) for l, h in zip(lo, hi)] if lo[0] != float("inf") else None
    return {"kind": "model", "triangles": tris, "parts": len(meshes), "materials": len(doc.get("materials") or []),
            "size_m": size, "mb": round(len(raw) / 1e6, 2)}


def _frame(data: bytes, background: str | None):
    from PIL import Image
    import io
    try:
        im = Image.open(io.BytesIO(data))
        im.load()
    except Exception:  # noqa: BLE001
        raise HTTPException(400, "A rendered frame couldn't be read.") from None
    if im.format != "PNG" or max(im.size) > MAX_SIDE:
        raise HTTPException(400, f"Frames must be PNG and at most {MAX_SIDE} px.")
    im = im.convert("RGBA")
    if background:
        bg = Image.new("RGBA", im.size, background)
        bg.alpha_composite(im)
        im = bg
    return im


def still(data: bytes, out: Path, background: str | None = None) -> Path:
    """One rendered angle, saved as a PNG (see-through unless a background colour is given)."""
    _frame(data, background).save(out)
    return out


def turntable(frames: list[bytes], out: Path, fps: int = 12, background: str = "#ffffff") -> Path:
    """Rendered frames, in order, into an .mp4 (H.264, plays everywhere). Video has no see-through, so a background
    colour is always laid under the model."""
    if not 2 <= len(frames) <= MAX_FRAMES:
        raise HTTPException(400, f"A turntable needs 2 to {MAX_FRAMES} frames.")
    fps = max(6, min(30, int(fps)))
    tmp = Path(tempfile.mkdtemp(prefix="tt_"))
    try:
        size = None
        for i, data in enumerate(frames):
            im = _frame(data, background or "#ffffff").convert("RGB")
            size = size or im.size
            if im.size != size:
                im = im.resize(size)
            im.save(tmp / f"{i:04d}.png")
        w, h = (s - s % 2 for s in size)          # H.264 wants even sides
        r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-framerate", str(fps), "-i", str(tmp / "%04d.png"),
                            "-vf", f"crop={w}:{h}:0:0", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18",
                            "-movflags", "+faststart", str(out)], capture_output=True, text=True, timeout=300)
        if r.returncode != 0:
            raise HTTPException(500, f"Making the turntable failed: {r.stderr[-300:]}")
        return out
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def write_glb(path: Path, vertices, faces, colour=(0.0, 0.5, 0.5), metallic: float = 0.0, roughness: float = 0.6):
    """A one-part .glb from vertices (n×3, metres) and triangles (m×3). For tests and the offline demo's mug, so no
    real product file is needed."""
    import numpy as np
    v = np.asarray(vertices, dtype=np.float32)
    tri = np.asarray(faces, dtype=np.uint32).reshape(-1, 3)
    # smooth normals (each vertex: the mean of its faces'), so curved surfaces read as curved, not faceted
    fn = np.cross(v[tri[:, 1]] - v[tri[:, 0]], v[tri[:, 2]] - v[tri[:, 0]])
    nrm = np.zeros_like(v)
    for k in range(3):
        np.add.at(nrm, tri[:, k], fn)
    nrm /= np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-9)
    f = tri.reshape(-1)
    vb, nb, fb = v.tobytes(), nrm.astype(np.float32).tobytes(), f.tobytes()
    pad = lambda b, c=b"\0": b + c * (-len(b) % 4)
    binbuf = pad(vb) + pad(nb) + pad(fb)
    doc = {
        "asset": {"version": "2.0", "generator": "aurum"},
        "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "NORMAL": 2}, "indices": 1, "material": 0}]}],
        "materials": [{"doubleSided": True, "pbrMetallicRoughness": {"baseColorFactor": [*colour, 1.0], "metallicFactor": metallic,
                                                "roughnessFactor": roughness}}],
        "buffers": [{"byteLength": len(binbuf)}],
        "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": len(vb), "target": 34962},
                        {"buffer": 0, "byteOffset": len(pad(vb)) + len(pad(nb)), "byteLength": len(fb), "target": 34963},
                        {"buffer": 0, "byteOffset": len(pad(vb)), "byteLength": len(nb), "target": 34962}],
        "accessors": [{"bufferView": 0, "componentType": 5126, "count": len(v), "type": "VEC3",
                       "min": v.min(0).tolist(), "max": v.max(0).tolist()},
                      {"bufferView": 1, "componentType": 5125, "count": len(f), "type": "SCALAR"},
                      {"bufferView": 2, "componentType": 5126, "count": len(v), "type": "VEC3"}],
    }
    js = pad(json.dumps(doc).encode(), b" ")
    body = struct.pack("<II", len(js), _JSON) + js + struct.pack("<II", len(binbuf), _BIN) + binbuf
    path.write_bytes(b"glTF" + struct.pack("<II", 2, 12 + len(body)) + body)
    return path


def mug(path: Path, colour=(0.004, 0.13, 0.13)) -> Path:      # a deep teal (glTF colours are linear)
    """A simple mug (open cylinder with a floor and a ring handle), about 9.5 cm tall."""
    import numpy as np
    n, r, h, t = 48, 0.04, 0.095, 0.004
    verts, faces = [], []

    def ring(radius, z):
        a = np.linspace(0, 2 * np.pi, n, endpoint=False)
        start = len(verts)
        verts.extend(np.stack([radius * np.cos(a), z * np.ones(n), radius * np.sin(a)], 1).tolist())
        return start

    def band(a, b, flip=False):
        for i in range(n):
            j = (i + 1) % n
            q = [a + i, b + i, b + j, a + j]
            faces.extend([[q[0], q[1], q[2]], [q[0], q[2], q[3]]] if not flip else [[q[0], q[2], q[1]], [q[0], q[3], q[2]]])
    ob, ot, it, ib = ring(r, 0), ring(r, h), ring(r - t, h), ring(r - t, t)
    band(ob, ot, True); band(ot, it, True); band(it, ib, True)
    for ring_start, z, flip in ((ob, 0, False), (ib, t, True)):    # outer floor and inner floor
        c = len(verts); verts.append([0, z, 0])
        for i in range(n):
            j = (i + 1) % n
            faces.append([c, ring_start + i, ring_start + j] if not flip else [c, ring_start + j, ring_start + i])
    # handle: a torus segment on the +x side
    R, rr, m, k = 0.022, 0.006, 24, 12
    base = len(verts)
    for i in range(m):
        u = -np.pi / 2 + np.pi * i / (m - 1)
        cx, cy = r + R * np.cos(u) - 0.004, h / 2 + R * np.sin(u)
        for jj in range(k):
            w = 2 * np.pi * jj / k
            verts.append([cx + rr * np.cos(w) * np.cos(u), cy + rr * np.cos(w) * np.sin(u), rr * np.sin(w)])
    for i in range(m - 1):
        for jj in range(k):
            a, b = base + i * k + jj, base + i * k + (jj + 1) % k
            c, d = a + k, b + k
            faces.extend([[a, c, b], [b, c, d]])
    return write_glb(path, verts, faces, colour=colour, roughness=0.85)
