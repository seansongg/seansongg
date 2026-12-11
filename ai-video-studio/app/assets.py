"""Uploaded and generated files the user can pick from: photos and reference videos.

Each asset is a file in data/inputs plus a small JSON sidecar with what we know about it
(size, length, sound, suggested crop). Nothing here leaves the server.
"""
import json
import shutil
import uuid
from pathlib import Path

from fastapi import HTTPException, UploadFile

from . import media
from .config import INPUTS, MAX_UPLOAD_MB

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp"}
VIDEO_EXT = {".mp4", ".mov", ".webm", ".mkv"}
AUDIO_EXT = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"}
FONT_EXT = {".ttf", ".otf"}
MODEL_EXT = {".glb"}           # 3D product files (app/model3d.py)


def _meta(path: Path) -> dict:
    ext = path.suffix.lower()
    if ext == ".txt":                      # generated copy sheets (A+ text); never an upload type
        return {"kind": "text"}
    if ext in MODEL_EXT:
        from . import model3d
        return model3d.inspect(path)
    if ext in FONT_EXT:
        try:
            from PIL import ImageFont
            fam, style = ImageFont.truetype(str(path), 20).getname()
        except Exception:  # noqa: BLE001
            raise HTTPException(400, "That font file could not be read.")
        return {"kind": "font", "family": f"{fam} {style}".strip()}
    kind = "image" if ext in IMAGE_EXT else "audio" if ext in AUDIO_EXT else "video"
    m = {"kind": kind, **media.probe(path)}
    if kind == "image" and not m.get("width"):
        try:
            from PIL import Image, ImageOps
            with Image.open(path) as im:
                m["width"], m["height"] = ImageOps.exif_transpose(im).size
        except Exception:  # noqa: BLE001
            pass
    if kind == "video":
        m["audio_db"] = media.audio_level(path) if m.get("has_audio") else None
        m["crop"] = media.suggest_crop(path, m)
    return m


def _write(aid: str, path: Path, meta: dict, origin: str | None = None) -> dict:
    a = {"id": aid, "file": path.name, "url": f"/files/inputs/{path.name}", "origin": origin, **meta}
    (INPUTS / f"{aid}.json").write_text(json.dumps(a))
    return a


def _normalise_image(path: Path) -> Path:
    """Apply EXIF rotation so phone photos aren't sent sideways."""
    try:
        from PIL import Image, ImageOps
        with Image.open(path) as im:
            if im.getexif().get(0x0112, 1) in (1, None):  # 0x0112 = EXIF orientation
                return path
            fixed = ImageOps.exif_transpose(im).convert("RGB")
        out = path.with_suffix(".jpg")
        fixed.save(out, quality=93)
        if out != path:
            path.unlink(missing_ok=True)
        return out
    except Exception:  # noqa: BLE001
        pass
    return path


async def save_upload(f: UploadFile) -> dict:
    ext = Path(f.filename or "").suffix.lower()
    if ext not in IMAGE_EXT | VIDEO_EXT | AUDIO_EXT | FONT_EXT | MODEL_EXT:
        raise HTTPException(400, f"{f.filename}: file type {ext or '?'} not supported.")
    aid = "as_" + uuid.uuid4().hex[:12]
    dest = INPUTS / f"{aid}{ext}"
    size = 0
    with dest.open("wb") as fh:
        while chunk := await f.read(1 << 20):
            size += len(chunk)
            if size > MAX_UPLOAD_MB << 20:
                fh.close()
                dest.unlink(missing_ok=True)
                raise HTTPException(400, f"{f.filename} is over {MAX_UPLOAD_MB} MB.")
            fh.write(chunk)
    try:
        if ext in VIDEO_EXT | AUDIO_EXT:
            _real_media(dest)
        if ext in IMAGE_EXT:
            dest = _normalise_image(dest)
        meta = _meta(dest)
    except HTTPException:
        dest.unlink(missing_ok=True)
        raise
    except Exception as e:  # noqa: BLE001 - a file that can't be read is refused and not kept
        dest.unlink(missing_ok=True)
        raise HTTPException(400, f"{f.filename} couldn't be read.") from e
    return _write(aid, dest, meta)


# containers a real video or sound file comes in. A ".mp4" that is really a playlist (HLS, concat) would make ffmpeg
# open other files or addresses named inside it, so only these are read (2026-12-11)
REAL_FORMATS = {"mov", "mp4", "m4a", "3gp", "3g2", "mj2", "matroska", "webm", "avi", "mp3", "wav", "aac", "ogg", "flac",
                "mpegts", "mpeg", "asf", "flv", "aiff", "caf"}


def _real_media(path: Path) -> None:
    import subprocess
    r = subprocess.run(["ffprobe", "-v", "error", "-protocol_whitelist", "file", "-show_entries", "format=format_name",
                        "-of", "default=nw=1:nk=1", str(path)], capture_output=True, text=True, timeout=60)
    names = set((r.stdout or "").strip().split(","))
    if r.returncode != 0 or not (names & REAL_FORMATS):
        raise HTTPException(400, f"{path.suffix} file isn't a video or sound this studio can read.")


def register(path: Path, origin: str | None = None) -> dict:
    """Turn a generated file (e.g. a cleaned photo) into an asset."""
    aid = "as_" + uuid.uuid4().hex[:12]
    dest = INPUTS / f"{aid}{path.suffix}"
    shutil.move(str(path), dest)
    return _write(aid, dest, _meta(dest), origin)


def get(aid: str) -> dict:
    p = INPUTS / f"{aid}.json"
    if not aid.startswith("as_") or not p.exists():
        raise HTTPException(404, "Unknown file. Upload it again.")
    a = json.loads(p.read_text())
    a["path"] = str(INPUTS / a["file"])
    return a


def delete(aid: str) -> None:
    a = get(aid)
    Path(a["path"]).unlink(missing_ok=True)
    (INPUTS / f"{aid}.json").unlink(missing_ok=True)
