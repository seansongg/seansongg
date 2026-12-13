"""Post-production that turns a generated clip into something a creative team can ship.

- deliver(): platform versions (9:16, 4:5, 1:1, 16:9) by blurred-background fit or centre crop,
  an optional brand end card, an optional "AI-generated" label, provenance in the file metadata
  and a JSON sidecar.
- last_frame(): the final frame of a clip, to start the next shot from (shot continuity).
- sequence(): several clips joined with crossfades into one edit, with a music bed or the
  clips' own sound.
All local ffmpeg: no vendor calls, no credits.
"""
import json
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from . import media
from .config import BRAND as _STUDIO

STUDIO_NAME = _STUDIO["name"]

FF = ["ffmpeg", "-v", "error", "-y"]
FORMATS = {  # name -> (width, height); the sizes social platforms and ad servers ask for
    "9:16": (1080, 1920),
    "4:5": (1080, 1350),
    "1:1": (1080, 1080),
    "16:9": (1920, 1080),
    "9:16 4K": (2160, 3840),
    "16:9 4K": (3840, 2160),
}
FPS = 24


def _run(args: list[str], what: str, timeout: int = 900) -> None:
    r = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if r.returncode:
        raise RuntimeError(f"{what} failed: {r.stderr[-400:]}")


def font_path(bold: bool = True) -> str:
    """A sans font for drawtext: Inter if installed, else whatever fontconfig suggests."""
    for name in (("Inter:style=SemiBold", "Inter:style=Bold") if bold else ("Inter:style=Regular",)) + ("DejaVu Sans",):
        if shutil.which("fc-match"):
            r = subprocess.run(["fc-match", "-f", "%{file}", name], capture_output=True, text=True)
            if r.returncode == 0 and Path(r.stdout).exists():
                return r.stdout
    return "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"


def _esc(text: str) -> str:
    """Escape text for ffmpeg drawtext (inside single quotes in a filter graph)."""
    return (text.replace("\\", "\\\\").replace("'", "’").replace(":", "\\:")
            .replace("%", "\\%").replace(",", "\\,"))


def _fit(fit: str, w: int, h: int, src: str = "0:v", out: str = "v") -> str:
    if fit == "crop":
        return (f"[{src}]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},"
                f"setsar=1,fps={FPS}[{out}]")
    # blurred, darkened copy fills the frame; the whole picture sits on top
    return (f"[{src}]split=2[bg{out}][fg{out}];"
            f"[bg{out}]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},gblur=sigma=40,"
            f"eq=brightness=-0.08[bgb{out}];"
            f"[fg{out}]scale={w}:{h}:force_original_aspect_ratio=decrease[fgs{out}];"
            f"[bgb{out}][fgs{out}]overlay=(W-w)/2:(H-h)/2,setsar=1,fps={FPS}[{out}]")


def _label(text: str, w: int, h: int) -> str:
    size = max(18, int(min(w, h) * 0.026))
    pad = int(size * 0.9)
    return (f"drawtext=fontfile='{font_path(False)}':text='{_esc(text)}':fontsize={size}:fontcolor=white@0.92:"
            f"box=1:boxcolor=black@0.45:boxborderw={int(size * 0.45)}:x=w-tw-{pad}:y=h-th-{pad}")


def end_card(brand: dict, w: int, h: int, seconds: float, out: Path, logo: Path | None) -> None:
    """Solid brand colour, optional logo, brand line; fades in."""
    color = brand.get("primary", "#0b1f4b").lstrip("#")
    line = brand.get("end_card_text") or brand.get("name", "")
    size = max(28, int(min(w, h) * 0.055))
    inputs = ["-f", "lavfi", "-i", f"color=c=0x{color}:s={w}x{h}:r={FPS}:d={seconds}"]
    draw = (f"drawtext=fontfile='{font_path()}':text='{_esc(line)}':fontsize={size}:fontcolor=white:"
            f"x=(w-tw)/2:y=(h-th)/2" + (f"+{int(h * 0.12)}" if logo else ""))
    if logo:
        inputs += ["-loop", "1", "-t", str(seconds), "-i", str(logo)]
        lw = int(w * 0.38)
        fc = (f"[1:v]scale={lw}:-1[lg];[0:v][lg]overlay=(W-w)/2:(H-h)/2-{int(h * 0.06)}:shortest=1,"
              f"{draw},fade=t=in:d=0.4,format=yuv420p[v]")
    else:
        fc = f"[0:v]{draw},fade=t=in:d=0.4,format=yuv420p[v]"
    _run(FF + inputs + ["-filter_complex", fc, "-map", "[v]", "-t", str(seconds), "-c:v", "libx264",
                        "-crf", "18", "-pix_fmt", "yuv420p", str(out)], "End card")


def provenance(job: dict, brand: dict) -> dict:
    """What we can state honestly about how a clip was made (no personal data)."""
    p = job.get("params", {})
    return {
        "ai_generated": True,
        "generator": STUDIO_NAME,         # the tool that made it, not the client brand it was made for
        "job_id": job["id"],
        "created_at": job.get("created_at"),
        "delivered_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "task": job["task_type"],
        "vendor_route": job["provider"],
        "model": job.get("model"),
        # no engineered prompt in a file that goes to the client, and the approval is the real sign-off, never a
        # switch anyone could set (both shipped in delivered files, 2026-12-12)
        "project_code": job.get("project_code"),
        "sign_off": _sign_off(job),
        "note": "Generated with AI models. Check rights in any reference media before publishing.",
    }


def _sign_off(job: dict) -> dict:
    from . import library
    hit = library.run_of(job)
    so = library.signoff_of(hit["run"] if hit else None)
    if not so or so["stage"] != "approved":
        return {"approved": False, "stage": (so or {}).get("label") or "Not sent for sign-off"}
    return {"approved": True, "by": so["by"], "at": datetime.fromtimestamp(so["t"], timezone.utc).isoformat(timespec="seconds") if so.get("t") else None}


def deliver(src: Path, job: dict, brand: dict, formats: list[str], fit: str, label: bool,
            card_seconds: float, logo: Path | None, out_dir: Path) -> list[dict]:
    out_dir.mkdir(parents=True, exist_ok=True)
    meta = media.probe(src)
    has_audio = bool(meta.get("has_audio"))
    prov = provenance(job, brand)
    comment = json.dumps({k: prov[k] for k in ("ai_generated", "generator", "model", "job_id")})
    files = []
    for name in formats:
        w, h = FORMATS[name]
        tag = name.replace(":", "x")
        out = out_dir / f"{job['id']}_{tag}.mp4"
        vf = _fit(fit, w, h, "0:v", "base")
        last = "base"
        if label:
            vf += f";[base]{_label(brand.get('disclosure_text') or 'AI-generated', w, h)}[lab]"
            last = "lab"
        args = FF + ["-i", str(src)]
        if card_seconds > 0:
            card = out_dir / f"_card_{tag}.mp4"
            end_card(brand, w, h, card_seconds, card, logo)
            args += ["-i", str(card)]
            if has_audio:
                vf += (f";[1:v]setsar=1,fps={FPS}[cv];[{last}][cv]concat=n=2:v=1:a=0[vout]"
                       f";[0:a]apad=pad_dur={card_seconds},afade=t=out:st={max(0.0, (meta.get('seconds') or 0) + card_seconds - 1.2)}:d=1.2[aout]")
            else:
                vf += f";[1:v]setsar=1,fps={FPS}[cv];[{last}][cv]concat=n=2:v=1:a=0[vout]"
            last = "vout"
        args += ["-filter_complex", vf, "-map", f"[{last}]"]
        if has_audio:
            args += ["-map", "[aout]" if card_seconds > 0 else "0:a", "-c:a", "aac", "-b:a", "192k"]
        args += ["-c:v", "libx264", "-preset", "medium", "-crf", "17", "-pix_fmt", "yuv420p",
                 "-movflags", "+faststart", "-metadata", f"comment={comment}",
                 "-metadata", "description=AI-generated", str(out)]
        _run(args, f"{name} version")
        files.append({"format": name, "file": out.name, "width": w, "height": h})
        (out_dir / f"_card_{tag}.mp4").unlink(missing_ok=True)
    sidecar = out_dir / f"{job['id']}_provenance.json"
    sidecar.write_text(json.dumps({**prov, "files": [f["file"] for f in files]}, indent=2))
    files.append({"format": "provenance", "file": sidecar.name})
    return files


def poster(src: Path, out: Path) -> bool:
    """A still for galleries (0.5 s in, 480 px tall). Galleries shouldn't rely on the browser
    decoding every video just to show a thumbnail."""
    r = subprocess.run(FF + ["-ss", "0.5", "-i", str(src), "-frames:v", "1", "-vf", "scale=-2:480",
                             "-q:v", "4", str(out)], capture_output=True, text=True, timeout=60)
    return r.returncode == 0 and out.exists()


def last_frame(src: Path, out: Path) -> None:
    _run(FF + ["-sseof", "-0.15", "-i", str(src), "-frames:v", "1", "-q:v", "2", str(out)], "Last frame")


# a shot rises out of black and is cut soon after it falls: the watch ad fell to black in 0-0.33 s; ours took
# 0.5-0.75 s, so every shot came on and went off like a pulse (2026-12-09)
FADE_IN_MAX = 0.35      # seconds a shot takes to rise out of black (the light coming in does the rest)
FADE_OUT_MAX = 0.18


# ffmpeg xfade names the timeline offers: a plain mix, through black, a wipe, a push, an iris
TRANSITIONS = ("fade", "fadeblack", "wipeleft", "slideleft", "circleopen")


def sequence(clips: list[Path], out: Path, size: tuple[int, int], crossfade: float,
             music: Path | None, keep_clip_sound: bool, lengths: list[float] | None = None,
             fades: list[str] | None = None, transition: str = "fade",
             joins: list[tuple[str, float]] | None = None) -> float:
    """Join clips (each fitted to size) with crossfades. Returns the length in seconds. With lengths, only the start
    of each clip is used (cuts moved onto the music's beat). fades: per clip 'in', 'out', 'both' or '': the clip
    rises out of black and/or falls back into it, as the ad it copies did. transition: how one clip becomes the next
    (one of TRANSITIONS) when there is a crossfade. joins: per clip after the first, (transition, overlap seconds),
    "cut" with 0 for a straight cut: an edit where each cut is chosen (Timeline, 2026-12-12)."""
    transition = transition if transition in TRANSITIONS else "fade"
    w, h = size
    durs = [media.probe(c).get("seconds") or 0 for c in clips]
    if lengths:
        durs = [min(d, l) if l else d for d, l in zip(durs, list(lengths) + [None] * len(durs))]
    xf = max(0.0, min(crossfade, *(d / 3 for d in durs))) if len(clips) > 1 else 0.0
    if joins and len(joins) == len(clips) - 1:
        js = [(fx if fx in TRANSITIONS else "fade", min(ov, durs[i] / 3, durs[i + 1] / 3)) if fx != "cut" and ov > 0 else ("cut", 0.0)
              for i, (fx, ov) in enumerate(joins)]
    else:
        js = [(transition, xf) if xf > 0 else ("cut", 0.0)] * (len(clips) - 1)
    args = FF[:]
    for c in clips:
        args += ["-i", str(c)]
    fc, vlabels = [], []
    for i in range(len(clips)):
        fc.append(_fit("blur", w, h, f"{i}:v", f"t{i}"))
        fd = (fades or [])[i] if i < len(fades or []) else ""
        fx = ""
        if fd in ("in", "both"):
            fx += f",fade=t=in:st=0:d={min(FADE_IN_MAX, durs[i] * 0.3):.3f}"
        if fd in ("out", "both"):
            d_out = min(FADE_OUT_MAX, durs[i] * 0.15)
            fx += f",fade=t=out:st={max(0.0, durs[i] - d_out):.3f}:d={d_out:.3f}"
        # one time base for every clip and join: a straight cut then a crossfade failed to join (2026-12-12)
        fc.append(f"[t{i}]trim=0:{durs[i]:.3f},setpts=PTS-STARTPTS{fx},settb=AVTB[v{i}]")
        vlabels.append(f"v{i}")
    # chain xfades
    cur, t = vlabels[0], durs[0]
    for i in range(1, len(clips)):
        nxt = f"x{i}"
        fx, ov = js[i - 1]
        if ov > 0:
            fc.append(f"[{cur}][v{i}]xfade=transition={fx}:duration={ov:.3f}:offset={t - ov:.3f}[{nxt}]")
            t += durs[i] - ov
        else:
            fc.append(f"[{cur}][v{i}]concat=n=2:v=1:a=0,settb=AVTB[{nxt}]")
            t += durs[i]
        cur = nxt
    total = t
    fc.append(f"[{cur}]format=yuv420p[vout]")
    amap = []
    if music:
        args += ["-i", str(music)]
        mi = len(clips)
        fc.append(f"[{mi}:a]atrim=0:{total:.3f},asetpts=PTS-STARTPTS,afade=t=in:d=0.3,"
                  f"afade=t=out:st={max(0.0, total - 1.5):.3f}:d=1.5[aout]")
        amap = ["-map", "[aout]", "-c:a", "aac", "-b:a", "192k"]
    elif keep_clip_sound and all(media.probe(c).get("has_audio") for c in clips):
        for i in range(len(clips)):           # each clip's sound cut to the same length as its picture
            fc.append(f"[{i}:a]atrim=0:{durs[i]:.3f},asetpts=PTS-STARTPTS[s{i}]")
        cur_a = "s0"
        for i in range(1, len(clips)):
            na = f"a{i}"
            ov = js[i - 1][1]
            fc.append(f"[{cur_a}][s{i}]" + (f"acrossfade=d={ov:.3f}" if ov > 0 else "concat=n=2:v=0:a=1") + f"[{na}]")
            cur_a = na
        amap = ["-map", f"[{cur_a}]", "-c:a", "aac", "-b:a", "192k"]
    args += ["-filter_complex", ";".join(fc), "-map", "[vout]", *amap, "-c:v", "libx264", "-crf", "17",
             "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-t", f"{total:.3f}", str(out)]
    _run(args, "Sequence")
    return round(total, 2)


def audio_ext(path: Path) -> str:
    """Pick a file extension from what ffprobe says the downloaded audio really is."""
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=format_name", "-of", "csv=p=0", str(path)],
                       capture_output=True, text=True, timeout=30)
    name = r.stdout.strip()
    for key, ext in (("mp3", ".mp3"), ("wav", ".wav"), ("flac", ".flac"), ("ogg", ".ogg"), ("mp4", ".m4a"), ("mov", ".m4a")):
        if key in name:
            return ext
    return ".mp3"


def extract_audio_full(video: Path, out: Path) -> bool:
    r = subprocess.run(FF + ["-i", str(video), "-vn", "-c:a", "aac", "-b:a", "192k", str(out)],
                       capture_output=True, text=True, timeout=300)
    return r.returncode == 0 and out.exists() and out.stat().st_size > 1000


def replace_audio(video: Path, audio: Path, out: Path) -> None:
    _run(FF + ["-i", str(video), "-i", str(audio), "-map", "0:v", "-map", "1:a", "-c:v", "copy",
               "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(out)], "Dub mux")


def mix(video: Path, out: Path, original: float, layers: list[dict], duck: bool) -> None:
    """Mix layers onto a video's sound. Each layer: {path, kind: voice|music|sfx, volume 0-2, start s}.
    Music fades out at the end and, with duck=True, dips under the voiceover (sidechain)."""
    meta = media.probe(video)
    dur = meta.get("seconds") or 0
    args = FF + ["-i", str(video)]
    for l in layers:
        args += ["-i", str(l["path"])]
    fc, mixes = [], []
    if meta.get("has_audio") and original > 0:
        fc.append(f"[0:a]volume={original:.2f}[orig]")
        mixes.append("[orig]")
    voice_label = None
    for i, l in enumerate(layers, 1):
        delay = int(max(0.0, float(l.get("start") or 0)) * 1000)
        off = max(0.0, float(l.get("offset") or 0))
        chain = (f"[{i}:a]aresample=48000,atrim={off:.3f}:{off + dur:.3f},asetpts=PTS-STARTPTS,adelay={delay}|{delay},"
                 f"volume={float(l.get('volume', 1)):.2f}")
        if l["kind"] == "music":
            # music rose out of silence for 5 s and faded from 12 s whatever its brief said (2026-12-09): it is
            # evened out over time, enters softly where it was cut in, and fades at the film's end
            chain += ",dynaudnorm=f=200:g=11:m=10" + (",afade=t=in:d=0.4" if off > 0 else "")
            chain += f",afade=t=out:st={max(0.0, dur - 1.5):.3f}:d=1.5"
        if l["kind"] == "voice" and duck and any(x["kind"] == "music" for x in layers):
            fc.append(chain + f",asplit=2[v{i}][vk{i}]")
            voice_label = f"vk{i}"
            mixes.append(f"[v{i}]")
            continue
        fc.append(chain + f"[l{i}]")
        mixes.append(f"[l{i}]")
    if voice_label:  # music ducks under the voice
        # the compressor stops when its key stops: without padding the voice to the film's length, the music was
        # cut off where the voice ended, leaving the last 6.6 s of a 20 s film silent (2026-12-08)
        fc.append(f"[{voice_label}]apad=whole_dur={dur:.3f}[{voice_label}p]")
        voice_label += "p"
        for n, m in enumerate(mixes):
            idx = int(m[2:-1]) if m.startswith("[l") else None
            if idx and layers[idx - 1]["kind"] == "music":
                fc.append(f"{m}[{voice_label}]sidechaincompress=threshold=0.04:ratio=8:attack=20:release=500[duck{idx}]")
                mixes[n] = f"[duck{idx}]"
    if not mixes:
        raise RuntimeError("Nothing to mix.")
    fc.append("".join(mixes) + f"amix=inputs={len(mixes)}:normalize=0:duration=longest,atrim=0:{dur:.3f},"
              "alimiter=limit=0.95[aout]")
    _run(args + ["-filter_complex", ";".join(fc), "-map", "0:v", "-map", "[aout]", "-c:v", "copy",
                 "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out)], "Mix")


MUSIC_DIP = 12.0        # dB below the track's usual level: a stretch this quiet inside the film is a hole
MUSIC_DULL = -25.0      # dB: share of energy above 2 kHz under this sounds muffled (a good ad track: about -18)


def music_window(path: Path, seconds: float) -> float:
    """Where in a track the film's music starts: the stretch as long as the film whose quietest moments are loudest
    (seconds from its start). A 16 s track spent 5 s rising out of silence and its last 4 s fading (2026-12-09)."""
    x = _mono(path)
    sr = 22050
    step = sr // 4
    rms = np.array([20 * np.log10(np.sqrt(np.mean(x[i:i + step] ** 2)) + 1e-9) for i in range(0, max(1, len(x) - step + 1), step)])
    n = max(1, int(round(seconds * 4)))
    if rms.size <= n:
        return 0.0
    scores = [float(np.percentile(rms[k:k + n], 10)) for k in range(0, rms.size - n + 1)]
    return round(int(np.argmax(scores)) / 4, 2)


def _mono(path: Path) -> np.ndarray:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", "22050", "-f", "f32le", "-"],
                         capture_output=True, timeout=120).stdout
    return np.frombuffer(raw, np.float32)


def music_problems(path: Path, seconds: float, start: float = 0.0, edges: tuple = (0.0, 0.0)) -> list[str]:
    """What is wrong with a music track for a film this long, in words; [] when it is fine. A 12 s track came back as
    a quiet drone with one hit, no top end, fading to silence 2.5 s before the film ended, and nothing noticed
    until the user called it bad (2026-12-09)."""
    x = _mono(path)
    sr, out = 22050, []
    if x.size < sr:
        return ["the track is empty or too short."]
    use = x[int(sr * start):int(sr * (start + max(1.0, seconds)))]
    x = x[int(sr * start):]
    win = sr // 2
    rms = np.array([20 * np.log10(np.sqrt(np.mean(use[i:i + win] ** 2)) + 1e-9) for i in range(0, len(use) - win + 1, win)])
    if len(x) < sr * (seconds - 0.25):
        out.append(f"it is {len(x) / sr:.1f} s long, shorter than the film ({seconds:.1f} s).")
    a, b = int(edges[0] * 2), max(0, int(round(edges[1] * 2)))
    rms = rms[a:rms.size - b] if rms.size > a + b else rms       # the film's own fade in and out are not holes
    if rms.size:
        med = float(np.median(rms))
        holes = [i * 0.5 for i, r in enumerate(rms) if r < med - MUSIC_DIP]
        if holes:
            out.append(f"it goes nearly silent from {holes[0] + edges[0]:.1f} s, inside the film.")
        if float(np.percentile(rms, 90)) - float(np.percentile(rms, 10)) > 2 * MUSIC_DIP and not holes:
            out.append("it is very uneven: long quiet stretches and a few loud hits.")
    X = np.abs(np.fft.rfft(use * np.hanning(use.size))) ** 2
    f = np.fft.rfftfreq(use.size, 1 / sr)
    high = 10 * np.log10(X[f >= 2000].sum() / (X.sum() + 1e-12) + 1e-12)
    if high < MUSIC_DULL:
        out.append(f"it sounds muffled: almost nothing above 2 kHz ({high:.0f} dB; a crisp ad track is about -18 dB).")
    return out


CARD_SECONDS = 2.4       # the closing logo: long enough to read, short enough not to drag
CARD_INK = (222, 222, 226)   # the logo in light silver on black (BGR)


def reveal_card(logo: Path, w: int, h: int, seconds: float, out: Path, fps: int = 24, line: str = "") -> None:
    """The closing logo on black, revealed by a key light coming in with a glint running over the letters, as the
    shots before it were. The storyboard films ended on the last product shot, with no brand at all (2026-12-09)."""
    import cv2
    from .providers import still
    im = cv2.imread(str(logo), cv2.IMREAD_UNCHANGED)
    if im is None:
        raise RuntimeError("Can't read the logo.")
    if im.ndim == 3 and im.shape[2] == 4 and im[..., 3].min() < 250:
        ink = im[..., 3].astype(np.float32) / 255                   # a logo with transparency: its own shape
    else:                                                          # dark letters on a light ground (or the reverse)
        g = cv2.cvtColor(im[..., :3] if im.ndim == 3 else cv2.cvtColor(im, cv2.COLOR_GRAY2BGR), cv2.COLOR_BGR2GRAY)
        g = g.astype(np.float32) / 255
        ink = 1 - g if float(np.median(g)) > 0.5 else g
    ys, xs = np.nonzero(ink > 0.2)
    if not len(xs):
        raise RuntimeError("The logo is empty.")
    ink = ink[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    lw = int(w * 0.62)
    lh = max(1, int(ink.shape[0] * lw / ink.shape[1]))
    if lh > h * 0.3:
        lh = int(h * 0.3)
        lw = int(ink.shape[1] * lh / ink.shape[0])
    ink = cv2.resize(ink, (lw, lh), interpolation=cv2.INTER_AREA)
    canvas = np.zeros((h, w), np.float32)
    x0, y0 = (w - lw) // 2, int(h * 0.46 - lh / 2)
    canvas[y0:y0 + lh, x0:x0 + lw] = np.clip(ink, 0, 1)
    if line.strip():
        # one quiet line under the logo saying what the product is: a film that showed only a handsome box left a
        # first-time viewer not knowing what it was (2026-12-13)
        from PIL import Image as _I, ImageDraw as _D, ImageFont as _F
        txt = " ".join(line.split())[:80]
        size = max(14, int(h * 0.021))
        while True:
            font = _F.truetype(str(Path(__file__).parent / "fonts" / "Jost-Light.ttf"), size)
            gap = size * 0.16
            widths = [font.getlength(c) for c in txt]
            tw = sum(widths) + gap * (len(txt) - 1)
            if tw <= w * 0.84 or size <= 12:
                break
            size -= 1
        img = _I.new("L", (w, h), 0)
        d = _D.Draw(img)
        x, y = (w - tw) / 2, y0 + lh + int(h * 0.035)
        for c, cw in zip(txt, widths):
            d.text((x, y), c, font=font, fill=255)
            x += cw + gap
        canvas = np.maximum(canvas, np.asarray(img, np.float32) / 255 * 0.78)
    color = np.array(CARD_INK, np.float32)
    n = max(2, round(seconds * fps))
    enc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{w}x{h}", "-r", str(fps),
                            "-i", "-", "-c:v", "libx264", "-crf", "17", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out)],
                           stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        for i in range(n):
            t = i / (n - 1)
            light = still._sweep(w, h, min(1.0, t * 1.6), seconds)    # the light comes in, then the whole logo is lit
            settle = min(1.0, max(0.0, (t - 0.35) / 0.4))
            light = light + (1 - light) * settle * settle
            glint = still._glint(w, h, t) * still.GLINT
            fade = min(1.0, i / (fps * 0.4))
            lit = canvas * fade
            fr = lit[..., None] * color * light[..., None]
            fr = 255 - (255 - fr) * (1 - (lit * glint)[..., None])
            enc.stdin.write(fr.clip(0, 255).astype(np.uint8).tobytes())
    finally:
        enc.stdin.close()
        err = enc.stderr.read().decode(errors="replace")
        enc.wait()
    if enc.returncode:
        raise RuntimeError(f"Making the logo card failed: {err[-300:]}")
