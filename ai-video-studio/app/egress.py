"""What leaves this computer for an outside AI service, and the rules for it.

Every Runway request (a job and each file it uploads) and every Claude request is written to a log: when, which
service, for what, which files (name, size, a short fingerprint, whether a face was in it), who and for which
project. A company's security review asks first "where does client material go?"; this answers it from the log.

The rules (set by an admin, kept in <data>/policy.json):
- external_generation: Runway at all (images, video, voice, music). Off: those jobs fail with the reason.
- claude: Claude checks, product finding and translation. Off: they are skipped, as when Claude isn't set up.
- faces_external: pictures or videos with a person's face may be sent. Off: such a file is stopped before upload.
"""
import contextvars
import hashlib
import json
import sqlite3
import threading
import time
from pathlib import Path

from .config import DATA

POLICY_PATH = DATA / "policy.json"
DEFAULTS = {"external_generation": True, "claude": True, "faces_external": True}
_lock = threading.Lock()
_ctx: contextvars.ContextVar[dict | None] = contextvars.ContextVar("egress_ctx", default=None)
_user: contextvars.ContextVar[str] = contextvars.ContextVar("egress_user", default="")
_pending: contextvars.ContextVar[list | None] = contextvars.ContextVar("egress_pending", default=None)


class Blocked(ValueError):
    """A rule stopped something from leaving. A ValueError, so callers already show it as the job's error."""


# ---------- rules ----------
def policy() -> dict:
    try:
        d = json.loads(POLICY_PATH.read_text())
    except (FileNotFoundError, ValueError):
        d = {}
    return {k: bool(d.get(k, v)) for k, v in DEFAULTS.items()} | {"updated": d.get("updated"), "by": d.get("by")}


def set_policy(changes: dict, by: str = "") -> dict:
    with _lock:
        cur = {k: v for k, v in policy().items() if k in DEFAULTS}
        cur.update({k: bool(v) for k, v in changes.items() if k in DEFAULTS})
        POLICY_PATH.parent.mkdir(parents=True, exist_ok=True)
        POLICY_PATH.write_text(json.dumps({**cur, "updated": time.time(), "by": by}))
    record("policy", "rules changed", note=json.dumps({k: cur[k] for k in DEFAULTS}))
    return policy()


def claude_allowed() -> bool:
    return policy()["claude"]


# ---------- the log ----------
def _db() -> sqlite3.Connection:
    c = sqlite3.connect(DATA / "studio.db")
    c.execute("""create table if not exists egress (t real, service text, purpose text, job text, project text,
                 who text, files text, chars integer, blocked integer, note text)""")
    return c


def set_user(who: str) -> None:
    """Who is acting, for the log (the signed-in person when sign-in is on)."""
    _user.set(who or "")


def record(service: str, purpose: str, files: list[dict] | None = None, chars: int = 0, blocked: bool = False,
           note: str = "", job: str = "", project: str = "", who: str = "") -> None:
    ctx = _ctx.get() or {}
    with _lock, _db() as c:
        c.execute("insert into egress values (?,?,?,?,?,?,?,?,?,?)",
                  (time.time(), service, purpose, job or ctx.get("job", ""), project or ctx.get("project", ""),
                   who or ctx.get("who") or _user.get(), json.dumps(files or [], ensure_ascii=False), int(chars),
                   int(blocked), note[:500]))


def log(limit: int = 300) -> list[dict]:
    with _db() as c:
        c.row_factory = sqlite3.Row
        rows = c.execute("select * from egress order by t desc limit ?", (limit,)).fetchall()
    return [dict(r) | {"files": json.loads(r["files"] or "[]")} for r in rows]


# ---------- files ----------
IMAGE = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
VIDEO = {".mp4", ".mov", ".m4v", ".webm"}


def has_face(path: Path) -> bool:
    from . import faces
    p = Path(path)
    try:
        if p.suffix.lower() in IMAGE:
            import cv2
            im = cv2.imread(str(p))
            return im is not None and bool(faces.detect(im))
        if p.suffix.lower() in VIDEO:
            from . import media
            secs = media.probe(p).get("seconds") or 0
            return bool(secs and faces.in_video(p, 0, min(secs, 10)))
    except Exception:  # noqa: BLE001 - an unreadable file is judged by the service, not here
        return False
    return False


def describe(path: Path, face: bool | None = None) -> dict:
    p = Path(path)
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return {"name": p.name, "bytes": p.stat().st_size, "sha": h.hexdigest()[:12],
            "face": has_face(p) if face is None else face}


def check_file(path: Path, service: str) -> dict:
    """Before a file is sent: its record, or Blocked when it shows a face and faces may not leave."""
    d = describe(path)
    if d["face"] and not policy()["faces_external"]:
        record(service, "upload stopped", [d], blocked=True, note="A person's face; the rules keep faces in-house.")
        raise Blocked(f"{Path(path).name} shows a person's face, and the studio's rules keep faces from being sent to "
                      "outside AI services. An admin can change this under Data sent out.")
    ctx = _ctx.get()
    if ctx is not None:
        ctx.setdefault("files", []).append(d)
    return d


# ---------- a job's request ----------
def begin(job: dict) -> contextvars.Token:
    p = job.get("params") or {}
    return _ctx.set({"job": job["id"], "project": job.get("project_code") or "", "who": job.get("user_name") or "",
                     "purpose": job["task_type"], "model": job.get("model") or "",
                     "chars": len(str(p.get("prompt") or p.get("text") or "")), "files": []})


def end(token: contextvars.Token, service: str, error: str = "") -> None:
    ctx = _ctx.get() or {}
    _ctx.reset(token)
    blocked = error.startswith("[blocked]")
    record(service, f"{ctx.get('purpose', '')} · {ctx.get('model', '')}".strip(" ·"), ctx.get("files"), ctx.get("chars", 0),
           blocked, error.removeprefix("[blocked]")[:300], ctx.get("job", ""), ctx.get("project", ""), ctx.get("who", ""))


def require_generation() -> None:
    if not policy()["external_generation"]:
        raise Blocked("The studio's rules have outside AI generation turned off, so nothing was sent. An admin can "
                      "turn it on under Data sent out.")


# ---------- Claude ----------
def attach(path) -> None:
    """A file going into the next Claude request (picture blocks are built before the client is)."""
    cur = _pending.get()
    _pending.set((cur or []) + [str(path)])



def claude(purpose: str, files: list | None = None, chars: int = 0):
    """An Anthropic client for one request, logged; Blocked when the rules have Claude off or a face may not leave."""
    import os
    import anthropic
    if not claude_allowed():
        record("claude", purpose, blocked=True, note="Claude is off in the studio's rules.")
        raise Blocked("Claude is turned off in the studio's rules.")
    queued = _pending.get() or []
    _pending.set(None)
    described = [check_file(Path(f), "claude") for f in list(files or []) + queued]
    record("claude", purpose, described, chars)
    return anthropic.Anthropic(base_url=os.getenv("STUDIO_ANTHROPIC_BASE_URL", "https://api.anthropic.com"))
