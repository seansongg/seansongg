"""Telling people when it is their turn: an admin-set incoming webhook (KakaoWork, Microsoft Teams, Slack, or any URL
that takes {"text": ...}) gets one line when a set goes to the art director, goes to the client, is approved or sent
back, and when a client comments. Client decisions went unseen until someone opened the studio (2026-12-12).

Nothing is sent unless an admin saved a URL. Sending never blocks or breaks the step that caused it.
"""
import json
import threading
import time
import urllib.request

from .config import DATA

PATH = DATA / "notify.json"
LOG = DATA / "notify.jsonl"
EVENTS = {"submit": "sent to the art director", "ad_approve": "sent to the client", "client_approve": "approved by the client",
          "client_recorded": "approval recorded", "request_changes": "sent back with changes", "client_comment": "client comment"}
_lock = threading.Lock()


def settings() -> dict:
    try:
        d = json.loads(PATH.read_text())
    except (FileNotFoundError, ValueError):
        d = {}
    return {"url": d.get("url") or "", "events": [e for e in d.get("events") or list(EVENTS) if e in EVENTS],
            "base": d.get("base") or ""}


def save(url: str, events: list[str], base: str = "") -> dict:
    url = (url or "").strip()
    if url and not url.startswith("https://"):
        raise ValueError("The webhook address must start with https://")
    base = (base or "").strip().rstrip("/")
    if base and not base.startswith(("https://", "http://")):
        raise ValueError("The studio address must start with https:// or http://")
    with _lock:
        PATH.write_text(json.dumps({"url": url, "events": [e for e in events if e in EVENTS], "base": base}))
    return settings()


def text(event: str, title: str, who: str, rid: str, note: str = "", base: str = "") -> str:
    line = f"Aurum · {title}: {EVENTS.get(event, event)}" + (f" by {who}" if who else "")
    if note:
        line += f" · “{note[:140]}”"
    if base:
        line += f"\n{base}/#signoff={rid}"
    return line


def _post(url: str, body: dict) -> tuple[bool, str]:
    try:
        req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"content-type": "application/json"})
        with urllib.request.urlopen(req, timeout=8) as r:
            return 200 <= r.status < 300, str(r.status)
    except Exception as e:  # noqa: BLE001
        return False, str(e)[:120]


def send(event: str, title: str, who: str, rid: str, note: str = "", wait: bool = False) -> bool:
    """One line to the webhook, if one is set and wants this event. In the background unless wait."""
    s = settings()
    if not s["url"] or event not in s["events"]:
        return False
    body = {"text": text(event, title, who, rid, note, s["base"])}

    def go():
        ok, why = _post(s["url"], body)
        try:
            with _lock, LOG.open("a") as fh:
                fh.write(json.dumps({"t": time.time(), "event": event, "run": rid, "ok": ok, "why": why}) + "\n")
        except OSError:
            pass
    if wait:
        go()
    else:
        threading.Thread(target=go, daemon=True).start()
    return True


def test() -> bool:
    """A test line, sent now; True when the webhook took it."""
    s = settings()
    if not s["url"]:
        return False
    ok, _ = _post(s["url"], {"text": "Aurum · test: notifications reach this channel."})
    return ok
