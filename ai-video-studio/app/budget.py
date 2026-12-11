"""Monthly spending limits: for the whole studio, each project and each person, set by an admin.

A paid job is stopped before anything is sent when it would take one of them past its limit this month (what
was spent, plus jobs still running, plus this one's estimate). Close to a limit (80% by default) the cost panel
warns. A limit of 0 means none. Kept in <data>/budgets.json.
"""
import json
import threading
import time

from . import store
from .config import DATA

PATH = DATA / "budgets.json"
_lock = threading.Lock()
DEFAULTS = {"monthly_usd": 0.0, "project_usd": 0.0, "person_usd": 0.0, "projects": {}, "warn_at": 0.8}


class OverBudget(ValueError):
    """A ValueError, so the job card shows it like any other reason a job didn't run."""


def settings() -> dict:
    from . import safefile
    try:
        d = safefile.read(PATH, {})
    except safefile.Unreadable:
        return {**DEFAULTS, "updated": None, "by": None, "damaged": True}
    out = {**DEFAULTS, **{k: d[k] for k in DEFAULTS if k in d}}
    out["projects"] = {store.project_code(k): float(v) for k, v in (out.get("projects") or {}).items() if store.project_code(k) and float(v) >= 0}
    return out | {"updated": d.get("updated"), "by": d.get("by")}


def save(changes: dict, by: str = "") -> dict:
    with _lock:
        cur = {k: v for k, v in settings().items() if k in DEFAULTS}
        for k in ("monthly_usd", "project_usd", "person_usd"):
            if k in changes and changes[k] is not None:
                cur[k] = max(0.0, float(changes[k]))
        if changes.get("warn_at") is not None:
            cur["warn_at"] = min(1.0, max(0.1, float(changes["warn_at"])))
        if changes.get("projects") is not None:
            cur["projects"] = {store.project_code(k): max(0.0, float(v)) for k, v in changes["projects"].items() if store.project_code(k)}
        from . import safefile
        safefile.write(PATH, {**cur, "updated": time.time(), "by": by})
    return settings()


def _month() -> str:
    return time.strftime("%Y-%m", time.gmtime())


def _spent(exclude_job: str = "") -> list[dict]:
    """This month's money, as (project, person, usd) rows: what was charged, plus paid jobs still under way."""
    m = _month()
    rows = [{"project": store.project_code(r["project_code"]), "who": r["user_name"] or "", "usd": r["cost_usd"] or 0.0}
            for r in store.usage_rows() if (r["created_at"] or "").startswith(m)]
    for j in store.list_jobs(500):
        if j["status"] in ("queued", "running") and j["id"] != exclude_job and (j.get("est_usd") or 0) > 0 \
                and (j.get("created_at") or "").startswith(m):
            rows.append({"project": store.project_code(j.get("project_code")), "who": j.get("user_name") or "", "usd": j["est_usd"]})
    return rows


def _limits(s: dict, project: str, who: str) -> list[tuple[str, str, float, callable]]:
    out = []
    if s["monthly_usd"]:
        out.append(("studio", "The studio", s["monthly_usd"], lambda r: True))
    lim = s["projects"].get(project) if project in s["projects"] else s["project_usd"]
    # work with no project code counts as one project of its own: leaving the code blank used to skip every project
    # limit (2026-12-11)
    if lim:
        out.append(("project", f"Project {project}" if project else "Work with no project code", lim,
                    lambda r: (r["project"] or "") == (project or "")))
    if who and s["person_usd"]:
        out.append(("person", who, s["person_usd"], lambda r: r["who"] == who))
    return out


def check(usd: float, project: str = "", who: str = "", exclude_job: str = "") -> None:
    """OverBudget when spending usd more would take the studio, the project or the person past this month's limit.
    A paid job whose price isn't known (usd None or 0) used to pass every limit; it is now stopped once a limit is
    already used up (2026-12-11)."""
    usd = max(0.0, float(usd or 0))
    s = settings()
    if s.get("damaged"):                               # a damaged budget file stops paid work rather than lifting limits
        raise OverBudget("The budget settings file is damaged, so paid work is paused. Nothing was sent. "
                         "An admin can save the budgets again under Spend.")
    rows = _spent(exclude_job)
    for kind, name, lim, keep in _limits(s, store.project_code(project), who or ""):
        used = sum(r["usd"] for r in rows if keep(r))
        if used + usd > lim + 1e-9 or (usd == 0 and used >= lim - 1e-9):
            add = f"about ${usd:.2f}" if usd else "an amount the provider doesn't publish"
            raise OverBudget(f"{name} has ${used:.2f} of its ${lim:.2f} monthly budget used; this would add {add}. "
                             "Nothing was sent. An admin can raise the budget under Spend.")


def check_job(job: dict) -> None:
    check(job.get("est_usd") or 0, job.get("project_code") or "", job.get("user_name") or "", job["id"])


def status() -> dict:
    """This month against each limit, for the cost panel: used, limit, share, and whether it is near or over."""
    s = settings()
    rows = _spent()
    def line(kind, name, lim, keep):
        used = round(sum(r["usd"] for r in rows if keep(r)), 2)
        share = used / lim if lim else 0
        return {"kind": kind, "name": name, "used": used, "limit": lim, "share": round(share, 3),
                "state": "over" if share >= 1 else "near" if share >= s["warn_at"] else "ok"}
    out = []
    if s["monthly_usd"]:
        out.append(line("studio", "The studio", s["monthly_usd"], lambda r: True))
    projects = sorted({r["project"] for r in rows if r["project"]} | set(s["projects"]))
    for p in projects:
        lim = s["projects"].get(p, s["project_usd"])
        if lim:
            out.append(line("project", f"Project {p}", lim, lambda r, p=p: r["project"] == p))
    if s["person_usd"]:
        for w in sorted({r["who"] for r in rows if r["who"]}):
            out.append(line("person", w, s["person_usd"], lambda r, w=w: r["who"] == w))
    return {"month": _month(), "settings": s, "lines": out,
            "warnings": [l for l in out if l["state"] != "ok"]}
