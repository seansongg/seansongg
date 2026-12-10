"""Keep the photo's own set behind a talking person.

Runway's avatar video always comes back as a 1088x704 close-up with the person re-centred and the background redrawn:
a weather presenter's map was gone (2026-12-10). The words are right (they are read by a voice, not invented as Veo
does), only the picture loses the set. So the talking head is put back onto the original photo: the face is found in
both, the clip is scaled and moved once so its face sits on the photo's face (the head still moves as it did), and
only the head, inside the person's outline in the photo, is taken from the clip. Everything else is the photo, at the
photo's size. Done on this computer; nothing is sent anywhere.
"""
import subprocess
from pathlib import Path

import cv2
import numpy as np

from . import faces


def _detect(img: np.ndarray):
    h, w = img.shape[:2]
    d = cv2.FaceDetectorYN.create(str(faces.MODEL), "", (w, h), 0.6)
    _, f = d.detect(img)
    if f is None or not len(f):
        return None
    return max(f, key=lambda r: r[2] * r[3])


def _points(f) -> np.ndarray:
    return np.array(f[4:14], np.float32).reshape(5, 2)          # eyes, nose, mouth corners


def _person(photo: np.ndarray, box) -> np.ndarray:
    """The person around the face in the photo (0..1), so the set beside the hair stays the photo's own."""
    H, W = photo.shape[:2]
    x, y, w, h = box
    r = [max(0, int(x - w)), max(0, int(y - h * 0.7)), int(w * 3), int(h * 3.2)]
    r[2], r[3] = max(2, min(r[2], W - r[0] - 1)), max(2, min(r[3], H - r[1] - 1))
    try:
        gm = np.zeros((H, W), np.uint8)
        cv2.grabCut(photo, gm, tuple(r), np.zeros((1, 65)), np.zeros((1, 65)), 6, cv2.GC_INIT_WITH_RECT)
        person = np.isin(gm, (cv2.GC_FGD, cv2.GC_PR_FGD)).astype(np.uint8)
        _, lab = cv2.connectedComponents(person)
        c = lab[min(H - 1, int(y + h / 2)), min(W - 1, int(x + w / 2))]
        person = (lab == c).astype(np.float32) if c else np.ones((H, W), np.float32)
    except cv2.error:
        person = np.ones((H, W), np.float32)
    return cv2.GaussianBlur(cv2.dilate(person, np.ones((5, 5), np.uint8)), (9, 9), 0)


def mask_for(photo: np.ndarray, box, person: np.ndarray | None = None) -> np.ndarray:
    """Where the clip shows: an oval over head and neck, soft at its edge, inside the person."""
    H, W = photo.shape[:2]
    x, y, w, h = box
    m = np.zeros((H, W), np.float32)
    cv2.ellipse(m, (int(x + w / 2), int(y + h * 0.62)), (int(w * 1.05), int(h * 1.45)), 0, 0, 360, 1.0, -1)
    k = int(w * 0.5) | 1
    m = cv2.GaussianBlur(m, (k, k), 0)
    return m * (person if person is not None else 1.0)


def onto_photo(photo: Path, clip: Path, out: Path, detect=_detect) -> dict:
    """The clip's talking head on the photo, at the photo's size, with the clip's sound. Raises ValueError when a face
    can't be found in the photo or the clip (the clip is then used as it came)."""
    P = cv2.imread(str(photo))
    if P is None:
        raise ValueError("The photo can't be read.")
    H, W = P.shape[:2]
    H, W = H - H % 2, W - W % 2
    P = np.ascontiguousarray(P[:H, :W])
    fp = detect(P)
    if fp is None:
        raise ValueError("No face found in the photo.")
    cap = cv2.VideoCapture(str(clip))
    fps = cap.get(cv2.CAP_PROP_FPS) or 24
    frames = []
    while True:
        ok, fr = cap.read()
        if not ok:
            break
        frames.append(fr)
    cap.release()
    if not frames:
        raise ValueError("The clip has no pictures.")
    found = [detect(fr) for fr in frames[: max(1, int(fps))]]
    lm = [_points(f) for f in found if f is not None]
    if not lm:
        raise ValueError("No face found in the clip.")
    M, _ = cv2.estimateAffinePartial2D(np.median(np.stack(lm), axis=0), _points(fp), method=cv2.LMEDS)
    if M is None:
        raise ValueError("The faces couldn't be lined up.")
    mask = mask_for(P, fp[:4], _person(P, fp[:4]))[..., None]
    # match the clip's colour to the photo inside the patch, half way (the clip keeps a little of its light)
    first = cv2.warpAffine(frames[0], M, (W, H), flags=cv2.INTER_AREA, borderMode=cv2.BORDER_REPLICATE).astype(np.float32)
    sel = mask[..., 0] > 0.5
    if sel.sum() > 50:
        ma, sa = first[sel].mean(0), first[sel].std(0) + 1e-3
        mp, sp = P[sel].astype(np.float32).mean(0), P[sel].astype(np.float32).std(0) + 1e-3
        gain, bias = 0.5 + 0.5 * sp / sa, 0.5 * (mp - ma * sp / sa)
    else:
        gain, bias = np.ones(3), np.zeros(3)
    ff = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}",
                           "-r", f"{fps:.3f}", "-i", "-", "-i", str(clip), "-map", "0:v", "-map", "1:a?",
                           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18", "-c:a", "aac", "-b:a", "192k",
                           "-shortest", "-movflags", "+faststart", str(out)], stdin=subprocess.PIPE)
    Pf, moved = P.astype(np.float32), 0.0
    face_w = float(fp[2])
    try:
        for i, fr in enumerate(frames):
            wv = cv2.warpAffine(fr, M, (W, H), flags=cv2.INTER_AREA, borderMode=cv2.BORDER_REPLICATE).astype(np.float32)
            ff.stdin.write((Pf * (1 - mask) + np.clip(wv * gain + bias, 0, 255) * mask).astype(np.uint8).tobytes())
            if i % 6 == 0:                                     # how far the head travels from where the photo has it
                f = detect(fr)
                if f is not None:
                    c = cv2.transform(_points(f)[None], M)[0].mean(0)
                    moved = max(moved, float(np.linalg.norm(c - _points(fp).mean(0))) / face_w)
    finally:
        ff.stdin.close()
        ff.wait()
    if ff.returncode:
        raise ValueError("The video couldn't be written.")
    note = "The photo's own background is kept; only the head comes from the avatar clip."
    if moved > 0.25:
        note += " The head moves a lot in this clip: check the edges of the hair."
    return {"size": [W, H], "moved": round(moved, 2), "note": note}
