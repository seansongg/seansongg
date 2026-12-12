"""One studio-wide record of who changed what: sign-offs, client links, budgets, outside-AI rules, brand kits, the AI
label and lessons. An agency's security review asks "who can change the brand rules and the AI label, and where is
that written down?" first, and the studio had no answer (2026-12-12).

Appended to data/audit.jsonl, one line per change. Never raises: a record must not break the change it records.
"""
import json
import threading
import time

from .config import DATA

PATH = DATA / "audit.jsonl"
KINDS = ("sign-off", "client link", "budget", "rules", "brand kit", "AI label", "lesson", "product card")
_lock = threading.Lock()


def who_of(request) -> str:
    """The signed-in person, or "someone (sign-in off)": with sign-in off nobody's name is known for sure."""
    u = getattr(getattr(request, "state", None), "user", None) if request is not None else None
    return u["name"] if u else "someone (sign-in off)"


def log(kind: str, what: str, who: str, **detail) -> None:
    try:
        line = json.dumps({"t": time.time(), "kind": kind, "what": what[:300], "who": (who or "")[:80],
                           **{k: v for k, v in detail.items() if v is not None}}, ensure_ascii=False)
        with _lock, PATH.open("a") as fh:
            fh.write(line + "\n")
    except Exception:  # noqa: BLE001
        pass


def entries(kind: str | None = None, limit: int = 300) -> list[dict]:
    """Newest first, optionally one kind."""
    try:
        lines = PATH.read_text().splitlines()
    except FileNotFoundError:
        return []
    out = []
    for ln in reversed(lines):
        try:
            e = json.loads(ln)
        except ValueError:
            continue
        if kind and e.get("kind") != kind:
            continue
        out.append(e)
        if len(out) >= limit:
            break
    return out
