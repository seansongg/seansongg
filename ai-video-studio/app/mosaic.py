"""Faces hidden in a video, on this computer: every face, or everyone but the main person.

Faces are found in every frame (every second frame in a long video) with the same small open model the studio
uses elsewhere (YuNet, app/models; nothing is uploaded), followed from frame to frame, and hidden under a mosaic
or a blur. A face the finder misses for a moment keeps its cover (the gap is filled from the frames around it),
so the cover doesn't blink off. The finder sees faces turned towards the camera best: one turned sideways, very
small or mostly covered can be missed, so the result is always to be watched before it is published.

Besides every face or everyone but the main person, the faces can be picked one by one from a strip of thumbnails
(people()), and areas that aren't faces (a number plate, a logo, a screen) can be marked on one frame and are
followed through the video (follow_area()). There is no number-plate finder: no small open model reads Korean
plates reliably on a laptop, so a plate is marked by hand once and followed from there.
"""
import json
import subprocess
from pathlib import Path

import numpy as np

from . import faces, media

FF = ["ffmpeg", "-v", "error", "-y"]
SCORE = 0.45          # lower than for framing: hiding a face that isn't there costs less than showing one that is
MODES = ("all", "others", "pick")
STYLES = ("blur", "mosaic")         # blur first: the softer look was preferred (2026-12-10)
BLOCKS = 7            # mosaic blocks across the covered area (face with hair and ears)


def _detector(w: int, h: int):
    import cv2
    return cv2.FaceDetectorYN.create(str(faces.MODEL), "", (w, h), SCORE)


def _iou(a, b) -> float:
    x0, y0 = max(a[0], b[0]), max(a[1], b[1])
    x1, y1 = min(a[0] + a[2], b[0] + b[2]), min(a[1] + a[3], b[1] + b[3])
    inter = max(0.0, x1 - x0) * max(0.0, y1 - y0)
    return inter / (a[2] * a[3] + b[2] * b[3] - inter + 1e-9)


def find(src: Path, step: int | None = None) -> tuple[list[dict], dict]:
    """Faces followed through the video: [{frames: {i: (x, y, w, h)} in shares of the frame}], and the video's facts."""
    import cv2
    if not faces.MODEL.exists():
        raise RuntimeError("The face finder's model file is missing (app/models).")
    cap = cv2.VideoCapture(str(src))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    W, H = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    if not W or not H:
        raise ValueError("Couldn't read the video.")
    step = step or (1 if n <= 9000 else 2)           # five minutes at 30 fps; longer ones every second frame
    sc = min(1.0, 640 / max(W, H))
    sw, sh = round(W * sc), round(H * sc)
    det = _detector(sw, sh)
    tracks: list[dict] = []
    gap = max(2, int(fps * 0.7))                       # a track waits this long for its face to come back
    i = 0
    while True:
        ok = cap.grab()
        if not ok:
            break
        if i % step == 0:
            ok, fr = cap.retrieve()
            if not ok:
                break
            small = cv2.resize(fr, (sw, sh)) if sc < 1 else fr
            _, found = det.detect(small)
            boxes = [(float(r[0]) / sw, float(r[1]) / sh, float(r[2]) / sw, float(r[3]) / sh)
                     for r in (found if found is not None else [])]
            live = [t for t in tracks if i - t["last"] <= gap]
            for b in sorted(boxes, key=lambda b: -b[2] * b[3]):
                best = max(live, key=lambda t: _iou(t["box"], b), default=None)
                cx, cy = b[0] + b[2] / 2, b[1] + b[3] / 2
                near = best and (_iou(best["box"], b) > 0.15 or
                                 abs(best["box"][0] + best["box"][2] / 2 - cx) < b[2] and abs(best["box"][1] + best["box"][3] / 2 - cy) < b[3])
                if near:
                    best["frames"][i], best["box"], best["last"] = b, b, i
                    live.remove(best)
                else:
                    tracks.append({"frames": {i: b}, "box": b, "last": i})
        i += 1
    cap.release()
    n = i
    for t in tracks:                                   # fill the frames between sightings, and a little either side
        ks = sorted(t["frames"])
        full = {}
        for a, b in zip(ks, ks[1:] + [None]):
            full[a] = t["frames"][a]
            if b is not None and b - a <= gap * 2:
                p, q = np.array(t["frames"][a]), np.array(t["frames"][b])
                for k in range(a + 1, b):
                    full[k] = tuple(p + (q - p) * (k - a) / (b - a))
        pad = int(fps * 0.25)
        for k in range(max(0, ks[0] - pad), ks[0]):
            full[k] = t["frames"][ks[0]]
        for k in range(ks[-1] + 1, min(n, ks[-1] + pad + step + 1)):
            full[k] = t["frames"][ks[-1]]
        t["frames"] = full
    return [{"frames": t["frames"]} for t in tracks], {"fps": fps, "frames": n, "w": W, "h": H, "step": step}


def face_tracks(src: Path, cache: Path | None = None) -> tuple[list[dict], dict]:
    """find(), kept beside the video so the faces offered for picking are the same ones hidden later."""
    if cache and cache.exists() and cache.stat().st_mtime >= Path(src).stat().st_mtime:
        d = json.loads(cache.read_text())
        return [{"frames": {int(k): tuple(v) for k, v in t.items()}} for t in d["tracks"]], d["video"]
    found, v = find(src)
    if cache:
        cache.write_text(json.dumps({"tracks": [{str(k): list(b) for k, b in t["frames"].items()} for t in found],
                                     "video": v}))
    return found, v


def people(src: Path, thumbs: Path, stem: str, cache: Path | None = None) -> list[dict]:
    """Each face found, for picking: a thumbnail at its largest, when it shows first and for how long.
    The main person (seen largest for longest) is marked. Faces seen for a moment only are left out."""
    import cv2
    found, v = face_tracks(src, cache)
    weight = [sum(b[2] * b[3] for b in t["frames"].values()) for t in found]
    main = int(np.argmax(weight)) if found else -1
    cap = cv2.VideoCapture(str(src))
    out = []
    for k, t in enumerate(found):
        if len(t["frames"]) < max(3, v["fps"] * 0.3):
            continue
        i, b = max(t["frames"].items(), key=lambda kv: kv[1][2] * kv[1][3])
        cap.set(cv2.CAP_PROP_POS_FRAMES, i)
        ok, fr = cap.read()
        name = f"{stem}_face{k}.jpg"
        if ok:
            W, H = v["w"], v["h"]
            x, y, w, h = b[0] * W, b[1] * H, b[2] * W, b[3] * H
            m = 0.35
            x0, y0 = int(max(0, x - w * m)), int(max(0, y - h * m))
            x1, y1 = int(min(W, x + w * (1 + m))), int(min(H, y + h * (1 + m)))
            crop = fr[y0:y1, x0:x1]
            if crop.size:
                cv2.imwrite(str(thumbs / name), cv2.resize(crop, (120, int(120 * crop.shape[0] / max(1, crop.shape[1])))))
        ks = sorted(t["frames"])
        out.append({"id": k, "main": k == main, "thumb": name, "first": round(ks[0] / v["fps"], 1),
                    "seconds": round(len(ks) / v["fps"], 1)})
    cap.release()
    return out


class _Frames(list):
    """Compressed grey frames, opened when looked at."""
    def __getitem__(self, i):
        import cv2
        return cv2.imdecode(super().__getitem__(i), cv2.IMREAD_GRAYSCALE)


def follow_area(src: Path, t: float, box) -> dict:
    """An area marked on one frame (shares of the frame), followed forwards and backwards by matching what it looks
    like, until it can't be found for a moment (it left the picture). {frame: (x, y, w, h)} in shares."""
    import cv2
    cap = cv2.VideoCapture(str(src))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    W, H = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    sc = min(1.0, 640 / max(W, H))
    frames = []
    while True:
        ok, fr = cap.read()
        if not ok:
            break
        g = cv2.cvtColor(cv2.resize(fr, (round(W * sc), round(H * sc))) if sc < 1 else fr, cv2.COLOR_BGR2GRAY)
        # kept compressed: every grey frame of a long video held as is came to gigabytes (2026-12-11)
        frames.append(cv2.imencode(".jpg", g, [cv2.IMWRITE_JPEG_QUALITY, 92])[1])
    cap.release()
    if not frames:
        raise ValueError("Couldn't read the video.")
    frames = _Frames(frames)
    sw, sh = frames[0].shape[1], frames[0].shape[0]
    k0 = min(len(frames) - 1, max(0, round(t * fps)))
    x, y, w, h = box[0] * sw, box[1] * sh, max(4.0, box[2] * sw), max(4.0, box[3] * sh)
    tpl0 = frames[k0][int(y):int(y + h), int(x):int(x + w)]
    if tpl0.size == 0 or tpl0.shape[0] < 4 or tpl0.shape[1] < 4:
        raise ValueError("The marked area is too small.")
    out = {k0: (x / sw, y / sh, w / sw, h / sh)}
    lost_max = max(2, int(fps * 0.5))
    for direction in (1, -1):
        px, py, tpl, lost = x, y, tpl0, 0
        k = k0 + direction
        while 0 <= k < len(frames):
            g = frames[k]
            r = max(w, h) * 1.5                          # search around where it was
            X0, Y0 = int(max(0, px - r)), int(max(0, py - r))
            X1, Y1 = int(min(sw, px + w + r)), int(min(sh, py + h + r))
            win = g[Y0:Y1, X0:X1]
            if win.shape[0] < tpl.shape[0] or win.shape[1] < tpl.shape[1]:
                break
            res = cv2.matchTemplate(win, tpl, cv2.TM_CCOEFF_NORMED)
            _, score, _, (mx, my) = cv2.minMaxLoc(res)
            if score >= 0.55:
                px, py, lost = X0 + mx, Y0 + my, 0
                out[k] = (px / sw, py / sh, w / sw, h / sh)
                if score < 0.85:                         # it changed a little: follow the change, slowly
                    fresh = g[int(py):int(py) + tpl.shape[0], int(px):int(px) + tpl.shape[1]]
                    if fresh.shape == tpl.shape:
                        tpl = cv2.addWeighted(tpl, 0.7, fresh, 0.3, 0)
            else:
                lost += 1
                if lost > lost_max:
                    break
                out[k] = (px / sw, py / sh, w / sw, h / sh)     # keep it covered while it is briefly unclear
            k += direction
    return out


# how hard each strength hides: (shrink before blurring, blur size as a share of the cover, passes) and mosaic blocks
BLUR = {"strong": (32, 2, 3), "normal": (16, 3, 1), "light": (1, 3, 1)}
MOSAIC = {"strong": 7, "normal": 10, "light": 14}
STRENGTHS = ("strong", "normal", "light")


def _cover(fr: np.ndarray, box, style: str, strength: str = "strong") -> None:
    import cv2
    H, W = fr.shape[:2]
    x, y, w, h = box
    # past the detector's box: hair, ears and chin are part of who someone is
    x0, x1 = int(max(0, (x - w * 0.3) * W)), int(min(W, (x + w * 1.3) * W))
    y0, y1 = int(max(0, (y - h * 0.45) * H)), int(min(H, (y + h * 1.25) * H))
    if x1 - x0 < 4 or y1 - y0 < 4:
        return
    if style == "mosaic":
        roi = fr[y0:y1, x0:x1]
        b = MOSAIC.get(strength, 7)
        small = cv2.resize(roi, (b, max(1, round(b * (y1 - y0) / (x1 - x0)))), interpolation=cv2.INTER_AREA)
        fr[y0:y1, x0:x1] = cv2.resize(small, (x1 - x0, y1 - y0), interpolation=cv2.INTER_NEAREST)
        return
    # blur: the whole cover is blurred and it fades out beyond it, so there is no hard square edge. An oval
    # fading inside the cover let hair frame the blurred patch, and the finder read it as a face again (2026-12-10)
    shrink, kdiv, passes = BLUR.get(strength, BLUR["strong"])
    pad = max(4, (x1 - x0) // 6)
    X0, X1, Y0, Y1 = max(0, x0 - pad), min(W, x1 + pad), max(0, y0 - pad), min(H, y1 + pad)
    roi = fr[Y0:Y1, X0:X1]
    w0, h0 = X1 - X0, Y1 - Y0
    soft = cv2.resize(cv2.resize(roi, (max(1, w0 // shrink), max(1, h0 // shrink)), interpolation=cv2.INTER_AREA),
                      (w0, h0), interpolation=cv2.INTER_LINEAR) if shrink > 1 else roi
    k = max(15, ((x1 - x0) // kdiv) | 1)
    for _ in range(passes):
        soft = cv2.GaussianBlur(soft, (k, k), 0)
    mask = np.zeros((h0, w0), np.float32)
    mask[y0 - Y0:y1 - Y0, x0 - X0:x1 - X0] = 1.0
    f = (2 * pad) | 1
    mask = np.maximum(cv2.GaussianBlur(mask, (f, f), 0), mask)[..., None]     # fades outward only
    fr[Y0:Y1, X0:X1] = (soft * mask + roi * (1 - mask)).astype(np.uint8)


def _cover_area(fr: np.ndarray, box, style: str, strength: str) -> None:
    """A marked area (not a face): covered exactly, with a small margin, no head-sized padding."""
    H, W = fr.shape[:2]
    x, y, w, h = box[0] * W, box[1] * H, box[2] * W, box[3] * H
    x0, y0 = int(max(0, x - w * 0.08)), int(max(0, y - h * 0.15))
    x1, y1 = int(min(W, x + w * 1.08)), int(min(H, y + h * 1.15))
    if x1 - x0 < 2 or y1 - y0 < 2:
        return
    import cv2
    roi = fr[y0:y1, x0:x1]
    if style == "mosaic":
        n = MOSAIC.get(strength, 7)
        sm = cv2.resize(roi, (max(1, n), max(1, round(n * roi.shape[0] / roi.shape[1]))), interpolation=cv2.INTER_AREA)
        fr[y0:y1, x0:x1] = cv2.resize(sm, (roi.shape[1], roi.shape[0]), interpolation=cv2.INTER_NEAREST)
    else:
        k = {"strong": 6, "normal": 10, "light": 16}.get(strength, 6)
        sm = cv2.resize(roi, (max(1, roi.shape[1] // k), max(1, roi.shape[0] // k)), interpolation=cv2.INTER_AREA)
        fr[y0:y1, x0:x1] = cv2.GaussianBlur(cv2.resize(sm, (roi.shape[1], roi.shape[0])), (0, 0), max(1, k / 2))


def hide(src: Path, out: Path, mode: str = "all", style: str = "blur", strength: str = "strong",
         pick: list[int] | None = None, areas: list[dict] | None = None, cache: Path | None = None) -> dict:
    """The video with faces hidden. mode "others" keeps the main person (the face seen largest for longest) as is;
    "pick" hides only the faces picked (ids from people()). areas: [{t, box}] marked by hand (a number plate, a
    logo), followed through the video and hidden the same way.
    Returns what was found and done, with the note to watch it before publishing."""
    import cv2
    mode = mode if mode in MODES else "all"
    style = style if style in STYLES else "blur"
    strength = strength if strength in STRENGTHS else "strong"
    areas = areas or []
    if mode == "pick" and not pick and not areas:
        raise ValueError("Pick at least one face or mark an area to hide.")
    try:
        tracks, v = face_tracks(src, cache)
    except ValueError:
        if not areas:
            raise
        tracks, v = [], None
    if not tracks and not areas:
        raise ValueError("No faces were found in this video, so nothing was hidden.")
    if v is None:
        import cv2 as _cv
        c = _cv.VideoCapture(str(src))
        v = {"fps": c.get(_cv.CAP_PROP_FPS) or 30.0, "frames": int(c.get(_cv.CAP_PROP_FRAME_COUNT) or 0),
             "w": int(c.get(_cv.CAP_PROP_FRAME_WIDTH)), "h": int(c.get(_cv.CAP_PROP_FRAME_HEIGHT)), "step": 1}
        c.release()
    weight = [sum(b[2] * b[3] for b in t["frames"].values()) for t in tracks]
    main = int(np.argmax(weight)) if tracks else -1
    if mode == "pick":
        hidden = [t for k, t in enumerate(tracks) if k in set(pick or [])]
    else:
        hidden = [t for k, t in enumerate(tracks) if mode == "all" or k != main]
    # a "face" seen for a moment only is usually a false find; with everyone hidden it is covered anyway
    if mode == "others":
        hidden = [t for t in hidden if len(t["frames"]) >= max(3, v["fps"] * 0.3)]
    per_frame: dict[int, list] = {}
    for t in hidden:
        for k, b in t["frames"].items():
            per_frame.setdefault(k, []).append(b)
    for a in areas:                                    # marked areas: covered as they are, no face padding
        for k, b in follow_area(src, float(a["t"]), a["box"]).items():
            per_frame.setdefault(k, []).append(("area", b))
    W, H = v["w"], v["h"]
    has_audio = media.probe(src).get("has_audio")
    enc = subprocess.Popen(FF + ["-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", f"{v['fps']:.6f}", "-i", "-",
                                 "-i", str(src), "-map", "0:v"] + (["-map", "1:a", "-c:a", "copy"] if has_audio else [])
                           + ["-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2"]       # odd sizes can't be yuv420p
                           + ["-c:v", "libx264", "-crf", "18", "-preset", "veryfast", "-pix_fmt", "yuv420p",
                              "-movflags", "+faststart", "-shortest", str(out)], stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    cap = cv2.VideoCapture(str(src))
    i = 0
    try:
        while True:
            ok, fr = cap.read()
            if not ok:
                break
            for b in per_frame.get(i, []):
                if b and b[0] == "area":
                    _cover_area(fr, b[1], style, strength)
                else:
                    _cover(fr, b, style, strength)
            enc.stdin.write(fr.tobytes())
            i += 1
    finally:
        cap.release()
        enc.stdin.close()
        err = enc.stderr.read().decode(errors="replace")
        enc.wait()
    if enc.returncode != 0:
        raise RuntimeError(f"Making the video failed: {err[-300:]}")
    shown = sum(1 for k in range(v["frames"]) if any(k in t["frames"] for t in tracks))
    return {"people": len(tracks), "hidden": len(hidden), "kept_main": mode == "others", "areas": len(areas),
            "share_with_faces": round(shown / max(1, v["frames"]), 3),
            "note": "Face finding can miss a face turned sideways, very small or mostly covered: "
                    "watch the whole video before publishing it."
                    + ("" if strength == "strong" else " A lighter cover can leave a face recognisable.")}
