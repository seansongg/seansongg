"""Agency sign-off: maker -> art director -> client -> approved, with comments and a history.

Each run (a listing, an ad set, an ad batch) can go through review. A change asked for at any stage sends it
back to the maker. The client reviews through a private link, without an account. What was approved is
recorded picture by picture; if any picture changes afterwards the approval no longer stands and the run
goes back to the maker, so nothing ships that the client didn't see.

Prototype: people are typed names, not accounts, and data lives in this installation. A real agency build
needs the company's own sign-in and storage (see CLAUDE.md, Data).
"""
import json
import secrets
import threading
import time

from .config import DATA

PATH = DATA / "approvals.json"
_lock = threading.Lock()

STAGES = ["draft", "ad_review", "client_review", "approved"]
LABELS = {"draft": "With the maker", "ad_review": "Art director review", "client_review": "Client review",
          "approved": "Approved"}
# action: (from stages, to stage, who may do it)
ACTIONS = {
    "submit": (["draft"], "ad_review", "maker"),
    "ad_approve": (["ad_review"], "client_review", "ad"),
    "client_approve": (["client_review"], "approved", "client"),
    # the client said yes by email or phone: the art director records it, with how and when (a client decision made
    # inside the studio looked identical to one made through the client's link, 2026-12-11)
    "client_recorded": (["client_review"], "approved", "ad"),
    "request_changes": (["ad_review", "client_review"], "draft", None),
    "reopen": (["approved"], "draft", None),
}


def _load() -> dict:
    from . import safefile
    return safefile.read(PATH, {})        # damaged: an error, never an empty dict that the next save would keep


def _save(d: dict) -> None:
    from . import safefile
    safefile.write(PATH, d, indent=1, ensure_ascii=False)


def _key(o: dict) -> str | None:
    """A deliverable's place in the set: its slot, or "reel" for a template's reel (videos are signed off too)."""
    return o.get("slot") or ("reel" if o.get("reel") else None)


def deliverables(run: dict) -> dict:
    """slot -> asset (or video job) of everything the run hands over (held-back batch ads are not deliverables)."""
    return {_key(o): o.get("asset") or o.get("job") for o in run.get("outputs") or [] if _key(o) and (o.get("asset") or o.get("job"))}


def urls(run: dict) -> dict:
    return {_key(o): o["url"] for o in run.get("outputs") or [] if _key(o) and (o.get("asset") or o.get("job"))}


def _same(snap: dict, run: dict) -> bool:
    """Whether what was approved is still what the run hands over. Approvals made before videos were part of the
    set (no "v") are compared on their pictures only, so they don't all read as changed."""
    now = deliverables(run)
    if not snap.get("v"):
        now = {k: v for k, v in now.items() if k != "reel"}
    return snap["outputs"] == now


def _blank(rid: str) -> dict:
    return {"run": rid, "stage": "draft", "token": secrets.token_urlsafe(16), "token_t": time.time(), "history": [],
            "comments": [], "approved": None, "people": {}}


def link_days() -> int:
    """How long a client link works: a forwarded or leaked link used to work for good (2026-12-11)."""
    import os
    try:
        return max(1, int(os.getenv("STUDIO_REVIEW_DAYS", "30")))
    except ValueError:
        return 30


def rotate(rid: str) -> dict:
    """A new client link; the old one stops working at once."""
    with _lock:
        d = _load()
        a = d.get(rid) or _blank(rid)
        a["token"], a["token_t"] = secrets.token_urlsafe(16), time.time()
        d[rid] = a
        _save(d)
        return a


MAX_COMMENTS = 300


def get(rid: str) -> dict:
    return _load().get(rid) or _blank(rid)


def records() -> dict:
    """Every run's sign-off record, read once."""
    return _load()


def signoff_stats(since: float = 0, skip=None) -> dict:
    """The numbers an agency is judged on, from the sign-off history: how many sets went to the client, how many the
    client approved on the first round, rounds per approved set, and the median hours from first sending to approval.
    skip(rid) leaves a run out (offline demo runs)."""
    import statistics
    sent = approved = first = 0
    rounds, hours = [], []
    for rid, a in records().items():
        if skip and skip(rid):
            continue
        h = [e for e in a.get("history") or [] if e.get("t", 0) >= since]
        sends = [e for e in h if e.get("action") == "ad_approve"]
        if not sends:
            continue
        sent += 1
        done = next((e for e in h if e.get("action") in ("client_approve", "client_recorded")), None)
        if not done:
            continue
        approved += 1
        before = [e for e in sends if e["t"] <= done["t"]]
        rounds.append(len(before))
        hours.append((done["t"] - before[0]["t"]) / 3600)
        if len(before) == 1:
            first += 1
    return {"sent": sent, "approved": approved,
            "first_round_rate": round(first / approved, 3) if approved else None,
            "rounds": round(sum(rounds) / len(rounds), 1) if rounds else None,
            "median_hours": round(statistics.median(hours), 1) if hours else None}


def view(run: dict) -> dict:
    """The approval as shown: stage, whether the approved pictures still match, open comments."""
    a = get(run["id"])
    now = deliverables(run)
    changed = []
    if a["approved"]:
        snap = a["approved"]["outputs"]
        if not a["approved"].get("v"):
            now = {k: v for k, v in now.items() if k != "reel"}
        changed = sorted(k for k in set(snap) | set(now) if snap.get(k) != now.get(k))
    stage = view_stage(a, run)     # approved pictures changed: back to the maker
    # before and after: each deliverable that differs from the last version the reviewers saw (the approved one, or
    # the one last sent for review), with that earlier file, so a reviewer checks only what changed
    seen = a["approved"] or (a.get("versions") or [None])[-1]
    before = {}
    if seen:
        cur = deliverables(run)
        before = {k: (seen.get("urls") or {}).get(k) for k in cur if k in seen["outputs"] and seen["outputs"][k] != cur[k]
                  and (seen.get("urls") or {}).get(k)}
    return {"stage": stage, "label": LABELS[stage], "changed_since_approval": changed, "before": before,
            "versions": len(a.get("versions") or []),
            "history": a["history"][-50:], "comments": a["comments"], "people": a["people"],
            "approved": a["approved"], "token": a["token"],
            "open_comments": sum(1 for c in a["comments"] if not c.get("resolved"))}


def open_client_comments(a: dict) -> list[dict]:
    return [c for c in a.get("comments", []) if c.get("role") == "client" and not c.get("resolved")]


def act(run: dict, action: str, who: str, role: str, note: str = "", via: str = "", confirm_open: bool = False) -> dict:
    """One sign-off step. A set with the client's comments still open isn't passed on or approved without saying so,
    and it doesn't go back for review unchanged while they are open (both happened, 2026-12-11)."""
    if action not in ACTIONS:
        raise ValueError("Unknown step.")
    frm, to, need = ACTIONS[action]
    who = (who or "").strip()[:60]
    if not who:
        raise ValueError("Say who you are.")
    if need and role != need:
        raise ValueError({"maker": "Only the maker sends it for review.", "ad": "Only the art director passes it to the client.",
                          "client": "Only the client approves it."}[need])
    if action == "request_changes" and not (note or "").strip():
        raise ValueError("Say what should change.")
    if action == "client_recorded" and len((note or "").strip()) < 8:
        raise ValueError("Say how and when the client approved (for example: email from the client, 12/11).")
    with _lock:
        d = _load()
        a = d.get(run["id"]) or _blank(run["id"])
        stage = view_stage(a, run)
        if stage not in frm:
            raise ValueError(f"It is at \"{LABELS[stage]}\": that step isn't possible now.")
        if action == "submit" and not deliverables(run):
            raise ValueError("There is nothing to review yet.")
        still = open_client_comments(a)
        if action == "submit" and still and a.get("versions") and a["versions"][-1].get("outputs") == deliverables(run):
            raise ValueError(f"Nothing changed since the client asked for changes, and {len(still)} of their comment(s) "
                             "are still open: change the work or answer and resolve the comments first.")
        if action in ("ad_approve", "client_recorded") and still and not confirm_open:
            raise ValueError(f"{len(still)} client comment(s) still open: resolve them, or pass anyway if they are answered.")
        a["stage"] = to
        a["people"][role] = who
        entry = {"t": time.time(), "who": who, "role": role, "action": action, "from": stage, "to": to,
                 "note": (note or "").strip()[:500]}
        if via:                            # where a client's decision came from (address, browser), for the record
            entry["via"] = via[:200]
        a["history"].append(entry)
        if action == "submit":            # each version sent for review is kept, for before-and-after
            a.setdefault("versions", []).append({"t": entry["t"], "outputs": deliverables(run), "urls": urls(run)})
            a["versions"] = a["versions"][-20:]
        if action == "client_recorded":
            entry["via"] = "recorded in the studio"
        if action == "client_approve":
            a["approved"] = {"t": entry["t"], "by": who, "outputs": deliverables(run), "urls": urls(run), "v": 2}
        elif action == "client_recorded":
            a["approved"] = {"t": entry["t"], "by": f"recorded by {who}: {entry['note']}", "recorded": True,
                             "outputs": deliverables(run), "urls": urls(run), "v": 2}
        elif action in ("reopen",):
            a["approved"] = None
        if action == "request_changes" and entry["note"]:
            a["comments"].append({"id": secrets.token_hex(4), "t": entry["t"], "who": who, "role": role, "slot": None,
                                  "text": entry["note"], "resolved": False})
        d[run["id"]] = a
        _save(d)
    return view(run)


DONE_WORDS = {"submit": "sent it to the art director", "ad_approve": "passed it to the client",
              "client_approve": "approved it (client link)", "client_recorded": "recorded the client's approval",
              "request_changes": "asked for changes", "reopen": "reopened it"}


def record_text(run: dict, v: dict | None = None) -> str:
    """The sign-off record that goes into a download: stage, who decided what and when (and how a client approval
    arrived), the comments and whether they were answered, and which file each approved slot was."""
    v = v or view(run)
    t = lambda x: time.strftime("%Y-%m-%d %H:%M", time.localtime(x))
    out = [f"Sign-off record · {run.get('recipe', '')} · {run['id']}", f"Project: {run.get('project_code') or '-'}",
           f"Stage: {v['label']}" + ("" if v["stage"] == "approved" else " (NOT APPROVED: draft files)")]
    ap = v.get("approved")
    if ap and v["stage"] == "approved":
        out.append(f"Approved {t(ap['t'])} by {ap['by']}" + (" (recorded in the studio, not through the client's link)"
                                                           if ap.get("recorded") else " (through the client's link)"))
        out.append("Approved files: " + ", ".join(f"{k} = {x}" for k, x in sorted((ap.get("outputs") or {}).items())))
    out.append("")
    out.append("History:")
    for h in v.get("history") or []:
        out.append(f"- {t(h['t'])} · {h['who']} ({h['role']}): {DONE_WORDS.get(h['action'], h['action'])}"
                   + (f" · \"{h['note']}\"" if h.get("note") else "") + (f" · via {h['via']}" if h.get("via") else ""))
    out.append("")
    out.append("Comments:")
    for c in v.get("comments") or []:
        out.append(f"- [{'resolved' if c.get('resolved') else 'OPEN'}] {c['who']} ({c['role']})"
                   + (f" on {c['slot']}" if c.get("slot") else "") + f": {c['text']}")
    if not v.get("comments"):
        out.append("- none")
    return "\n".join(out) + "\n"


def view_stage(a: dict, run: dict) -> str:
    """Back to the maker when what is handed over changed after it was approved, or while it is with a reviewer:
    a picture swapped during the art director's or the client's review was approved without anyone having seen it
    (2026-12-11)."""
    if a["stage"] == "approved" and a["approved"] and not _same(a["approved"], run):
        return "draft"
    if a["stage"] in ("ad_review", "client_review") and a.get("versions") and \
            a["versions"][-1].get("outputs") != deliverables(run):
        return "draft"
    return a["stage"]


def fingerprint(run: dict) -> str:
    """What the reviewer is looking at, so a decision on an outdated page can be refused."""
    import hashlib
    import json as _json
    return hashlib.sha256(_json.dumps(deliverables(run), sort_keys=True).encode()).hexdigest()[:16]


def comment(run: dict, who: str, role: str, text: str, slot: str | None = None, at: float | None = None,
            pin: dict | None = None, reply_to: str | None = None, to_client: bool = False) -> dict:
    """at: the second in a video the comment is about; pin: where on a picture (x, y as shares of its size).
    reply_to: the comment this answers (it takes that comment's picture); to_client: a staff reply the client sees on
    their page (the agency could not answer a client's comment where the client reads it, 2026-12-12)."""
    who, text = (who or "").strip()[:60], (text or "").strip()[:500]
    if not who or not text:
        raise ValueError("Give your name and a comment.")
    if to_client and role == "client":
        to_client = False
    if reply_to:
        parent = next((c for c in get(run["id"])["comments"] if c["id"] == reply_to), None)
        if not parent:
            raise ValueError("That comment is gone.")
        slot, at, pin = parent.get("slot"), None, None
    if slot and slot not in deliverables(run):
        raise ValueError("No such picture.")
    if (at is not None or pin) and not slot:
        raise ValueError("A time or a pin belongs to one picture or video.")
    at = round(min(max(float(at), 0.0), 36000.0), 2) if at is not None else None
    pin = {"x": round(min(max(float(pin.get("x", 0)), 0.0), 1.0), 4), "y": round(min(max(float(pin.get("y", 0)), 0.0), 1.0), 4)} if pin else None
    with _lock:
        d = _load()
        a = d.get(run["id"]) or _blank(run["id"])
        # a client comments only while it waits for them, and there is a ceiling: anyone with a link could post
        # without end, and every post rewrites the whole approvals file (2026-12-11)
        if role == "client" and view_stage(a, run) != "client_review":
            raise ValueError("This isn't waiting for your review right now.")
        if len(a["comments"]) >= MAX_COMMENTS:
            raise ValueError("This review has too many comments; resolve some or start a new version.")
        c = {"id": secrets.token_hex(4), "t": time.time(), "who": who, "role": role, "slot": slot,
             "text": text, "resolved": False, "at": at, "pin": pin, "asset": deliverables(run).get(slot) if slot else None}
        if reply_to:
            c["reply_to"] = reply_to
        if to_client:
            c["to_client"] = True
        a["comments"].append(c)
        d[run["id"]] = a
        _save(d)
    return view(run)


def resolve(run: dict, cid: str, who: str) -> dict:
    with _lock:
        d = _load()
        a = d.get(run["id"]) or _blank(run["id"])
        c = next((x for x in a["comments"] if x["id"] == cid), None)
        if not c:
            raise ValueError("No such comment.")
        c["resolved"], c["resolved_by"] = True, (who or "").strip()[:60]
        d[run["id"]] = a
        _save(d)
    return view(run)


def files_for_token(token: str) -> set[str]:
    """The files a client link may load: what its run hands over now, and what earlier versions showed (for
    before-and-after). Not every file in the studio: any valid link used to open all of them (2026-12-11)."""
    rid = run_for_token(token)
    if not rid:
        return set()
    from . import recipes
    try:
        run = recipes.get_run(rid)
    except Exception:  # noqa: BLE001 - a run that is gone shows nothing
        return set()
    a = _load().get(rid) or {}
    seen = set(urls(run).values())
    for v in a.get("versions") or []:
        seen |= set((v.get("urls") or {}).values())
    if a.get("approved"):
        seen |= set((a["approved"].get("urls") or {}).values())
    return {u.split("?")[0] for u in seen if isinstance(u, str)}


def token_state(token: str) -> str:
    """"ok", "expired" (a real link past its days) or "unknown" (never issued, or replaced by a new one)."""
    if not token:
        return "unknown"
    for rid, a in _load().items():
        if secrets.compare_digest(a.get("token", ""), token):
            t = a.get("token_t")
            return "expired" if t and time.time() - t > link_days() * 86400 else "ok"
    return "unknown"


def run_for_token(token: str) -> str | None:
    """The run a client link is for, while the link is valid (made within link_days; older records have no date and
    count from their first check)."""
    if not token:
        return None
    for rid, a in _load().items():
        if secrets.compare_digest(a.get("token", ""), token):
            t = a.get("token_t")
            if t and time.time() - t > link_days() * 86400:
                return None
            return rid
    return None


CLIENT_LABELS = {"client_review": "Waiting for your review", "approved": "Approved", "revising": "With the agency: revising",
                 "preparing": "Being prepared by the agency"}


def client_view(v: dict, history: list | None = None) -> dict:
    """What a client sees: the stage in their words, their own comments and the agency's replies to them. Staff notes,
    the history and people's names used to go to anyone holding the link (2026-12-11); internal stage names ("Art
    director review") did too, and nothing said which round this was or what the client had decided (2026-12-12)."""
    comments = [dict(c, who="Agency") if c.get("role") != "client" else c for c in v["comments"]
                if c.get("role") == "client" or c.get("to_client")]
    hist = history or []
    rounds = sum(1 for e in hist if e.get("action") == "ad_approve")
    mine = [e for e in hist if e.get("role") == "client" or e.get("action") == "client_recorded"]
    last = mine[-1] if mine else None
    stage = v["stage"]
    key = stage if stage in ("client_review", "approved") else ("revising" if rounds else "preparing")
    return {"stage": stage, "label": CLIENT_LABELS[key], "changed_since_approval": v["changed_since_approval"],
            "before": v["before"], "versions": v["versions"], "comments": comments, "history": [], "people": {},
            "approved": {"t": v["approved"]["t"], "by": v["approved"]["by"]} if v.get("approved") else None,   # the client's own name
            "open_comments": sum(1 for c in comments if not c.get("resolved") and c.get("role") == "client"),
            "round": max(rounds, 1),
            "decision": {"action": "approved" if last["action"] in ("client_approve", "client_recorded") else "changes",
                         "t": last["t"]} if last and last["action"] != "reopen" else None}


def ensure(rid: str) -> dict:
    """Create the record (and its client link) on first use."""
    with _lock:
        d = _load()
        if rid not in d:
            d[rid] = _blank(rid)
            _save(d)
        return d[rid]
