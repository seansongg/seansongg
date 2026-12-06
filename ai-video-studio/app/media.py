"""ffmpeg helpers: probe, loudness, letterbox detection, cutting, audio merge, side-by-side.

Everything a person did by hand on the first real job (crop the phone UI off a screen
recording, cut a clean segment, pull the song, put it back on the result) lives here.
"""
import json
import re
import shutil
import subprocess
from pathlib import Path

FF = ["ffmpeg", "-v", "error", "-y"]


def have_ffmpeg() -> bool:
    return bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def _run(args: list[str], timeout: int = 600) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout)


def probe(path: Path) -> dict:
    """Display width/height (rotation applied), duration, and whether there is an audio track."""
    if not have_ffmpeg():
        return {}
    out = _run(["ffprobe", "-v", "error", "-show_entries",
                "stream=codec_type,width,height,avg_frame_rate:stream_side_data=rotation:format=duration",
                "-of", "json", str(path)], 30)
    try:
        j = json.loads(out.stdout)
    except ValueError:
        return {}
    v = next((s for s in j.get("streams", []) if s.get("codec_type") == "video"), {})
    w, h = v.get("width"), v.get("height")
    rot = next((abs(int(d.get("rotation", 0))) for d in v.get("side_data_list", []) if "rotation" in d), 0)
    if rot in (90, 270) and w and h:
        w, h = h, w
    dur = j.get("format", {}).get("duration")
    has_audio = any(s.get("codec_type") == "audio" for s in j.get("streams", []))
    fps = None
    try:
        n, d = (v.get("avg_frame_rate") or "0/1").split("/")
        fps = round(int(n) / int(d), 3) if int(d) else None
    except ValueError:
        pass
    return {"width": w, "height": h, "seconds": round(float(dur), 2) if dur else None,
            "has_audio": has_audio, "fps": fps}


def audio_level(path: Path) -> float | None:
    """Mean loudness in dB, or None. Screen recordings made on mute come back near -91 dB."""
    # no "-v error" here: volumedetect prints its result at info level
    r = _run(["ffmpeg", "-hide_banner", "-i", str(path), "-map", "0:a:0", "-af", "volumedetect",
              "-f", "null", "-"], 120)
    m = re.search(r"mean_volume:\s*(-?[\d.]+) dB", r.stderr)
    return float(m.group(1)) if m else None


def suggest_crop(path: Path, meta: dict) -> dict:
    """Suggested crop as fractions {x, y, w, h}.

    - Black bars (landscape video inside a portrait recording) are found with cropdetect.
    - Otherwise, for a tall phone screen recording, drop the status bar / player buttons at the
      top and the caption / tab bar at the bottom (bands measured on real Shorts recordings).
    """
    full = {"x": 0.0, "y": 0.0, "w": 1.0, "h": 1.0}
    W, H = meta.get("width"), meta.get("height")
    if not (W and H):
        return full
    r = _run(["ffmpeg", "-hide_banner", "-ss", "1", "-t", "6", "-i", str(path), "-vf",
              "cropdetect=limit=48:round=2:reset=0", "-f", "null", "-"], 120)
    found = re.findall(r"crop=(\d+):(\d+):(\d+):(\d+)", r.stderr)
    if found:
        cw, ch, cx, cy = map(int, found[-1])
        if cw * ch < 0.9 * W * H:  # real bars, not noise
            return {"x": cx / W, "y": cy / H, "w": cw / W, "h": ch / H}
    if H / W > 1.9:  # phone-shaped screen recording
        return {"x": 0.02, "y": 0.145, "w": 0.84, "h": 0.685}
    return full


def _crop_filter(crop: dict, meta: dict) -> str:
    W, H = meta["width"], meta["height"]
    w = max(64, int(W * crop["w"]) // 2 * 2)
    h = max(64, int(H * crop["h"]) // 2 * 2)
    x = min(W - w, max(0, int(W * crop["x"])))
    y = min(H - h, max(0, int(H * crop["y"])))
    return f"crop={w}:{h}:{x}:{y}"


def make_clip(src: Path, start: float, end: float, crop: dict, meta: dict, out: Path) -> None:
    """Cut [start, end], crop, scale to 720 px wide, 24 fps, no audio (motion reference only)."""
    vf = f"{_crop_filter(crop, meta)},scale=720:-2,fps=24"
    r = _run(FF + ["-ss", f"{start:.2f}", "-t", f"{end - start:.2f}", "-i", str(src), "-vf", vf,
                   "-an", "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", str(out)])
    if r.returncode:
        raise RuntimeError("Could not cut the reference clip: " + r.stderr[-300:])


def extract_audio(src: Path, start: float, end: float, out: Path) -> bool:
    r = _run(FF + ["-ss", f"{start:.2f}", "-t", f"{end - start:.2f}", "-i", str(src), "-vn",
                   "-c:a", "aac", "-b:a", "192k", str(out)])
    return r.returncode == 0 and out.exists() and out.stat().st_size > 1000


def merge_audio(video: Path, audio: Path, out: Path) -> None:
    r = _run(FF + ["-i", str(video), "-i", str(audio), "-map", "0:v", "-map", "1:a",
                   "-c:v", "copy", "-c:a", "aac", "-shortest", str(out)])
    if r.returncode:
        raise RuntimeError("Could not add the song: " + r.stderr[-300:])


def side_by_side(ref: Path, result: Path, audio: Path | None, out: Path) -> None:
    fc = ("[0:v]fps=24,scale=720:1280:force_original_aspect_ratio=decrease,"
          "pad=720:1280:(ow-iw)/2:(oh-ih)/2[a];[1:v]fps=24,scale=720:1280:"
          "force_original_aspect_ratio=decrease,pad=720:1280:(ow-iw)/2:(oh-ih)/2[b];[a][b]hstack=2[v]")
    args = FF + ["-i", str(ref), "-i", str(result)]
    if audio:
        args += ["-i", str(audio)]
    args += ["-filter_complex", fc, "-map", "[v]"]
    if audio:
        args += ["-map", "2:a", "-c:a", "aac"]
    args += ["-c:v", "libx264", "-crf", "20", "-pix_fmt", "yuv420p", "-shortest", str(out)]
    r = _run(args)
    if r.returncode:
        raise RuntimeError("Could not build the comparison video: " + r.stderr[-300:])


def frames(src: Path, start: float, end: float, n: int, out_dir: Path) -> list[Path]:
    """n evenly spaced stills from [start, end] (for checks)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for i in range(n):
        t = start + (end - start) * (i + 0.5) / n
        p = out_dir / f"f{i}.jpg"
        _run(FF + ["-ss", f"{t:.2f}", "-i", str(src), "-frames:v", "1", "-q:v", "3", str(p)], 60)
        if p.exists():
            paths.append(p)
    return paths
