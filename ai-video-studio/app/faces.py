"""Where the faces are, on this computer (OpenCV's YuNet, MIT licence, app/models): so captions keep off a face,
vertical crops follow the person, and thumbnails frame the head instead of cutting it.

A selfie clip's captions sat across the speaker's mouth and its 16:9 thumbnail cut off the top of the head
(2026-12-10): placing them needs to know where the face is.
"""
from pathlib import Path

import numpy as np

MODEL = Path(__file__).parent / "models" / "face_detection_yunet_2023mar.onnx"
MIN_SCORE = 0.6
_det = {}


def detect(frame: np.ndarray) -> list[tuple[float, float, float, float, float]]:
    """Faces in a frame as (x, y, w, h, score), x/y/w/h as shares of the frame, largest first. [] without the model."""
    import cv2
    if not MODEL.exists():
        return []
    h, w = frame.shape[:2]
    sc = min(1.0, 640 / max(w, h))                     # the detector is quick and as good on a smaller frame
    small = cv2.resize(frame, (round(w * sc), round(h * sc))) if sc < 1 else frame
    sh, sw = small.shape[:2]
    d = _det.get((sw, sh))
    if d is None:
        d = _det[(sw, sh)] = cv2.FaceDetectorYN.create(str(MODEL), "", (sw, sh), MIN_SCORE)
    _, found = d.detect(small)
    out = [(float(r[0]) / sw, float(r[1]) / sh, float(r[2]) / sw, float(r[3]) / sh, float(r[-1])) for r in (found if found is not None else [])]
    return sorted(out, key=lambda f: -f[2] * f[3])


def in_video(video: Path, a: float, b: float, n: int = 8) -> tuple[float, float, float, float] | None:
    """The main face over a stretch of video (the median of the largest face in n frames), or None when fewer than
    half the frames show one."""
    import cv2
    cap = cv2.VideoCapture(str(video))
    seen = []
    for k in range(n):
        cap.set(cv2.CAP_PROP_POS_MSEC, (a + (k + 0.5) * (b - a) / n) * 1000)
        ok, fr = cap.read()
        if ok and (f := detect(fr)):
            seen.append(f[0][:4])
    cap.release()
    if len(seen) < n / 2:
        return None
    return tuple(float(v) for v in np.median(np.array(seen), axis=0))


def through_crop(face, src: tuple[int, int], out: tuple[int, int], cx: float = 0.5, cy: float = 0.5):
    """A face box (shares of the source) as shares of a frame cropped from it to fill out's shape, the crop centred
    at (cx, cy) of the source; None when the face falls outside."""
    if face is None:
        return None
    sw, sh = src
    ow, oh = out
    sc = max(ow / sw, oh / sh)
    vw, vh = ow / (sw * sc), oh / (sh * sc)           # the crop's size as shares of the source
    x0 = min(max(cx - vw / 2, 0.0), 1 - vw)
    y0 = min(max(cy - vh / 2, 0.0), 1 - vh)
    x, y, w, h = face
    box = ((x - x0) / vw, (y - y0) / vh, w / vw, h / vh)
    if box[0] + box[2] < 0 or box[0] > 1 or box[1] + box[3] < 0 or box[1] > 1:
        return None
    return box


def crop_centre(face, src: tuple[int, int], out: tuple[int, int]) -> tuple[float, float]:
    """Where to centre a crop of out's shape so the face sits well: across, on the face; down, with the face in the
    upper part of the frame (eyes near a third of the way down)."""
    if face is None:
        return 0.5, 0.5
    sw, sh = src
    ow, oh = out
    sc = max(ow / sw, oh / sh)
    vh = oh / (sh * sc)
    x, y, w, h = face
    cx = x + w / 2
    eyes = y + h * 0.4
    cy = eyes + vh * (0.5 - 0.36)                      # eyes about 36% down the crop
    return cx, cy
