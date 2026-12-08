"""Quality numbers: how often a generated picture can be used as it comes, and what a usable picture costs.

Every picture event is appended to data/events.jsonl (made, used, fixed, undone, reported, reviewed). The
dashboard reads them back. Experiments make the same scene two ways, the studio way (product card, lessons,
person reference) and the plain way (product photo and the step, as a general tool would), and a person
judges the pictures without knowing which way made which.
"""
import json
import random
import threading
import time
import uuid

from . import assets, lessons, store
from .config import DATA

PATH = DATA / "events.jsonl"
EXP = DATA / "experiments.json"
_lock = threading.Lock()        # the event log
_exp_lock = threading.Lock()    # experiments.json (separate: an update may log events)


def log(kind: str, **kw) -> None:
    """Record one event. Never raises: numbers must not break the work they measure."""
    try:
        line = json.dumps({"t": time.time(), "kind": kind, **{k: v for k, v in kw.items() if v is not None}}, ensure_ascii=False)
        with _lock, PATH.open("a") as fh:
            fh.write(line + "\n")
    except Exception:  # noqa: BLE001
        pass


def events() -> list[dict]:
    try:
        lines = PATH.read_text().splitlines()
    except FileNotFoundError:
        return []
    out = []
    for ln in lines:
        try:
            out.append(json.loads(ln))
        except ValueError:
            continue
    return out


def job_credits(job_id: str | None) -> float:
    j = store.get_job(job_id) if job_id else None
    return float((j or {}).get("est_credits") or 0)


# ---------------------------------------------------------------- the dashboard

def summary(since: float = 0) -> dict:
    ev = [e for e in events() if e["t"] >= since and e.get("source") != "experiment"]
    slots: dict[tuple, dict] = {}
    reported = {e["asset"] for e in ev if e["kind"] == "reported" and e.get("asset")}
    failed_review = {}
    for e in ev:
        if e["kind"] == "reviewed" and e.get("asset"):
            failed_review[e["asset"]] = e.get("verdict") == "fail"
    credits = 0.0
    for e in ev:
        credits += float(e.get("credits") or 0)
        if not e.get("rid") or not e.get("key"):
            continue
        s = slots.setdefault((e["rid"], e["key"]), {"made": [], "fixes": 0, "undos": 0, "in_use": None, "failed_jobs": 0})
        if e["kind"] == "made":
            s["made"].append(e["asset"])
            if e.get("used"):
                s["in_use"] = e["asset"]
        elif e["kind"] == "failed":
            s["failed_jobs"] += 1
        elif e["kind"] == "used":
            s["in_use"] = e["asset"]
        elif e["kind"] == "fixed":
            s["fixes"] += 1
            s["in_use"] = e.get("asset") or s["in_use"]
        elif e["kind"] == "undone":
            s["undos"] += 1
            s["in_use"] = e.get("asset") or s["in_use"]

    def usable(a):
        return a and a not in reported and not failed_review.get(a)

    pics = [s for s in slots.values() if s["made"]]
    first_ok = [s for s in pics if s["in_use"] == s["made"][0] and s["fixes"] == 0 and usable(s["in_use"])]
    ok = [s for s in pics if usable(s["in_use"])]
    n = len(pics)
    return {
        "pictures": n,
        "first_try_rate": round(len(first_ok) / n, 3) if n else None,
        "usable_rate": round(len(ok) / n, 3) if n else None,
        "tries_per_picture": round(sum(len(s["made"]) + s["failed_jobs"] for s in pics) / n, 2) if n else None,
        "fixes_per_picture": round(sum(s["fixes"] for s in pics) / n, 2) if n else None,
        "credits": round(credits, 1),
        "credits_per_usable": round(credits / len(ok), 1) if ok else None,
        "mistakes": mistakes(ev),
        "lesson_effect": lesson_effect(ev),
    }


def _titles() -> dict:
    return {x["id"]: x["title"] for x in lessons.applicable(None) + lessons.reported()}


def mistakes(ev: list[dict]) -> list[dict]:
    """What went wrong most often: failed review checks and people's reports."""
    titles, count = _titles(), {}
    for e in ev:
        if e["kind"] == "reviewed":
            for cid in e.get("failed") or []:
                t = titles.get(cid) or ("Product fact" if cid.startswith("fact-") else "Never show" if cid.startswith("avoid-")
                                        else "Same person and setting" if cid == "same-person" else cid)
                count[t] = count.get(t, 0) + 1
        elif e["kind"] == "reported":
            t = titles.get(e.get("lesson")) or e.get("problem") or "Reported"
            count[t] = count.get(t, 0) + 1
    return [{"title": t, "count": c} for t, c in sorted(count.items(), key=lambda x: -x[1])][:10]


def lesson_effect(ev: list[dict]) -> list[dict]:
    """For each reported lesson: how many reviewed pictures since it was added still made the mistake."""
    out = []
    for x in lessons.reported():
        after = [e for e in ev if e["kind"] == "reviewed" and e["t"] >= x.get("created", 0) and x["id"] in (e.get("asked") or [])]
        bad = sum(1 for e in after if x["id"] in (e.get("failed") or []))
        out.append({"title": x["title"], "since": x.get("created"), "checked": len(after), "failed": bad})
    return out


# ---------------------------------------------------------------- experiments

def _load_exp() -> list[dict]:
    try:
        return json.loads(EXP.read_text())
    except (FileNotFoundError, ValueError):
        return []


def _save_exp(items: list[dict]) -> None:
    EXP.write_text(json.dumps(items, indent=1, ensure_ascii=False))


def new_experiment(rid: str, keys: list[str], per_arm: int, jobs: list[dict]) -> dict:
    """jobs: [{job, key, arm}] already submitted."""
    exp = {"id": "ex_" + uuid.uuid4().hex[:8], "rid": rid, "keys": keys, "per_arm": per_arm, "created": time.time(),
           "items": [{"n": i, "job": j["job"], "key": j["key"], "arm": j["arm"], "asset": None, "status": "making",
                      "usable": None, "why": ""} for i, j in enumerate(jobs)]}
    with _exp_lock:
        items = _load_exp()
        items.append(exp)
        _save_exp(items)
    return exp


def get_experiment(eid: str) -> dict | None:
    return next((x for x in _load_exp() if x["id"] == eid), None)


def update_experiment(eid: str, fn) -> dict:
    with _exp_lock:
        items = _load_exp()
        exp = next((x for x in items if x["id"] == eid), None)
        if not exp:
            raise KeyError(eid)
        fn(exp)
        _save_exp(items)
    return exp


def judge(eid: str, n: int, usable: bool, why: str = "") -> dict:
    def fn(exp):
        it = next((i for i in exp["items"] if i["n"] == n), None)
        if not it or not it["asset"]:
            raise ValueError("That picture isn't ready.")
        it["usable"], it["why"] = bool(usable), (why or "")[:200]
    return update_experiment(eid, fn)


def view(exp: dict) -> dict:
    """Pictures in a fixed shuffled order with the way they were made hidden until all are judged."""
    items = [dict(i) for i in exp["items"]]
    random.Random(exp["id"]).shuffle(items)
    ready = [i for i in items if i["asset"]]
    done = bool(ready) and all(i["usable"] is not None for i in ready) and all(i["status"] != "making" for i in items)
    for i in items:
        try:
            i["url"] = assets.get(i["asset"])["url"] if i["asset"] else None
        except Exception:  # noqa: BLE001
            i["url"] = None
        if not done:
            i.pop("arm", None)
        i.pop("job", None)
    res = None
    if done:
        res = {}
        for arm in ("studio", "plain"):
            a = [i for i in exp["items"] if i["arm"] == arm and i["asset"] and not i.get("copy_of")]
            res[arm] = {"pictures": len(a), "usable": sum(1 for i in a if i["usable"]),
                        "rate": round(sum(1 for i in a if i["usable"]) / len(a), 3) if a else None}
    return {"id": exp["id"], "rid": exp["rid"], "keys": exp["keys"], "per_arm": exp["per_arm"], "created": exp["created"],
            "items": items, "revealed": done, "result": res, "copies": sum(1 for i in exp["items"] if i.get("copy_of")),
            "judged": sum(1 for i in ready if i["usable"] is not None), "ready": len(ready)}


def experiments() -> list[dict]:
    return [view(x) for x in sorted(_load_exp(), key=lambda x: -x["created"])]


def review_event(asset_id: str, result: dict | None, asked: list[str] | None = None) -> None:
    if not result or not result.get("verdict"):
        return
    log("reviewed", asset=asset_id, verdict=result["verdict"], by=result.get("by"),
        failed=[c["id"] for c in result.get("checks", []) if not c.get("ok")],
        asked=asked or [c["id"] for c in result.get("checks", [])])

