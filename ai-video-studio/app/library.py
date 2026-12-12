"""Library titles: what a job is, in words a person uses ("grey key box · Storyboard · Shot 2"), instead of the raw
model prompt. Library tiles showed "The opening frame of a film shot, one single photograph, no text: …" for every
storyboard still, so nothing could be told apart or found (2026-12-12).
"""
import json
import re
import threading

from . import store

_lock = threading.Lock()
_cache: dict = {"key": None, "index": {}}

SOURCES = {"review": "Sign-off", "amazon_listing": "Listing", "amazon_aplus": "A+ page", "social_ads": "Social ad", "ad_batch": "Ad batch",
           "storyboard_film": "Storyboard", "product_launch": "Product launch", "social_3cut": "Social 3-cut",
           "localise_talk": "Talking video", "youtube_edit": "YouTube edit", "presenter": "Presenter", "dance": "Dance"}


def _key_label(key: str) -> str:
    if key == "life":
        return "Scene"
    m = re.fullmatch(r"step(\d)", key or "")
    if m:
        return f"Step {int(m.group(1)) + 1}"
    return (key or "").replace("_", " ").capitalize()


def _bare(name: str | None) -> str:
    return re.sub(r"^(a|an|the)\s+", "", (name or "").strip(), flags=re.I)[:40]


def _index() -> dict:
    """job id or asset id -> (run id, recipe, product, label), from the newest runs; rebuilt only when a run changes."""
    with store.conn() as c:
        key = tuple(c.execute("select count(*), max(updated_at) from runs").fetchone())
        if key == _cache["key"]:
            return _cache["index"]
        rows = c.execute("select id, recipe, fields, outputs from runs order by created_at desc limit 80").fetchall()
    idx: dict = {}
    # the template that made a picture names it; a sign-off of it comes after (a clip sent for sign-off read
    # "mug · Storyboard · Shot 2 clip · Sign-off · Video", 2026-12-12)
    rows = [r for r in rows if r["recipe"] != "review"] + [r for r in rows if r["recipe"] == "review"]
    for r in rows:
        try:
            f = json.loads(r["fields"] or "{}")
        except ValueError:
            continue
        info = lambda label: {"run": r["id"], "recipe": r["recipe"], "product": _bare(f.get("product_name")), "label": label}
        for k, t in (f.get("_takes") or {}).items():
            for x in (t.get("jobs") or []) + (t.get("assets") or []):
                idx.setdefault(x, info(_key_label(k)))
        for k, a in (f.get("_scenes") or {}).items():
            idx.setdefault(a, info(_key_label(k)))
        for i, sh in enumerate(f.get("_shots") or []):
            if not isinstance(sh, dict):
                continue
            for a in [sh.get("key")] + list(sh.get("takes") or []):
                if a:
                    idx.setdefault(a, info(f"Shot {i + 1}"))
            for v in sh.get("videos") or []:
                if isinstance(v, dict) and v.get("job"):
                    idx.setdefault(v["job"], info(f"Shot {i + 1} clip"))
        if r["recipe"] == "review":
            for o in json.loads(r["outputs"] or "[]") if "outputs" in r.keys() else []:
                for k in ("job", "asset"):
                    if o.get(k):
                        idx.setdefault(o[k], info(o.get("label") or "Sign-off"))
        for x in f.get("_ad_scenes") or []:
            for k in ("asset", "job"):
                if x.get(k):
                    idx.setdefault(x[k], info("Ad scene"))
    with _lock:
        _cache["key"], _cache["index"] = key, idx
    return idx


def run_of(job: dict) -> dict | None:
    """The run a job's result belongs to, if a template or a sign-off made it."""
    idx = _index()
    return idx.get(((job.get("inputs") or {}).get("result_asset") or {}).get("id") or "") or idx.get(job["id"])


def signoff_of(rid: str | None, records: dict | None = None) -> dict | None:
    """Where the run stands in sign-off, read-only: the stage and, once approved, who and when."""
    from . import approvals
    if not rid:
        return None
    a = (records if records is not None else approvals.records()).get(rid)
    if not a:
        return None
    ap = a.get("approved") or {}
    return {"stage": a.get("stage"), "label": approvals.LABELS.get(a.get("stage"), ""), "by": ap.get("by"), "t": ap.get("t")}


def titled(jobs: list[dict]) -> list[dict]:
    """Each job with a "title" (and "run"/"recipe" when a template made it, and its sign-off when it has one)."""
    from . import approvals
    idx = _index()
    recs = approvals.records()
    for j in jobs:
        p, inp = j.get("params") or {}, j.get("inputs") or {}
        # the picture first: a template files its pictures by asset, a sign-off by job
        hit = idx.get((inp.get("result_asset") or {}).get("id") or "") or idx.get(j["id"])
        if hit:
            j["title"] = " · ".join(x for x in (hit["product"], SOURCES.get(hit["recipe"], hit["recipe"]), hit["label"]) if x)
            j["run"], j["recipe"] = hit["run"], hit["recipe"]
            so = signoff_of(hit["run"], recs)
            if so:
                j["signoff"] = so
        else:
            words = (p.get("user_prompt") or p.get("prompt") or p.get("instruction") or p.get("text") or "").strip()
            j["title"] = re.sub(r"\s+", " ", words)[:120]
    return jobs
