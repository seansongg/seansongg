"""Pre-flight checks that run before any credits are spent.

Each check comes from a real failure on the first job:
- face too small in the photo        -> NO_FACE_FOUND, and the face drifted to another child
- several dancers in the reference   -> limbs and faces mixed up
- muted screen recording             -> result with no song
- revealing outfits in the reference -> SAFETY.INPUT.MULTIMODAL (charged anyway)
Checks warn; they never block, except where the vendor would reject the job for sure.
"""
import tempfile
from pathlib import Path

from . import media

try:
    import cv2  # opencv-python-headless < 5 (bundles the face cascade)
    _FACE = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
except Exception:  # noqa: BLE001 - checks degrade to "not checked" without OpenCV
    cv2, _FACE = None, None


def _faces(img_path: Path, min_frac: float = 0.03) -> list[tuple[int, int, int, int]]:
    if _FACE is None:
        return []
    img = cv2.imread(str(img_path))
    if img is None:
        return []
    h = img.shape[0]
    scale = 1000 / h if h > 1000 else 1.0
    if scale != 1.0:
        img = cv2.resize(img, None, fx=scale, fy=scale)
    gray = cv2.equalizeHist(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY))
    min_px = max(20, int(img.shape[0] * min_frac))
    found = _FACE.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=6, minSize=(min_px, min_px))
    return [tuple(int(v / scale) for v in f) for f in found]


def photo_checks(path: Path, meta: dict) -> list[dict]:
    out = []
    H = meta.get("height") or 0
    if H and H < 1000:
        out.append({"level": "warn", "code": "photo_low_res",
                    "text": f"Photo is only {H}px tall. A camera original (not a screenshot) keeps the face sharper."})
    if _FACE is None:
        return out + [{"level": "info", "code": "face_unchecked", "text": "Face size not checked (OpenCV missing)."}]
    faces = _faces(path)
    if not faces:
        out.append({"level": "warn", "code": "no_face",
                    "text": "No face found. The model needs a clear, front-facing face or it may reject the job."})
    else:
        fh = max(f[3] for f in faces)
        frac = fh / H if H else 0
        if frac < 0.06:
            out.append({"level": "warn", "code": "face_small",
                        "text": f"Face is small ({fh}px, {frac:.0%} of the photo height). Crop closer or use a closer photo, or the face may drift."})
        if len(faces) > 1:
            out.append({"level": "warn", "code": "many_faces",
                        "text": f"{len(faces)} faces found. Use a photo with only the person who should dance."})
    out.append({"level": "info", "code": "hands",
                "text": "Check the hands are empty: toys or phones in hand tend to melt into the body when dancing."})
    return out


def reference_checks(path: Path, meta: dict, start: float, end: float) -> list[dict]:
    out = []
    secs = end - start
    if not 3 <= secs <= 30:
        out.append({"level": "block", "code": "ref_length", "text": f"Segment is {secs:.1f}s; it must be 3 to 30 seconds."})
    if not meta.get("has_audio"):
        out.append({"level": "warn", "code": "no_audio", "text": "No sound track: the result will have no song."})
    else:
        db = media.audio_level(path)
        if db is not None and db < -60:
            out.append({"level": "warn", "code": "muted",
                        "text": "The recording is silent (made on mute). Record again with sound on to get the song."})
    if _FACE is not None and secs > 0:
        with tempfile.TemporaryDirectory() as td:
            counts = [len(_faces(p, 0.02)) for p in media.frames(path, start, end, 6, Path(td))]
        if counts and sum(c > 1 for c in counts) >= 2:
            out.append({"level": "warn", "code": "many_dancers",
                        "text": "More than one person appears in several frames. One dancer, front-on, works best."})
    out.append({"level": "info", "code": "moderation",
                "text": "Vendors reject some dance clips (e.g. revealing outfits) and still charge. Use 'Test 3 s first' on a new reference."})
    return out
