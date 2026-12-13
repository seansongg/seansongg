"""Money and rules: usage, spend, budget, policy, the outside-services log, who is signed in."""
import time
import csv
import io

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from .. import recipes, store
from .. import audit, auth, budget, egress, notify

api = APIRouter()


@api.get("/api/usage.csv")
def usage_csv():
    rows = store.usage_rows()
    buf = io.StringIO()
    cols = ["event_id", "created_at", "job_id", "user_name", "project_code", "provider", "model",
            "task_type", "output_seconds", "credits", "cost_usd", "status"]
    w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    w.writeheader()
    w.writerows({k: recipes.cell(v) for k, v in dict(r).items()} for r in rows)
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": "attachment; filename=usage_events.csv"})


@api.get("/api/usage")
def usage():
    return store.usage_rows()


@api.get("/api/spend")
def spend(request: Request):
    """Totals for the cost panel: overall, by month, model, task and project, plus money lost
    on rejected jobs (vendors charge for moderation failures)."""
    rows = store.usage_rows()
    def group(key):
        out: dict[str, dict] = {}
        for r in rows:
            k = key(r) or "—"
            g = out.setdefault(k, {"key": k, "jobs": 0, "credits": 0.0, "usd": 0.0, "seconds": 0.0})
            g["jobs"] += 1
            g["credits"] += r["credits"] or 0
            g["usd"] += r["cost_usd"] or 0
            if r["status"] == "succeeded":
                g["seconds"] += r["output_seconds"] or 0
        return sorted(out.values(), key=lambda g: -g["usd"])
    wasted = [r for r in rows if r["status"] != "succeeded" and (r["credits"] or 0) > 0]
    total = sum(r["cost_usd"] or 0 for r in rows)
    month = time.strftime("%Y-%m", time.gmtime())
    mrows = [r for r in rows if (r["created_at"] or "").startswith(month)]
    paid_ok = sum(1 for r in rows if r["status"] == "succeeded" and (r["cost_usd"] or 0) > 0)
    # work done on this computer at no cost (edits, renders, face hiding, imports): the "editing is free" in numbers
    local = [j for j in store.list_jobs(5000) if j.get("provider") == "local" and j["status"] == "succeeded"]
    return {
        "month": {"key": month, "usd": round(sum(r["cost_usd"] or 0 for r in mrows), 2), "jobs": len(mrows),
                  "wasted_usd": round(sum(r["cost_usd"] or 0 for r in mrows if r["status"] != "succeeded"), 2)},
        "per_result_usd": round(total / paid_ok, 2) if paid_ok else None,
        "free": {"jobs": len(local), "seconds": round(sum(j.get("est_seconds") or 0 for j in local), 1)},
        # each person's spending is for admins: everyone signed in could read everyone's (2026-12-12)
        "by_person": group(lambda r: r["user_name"]) if _sees_people(request) else [],
        "total_usd": round(total, 2),
        "total_credits": sum(r["credits"] or 0 for r in rows),
        "jobs": len(rows),
        "succeeded": sum(r["status"] == "succeeded" for r in rows),
        "wasted_usd": round(sum(r["cost_usd"] or 0 for r in wasted), 2),
        "by_month": sorted(group(lambda r: r["created_at"][:7]), key=lambda g: g["key"]),
        "by_model": group(lambda r: r["model"]),
        "by_task": group(lambda r: r["task_type"]),
        "by_project": group(lambda r: r["project_code"]),
    }


# ---------- who is signed in; what has gone to outside AI services, and the rules for it ----------
@api.get("/api/me")
def who_am_i(request: Request):
    return auth.me(request)


@api.get("/api/egress")
def egress_log(limit: int = 300):
    """Every request to an outside AI service: when, which, for what, which files, who; and the rules."""
    return {"policy": egress.policy(), "log": egress.log(max(1, min(limit, 2000)))}


class PolicyReq(BaseModel):
    external_generation: bool | None = None
    claude: bool | None = None
    faces_external: bool | None = None
    openai: bool | None = None


@api.put("/api/policy")
def put_policy(req: PolicyReq, request: Request):
    auth.require(request, "admin")
    u = getattr(request.state, "user", None)
    ch = req.model_dump(exclude_none=True)
    out = egress.set_policy(ch, (u or {}).get("email", ""))
    audit.log("rules", "Outside-AI rules: " + ", ".join(f"{k} = {'on' if v else 'off'}" for k, v in ch.items()), audit.who_of(request))
    return out


def _sees_people(request: Request) -> bool:
    if auth.mode() == "off":
        return True
    u = getattr(request.state, "user", None)
    return bool(u and "admin" in u["roles"])


@api.get("/api/audit")
def audit_log(request: Request, kind: str | None = None, limit: int = 300):
    """Who changed what: sign-offs, client links, budgets, rules, brand kits, the AI label, lessons. Admins."""
    auth.require(request, "admin")
    return {"kinds": list(audit.KINDS), "entries": audit.entries(kind, max(1, min(1000, limit)))}


class NotifyReq(BaseModel):
    url: str = Field("", max_length=500)
    events: list[str] = Field(default_factory=list, max_length=10)
    base: str = Field("", max_length=200)


@api.get("/api/notify")
def get_notify(request: Request):
    """Where the studio says it is someone's turn (an incoming webhook). Admins."""
    auth.require(request, "admin")
    return {**notify.settings(), "all_events": notify.EVENTS}


@api.put("/api/notify")
def put_notify(req: NotifyReq, request: Request):
    auth.require(request, "admin")
    try:
        out = notify.save(req.url, req.events, req.base)
    except ValueError as e:
        raise HTTPException(400, str(e))
    audit.log("rules", "Notifications: " + ("on" if out["url"] else "off") + (f" ({', '.join(out['events'])})" if out["url"] else ""),
              audit.who_of(request))
    return {**out, "all_events": notify.EVENTS}


@api.post("/api/notify/test")
def test_notify(request: Request):
    auth.require(request, "admin")
    if not notify.settings()["url"]:
        raise HTTPException(400, "Save a webhook address first.")
    ok = notify.test()
    if not ok:
        raise HTTPException(502, "The webhook did not accept the test message. Check the address.")
    return {"ok": True}


@api.get("/api/budget")
def get_budget():
    """This month's spending against the studio's, each project's and each person's limit."""
    return budget.status()


class BudgetReq(BaseModel):
    monthly_usd: float | None = Field(None, ge=0, le=1_000_000)
    project_usd: float | None = Field(None, ge=0, le=1_000_000)
    person_usd: float | None = Field(None, ge=0, le=1_000_000)
    warn_at: float | None = Field(None, ge=0.1, le=1)
    projects: dict[str, float] | None = None


@api.put("/api/budget")
def put_budget(req: BudgetReq, request: Request):
    auth.require(request, "admin")
    u = getattr(request.state, "user", None)
    ch = req.model_dump(exclude_none=True)
    budget.save(ch, (u or {}).get("email", ""))
    audit.log("budget", "Budgets: " + ", ".join(f"{k} = {v}" for k, v in ch.items())[:250], audit.who_of(request))
    return budget.status()
