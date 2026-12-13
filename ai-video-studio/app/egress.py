"""What leaves this computer for an outside AI service, and the rules for it.

Every Runway request (a job and each file it uploads) and every Claude request is written to a log: when, which
service, for what, which files (name, size, a short fingerprint, whether a face was in it), who and for which
project. A company's security review asks first "where does client material go?"; this answers it from the log.

The rules (set by an admin, kept in <data>/policy.json):
- external_generation: Runway at all (images, video, voice, music). Off: those jobs fail with the reason.
- claude: Claude checks, product finding and translation. Off: they are skipped, as when Claude isn't set up.
- faces_external: pictures or videos with a person's face may be sent. Off: such a file is stopped before upload.
- openai: a finished video may be sent to OpenAI to be watched (the whole-video check). Off unless an admin turns it on.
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
DEFAULTS = {"external_generation": True, "claude": True, "faces_external": True, "openai": False}
_lock = threading.Lock()
_ctx: contextvars.ContextVar[dict | None] = contextvars.ContextVar("egress_ctx", default=None)
_user: contextvars.ContextVar[str] = contextvars.ContextVar("egress_user", default="")
_pending: contextvars.ContextVar[list | None] = contextvars.ContextVar("egress_pending", default=None)


class Blocked(ValueError):
    """A rule stopped something from leaving. A ValueError, so callers already show it as the job's error."""


# ---------- rules ----------
def policy() -> dict:
    from . import safefile
    try:
        d = safefile.read(POLICY_PATH, {})
    except safefile.Unreadable:
        # a damaged rules file keeps everything in-house until an admin saves the rules again
        return {k: False for k in DEFAULTS} | {"updated": None, "by": None, "damaged": True}
    return {k: bool(d.get(k, v)) for k, v in DEFAULTS.items()} | {"updated": d.get("updated"), "by": d.get("by")}


def set_policy(changes: dict, by: str = "") -> dict:
    with _lock:
        cur = {k: v for k, v in policy().items() if k in DEFAULTS}
        cur.update({k: bool(v) for k, v in changes.items() if k in DEFAULTS})
        from . import safefile
        safefile.write(POLICY_PATH, {**cur, "updated": time.time(), "by": by})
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


def current_user() -> str:
    """The signed-in person acting now ('' with sign-in off): jobs are recorded under them, for the person budget."""
    return _user.get()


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
SOUND = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac", ".opus"}


def has_face(path: Path) -> bool:
    """Whether the file shows a person's face anywhere. A video was only looked at in its first 10 seconds and
    needed a face in half the frames looked at, an unreadable file or an unknown kind of picture (.gif, .heic) counted
    as no face: all of them could go out with faces kept in-house (2026-12-11). Now the whole video is sampled, one
    face in one frame is enough, and what can't be looked at counts as a face. Sound has no face."""
    from . import faces
    p = Path(path)
    ext = p.suffix.lower()
    if ext in SOUND:
        return False
    try:
        import cv2
        if ext in IMAGE:
            im = cv2.imread(str(p))
            return True if im is None else bool(faces.detect(im))
        if ext in VIDEO:
            cap = cv2.VideoCapture(str(p))
            fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
            n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            if n <= 0:
                cap.release()
                return True
            step = max(1, int(fps * 0.5), n // 240)            # twice a second, at most 240 looks
            try:
                for k in range(0, n, step):
                    cap.set(cv2.CAP_PROP_POS_FRAMES, k)
                    ok, fr = cap.read()
                    if ok and faces.detect(fr):
                        return True
            finally:
                cap.release()
            return False
    except Exception:  # noqa: BLE001 - what can't be looked at is treated as showing a face
        return True
    return True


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



def _where() -> tuple[str, str]:
    """(project, person) of the work being done now: the job's, else the template run's, else the signed-in person."""
    ctx = _ctx.get() or {}
    project, who = ctx.get("project") or "", ctx.get("who") or current_user()
    if not project:
        try:
            from .recipes import core
            rid = core.RUN.get()
            if rid:
                project = core.get_run(rid).get("project_code") or ""
        except Exception:  # noqa: BLE001 - outside a run
            pass
    return project, who


def claude(purpose: str, files: list | None = None, chars: int = 0, usd: float | None = None):
    """An Anthropic client for one request, logged; Blocked when the rules have Claude off or a face may not leave.
    usd: the call's estimated price. It is checked against the budgets first and recorded as spending: Claude checks
    (picture check about $0.08, set check $0.12, finding the product $0.02) never reached Spend or the budgets
    (2026-12-11)."""
    import os
    import anthropic
    if not claude_allowed():
        record("claude", purpose, blocked=True, note="Claude is off in the studio's rules.")
        raise Blocked("Claude is turned off in the studio's rules.")
    if usd:
        from . import budget, store
        project, who = _where()
        try:
            budget.check(usd, project, who)
        except budget.OverBudget as e:
            record("claude", purpose, blocked=True, note=str(e)[:200])
            raise Blocked(str(e)) from None
        import uuid
        store.add_usage({"id": "claude_" + uuid.uuid4().hex[:10], "provider": "claude", "model": "claude",
                         "task_type": purpose[:40], "project_code": project or None, "user_name": who or None,
                         "est_seconds": 0}, 0, usd, "succeeded")
    queued = _pending.get() or []
    _pending.set(None)
    described = [check_file(Path(f), "claude") for f in list(files or []) + queued]
    record("claude", purpose, described, chars)
    return anthropic.Anthropic(base_url=os.getenv("STUDIO_ANTHROPIC_BASE_URL", "https://api.anthropic.com"))
