"""Canvas: a free board where pictures, prompts and generations sit as cards joined by lines, so a person can
try ideas side by side and branch from any result (the way FLORA and Figma boards are used).

A canvas is one JSON file: its cards ("nodes") with their place and settings, and the lines ("edges") from one
card's result into another card's input. Generating goes through the studio's own image and video jobs, so the
same models, costs, checks and library apply; a card only keeps the ids of the jobs it started.
"""
import json
import threading
import time
import uuid

from . import assets, store
from .config import DATA

DIR = DATA / "canvases"
_lock = threading.Lock()

KINDS = {
    "text": "Text",                 # words that flow into a generation's prompt
    "image": "Image",               # a picture from the computer or the library
    "gen_image": "Generate image",  # prompt + reference pictures -> pictures
    "edit_image": "Edit image",     # one picture + an instruction -> the picture changed
    "upscale": "Upscale",           # one picture -> a bigger one
    "gen_video": "Generate video",  # prompt + optional first frame -> a clip
    "voice": "Voiceover",           # a script -> speech
    "music": "Music",               # a description -> a music bed
    "sfx": "Sound effect",          # a description -> a sound
    "sound_mix": "Add sound",       # one clip + voices, music, effects -> the clip with its sound, mixed here
    "talking": "Talking person",   # one photo + words (or a voiceover) -> the person saying them
    "ad_set": "Ad set",             # a picture -> feed 1:1, feed 4:5 and story 9:16 ads, checked, arranged by hand after
}
PICTURE = {"image", "gen_image", "edit_image", "upscale"}     # cards that hand on a picture
SOUND = {"voice", "music", "sfx"}                              # cards that hand on a sound
CLIP = {"gen_video", "sound_mix", "talking"}                              # cards that hand on a clip
RUNS = {"gen_image", "edit_image", "upscale", "gen_video", "voice", "music", "sfx", "sound_mix", "ad_set", "talking"}
# what a line may carry into each kind of card
TAKES = {"gen_image": {"text"} | PICTURE, "edit_image": {"text"} | PICTURE, "upscale": PICTURE,
         "gen_video": {"text"} | PICTURE, "voice": {"text"}, "music": {"text"}, "sfx": {"text"},
         "sound_mix": {"gen_video", "talking"} | SOUND, "ad_set": {"text"} | PICTURE, "talking": {"text", "voice"} | PICTURE}
MAX_NODES = 300


def _path(cid: str):
    if not cid.startswith("cv_") or not cid[3:].isalnum():
        raise KeyError(cid)
    return DIR / f"{cid}.json"


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def all_canvases() -> list[dict]:
    DIR.mkdir(parents=True, exist_ok=True)
    out = []
    for p in DIR.glob("cv_*.json"):
        c = json.loads(p.read_text())
        out.append({"id": c["id"], "name": c["name"], "updated": c["updated"], "cards": len(c["nodes"])})
    return sorted(out, key=lambda c: c["updated"], reverse=True)


def create(name: str) -> dict:
    DIR.mkdir(parents=True, exist_ok=True)
    c = {"id": "cv_" + uuid.uuid4().hex[:10], "name": name.strip()[:60] or "Untitled canvas", "rev": 1,
         "created": _now(), "updated": _now(), "nodes": [], "edges": [], "view": {"x": 0, "y": 0, "z": 1}}
    _path(c["id"]).write_text(json.dumps(c))
    return c


def get(cid: str) -> dict:
    p = _path(cid)
    if not p.exists():
        raise KeyError(cid)
    return json.loads(p.read_text())


def delete(cid: str) -> None:
    _path(cid).unlink(missing_ok=True)


def _coord(v, default: float = 0.0) -> float:
    """A position on the board: a finite number within reach. "nan" or 1e999 was saved as is, and every later read of
    the board failed, since JSON has no NaN or Infinity (2026-12-11)."""
    import math
    try:
        f = float(v if v is not None else default)
    except (TypeError, ValueError):
        return default
    return default if not math.isfinite(f) else max(-1e6, min(1e6, f))


def clean(doc: dict) -> tuple[list, list]:
    """Cards and lines as sent by the page, kept to known kinds and fields; lines only where they make sense."""
    nodes, seen = [], set()
    for n in (doc.get("nodes") or [])[:MAX_NODES]:
        if not isinstance(n, dict) or n.get("type") not in KINDS or not str(n.get("id", "")).isalnum():
            continue
        d = n.get("data") if isinstance(n.get("data"), dict) else {}
        keep = {k: d[k] for k in ("text", "prompt", "asset", "aspect", "count", "duration", "ratio", "pick", "jobs", "title",
                                  "scale", "voice", "product_name", "ad_headline", "ad_sub", "ad_cta", "ad_offer",
                                  "background") if k in d}
        if keep.get("background") not in (None, "keep", "redraw"):
            keep.pop("background")
        if "text" in keep:
            keep["text"] = str(keep["text"])[:3000]
        if "prompt" in keep:
            keep["prompt"] = str(keep["prompt"])[:3000]
        nodes.append({"id": n["id"], "type": n["type"], "x": _coord(n.get("x")), "y": _coord(n.get("y")), "data": keep})
        seen.add(n["id"])
    kind = {n["id"]: n["type"] for n in nodes}
    edges, pairs = [], set()
    for e in doc.get("edges") or []:
        a, b = (e or {}).get("from"), (e or {}).get("to")
        if a in seen and b in seen and a != b and kind[a] in TAKES.get(kind[b], ()) and (a, b) not in pairs:
            edges.append({"from": a, "to": b})
            pairs.add((a, b))
    return nodes, edges


def save(cid: str, doc: dict, rev: int) -> dict:
    """Save the whole board. A save made from an older copy (another tab) is refused, never merged silently."""
    with _lock:
        c = get(cid)
        if rev != c["rev"]:
            raise ValueError("This canvas was changed in another window. Reload it to see the latest.")
        nodes, edges = clean(doc)
        old_jobs = {n["id"]: n["data"].get("jobs") for n in c["nodes"]}
        for n in nodes:                          # the server decides which jobs a card started
            if old_jobs.get(n["id"]):
                n["data"]["jobs"] = old_jobs[n["id"]]
            else:
                n["data"].pop("jobs", None)
        v = doc.get("view") or {}
        c.update(nodes=nodes, edges=edges, rev=c["rev"] + 1, updated=_now(),
                 name=str(doc.get("name") or c["name"])[:60],
                 view={"x": _coord(v.get("x")), "y": _coord(v.get("y")), "z": min(3, max(0.2, _coord(v.get("z"), 1)))})
        _path(cid).write_text(json.dumps(c))
        return c


def add_jobs(cid: str, nid: str, job_ids: list[str]) -> dict:
    with _lock:
        c = get(cid)
        n = next((n for n in c["nodes"] if n["id"] == nid), None)
        if not n:
            raise KeyError(nid)
        n["data"]["jobs"] = (n["data"].get("jobs") or []) + job_ids
        c["rev"] += 1
        c["updated"] = _now()
        _path(cid).write_text(json.dumps(c))
        return c


def results(n: dict) -> list[dict]:
    """What a generation card made, newest first: each job's state and its picture or clip."""
    out = []
    for jid in reversed(n["data"].get("jobs") or []):
        if jid.startswith("run_"):                # an ad set is a template run: its three ads
            from . import recipes
            try:
                run = recipes.get_run(jid)
            except KeyError:
                continue
            ads = [{"label": o["label"], "url": o["url"], "slot": o["slot"],
                    "warn": len([c for c in o.get("checks") or [] if c.get("level") == "warn"])}
                   for o in run["outputs"] if o.get("slot") and not o["slot"].endswith("_b")]
            out.append({"job": jid, "run": jid, "kind": "ads", "ads": ads, "error": run.get("error"),
                        "status": {"done": "succeeded", "failed": "failed"}.get(run["status"], run["status"])})
            continue
        j = store.get_job(jid)
        if not j:
            continue
        r = {"job": jid, "status": j["status"], "error": j.get("error")}
        a = (j.get("inputs") or {}).get("result_asset")
        if a:
            r.update(asset=a["id"], url=a["url"], kind="audio" if a.get("kind") == "audio" or j["task_type"] in ("tts", "music", "sfx") else "image")
        elif j["status"] == "succeeded" and j.get("output_path"):
            r.update(url=f"/files/outputs/{j['output_path']}", kind="video",
                     thumb=f"/files/outputs/{j['inputs']['thumb']}" if (j.get("inputs") or {}).get("thumb") else None)
        out.append(r)
    return out


def live(c: dict) -> dict:
    """The canvas with each generation card's results looked up now."""
    for n in c["nodes"]:
        if n["type"] in RUNS:
            n["results"] = results(n)
        elif n["type"] == "image" and n["data"].get("asset"):
            try:
                n["data"]["url"] = assets.get(n["data"]["asset"])["url"]
            except Exception:  # noqa: BLE001 - a picture deleted from the library: the card asks for another
                n["data"].pop("asset", None)
    return c


def output(c: dict, nid: str) -> dict | None:
    """What a card hands on along a line: a picture or a sound (an asset), or a clip (the job that made it).
    For a card that generates, the result picked on it, else the newest finished one. None: nothing yet."""
    n = next((n for n in c["nodes"] if n["id"] == nid), None)
    if not n:
        return None
    if n["type"] == "image":
        return {"kind": "image", "asset": n["data"]["asset"]} if n["data"].get("asset") else None
    if n["type"] not in RUNS:
        return None
    done = [r for r in results(n) if r["status"] == "succeeded" and (r.get("asset") or r.get("kind") == "video")]
    key = lambda r: r.get("asset") or r["job"]
    pick = n["data"].get("pick")
    r = next((r for r in done if key(r) == pick), None) or (done[0] if done else None)
    if not r:
        return None
    return {"kind": "video", "job": r["job"]} if r["kind"] == "video" else {"kind": r["kind"], "asset": r["asset"]}


def output_asset(c: dict, nid: str) -> str | None:
    o = output(c, nid)
    return (o or {}).get("asset")


def inputs(c: dict, nid: str) -> dict:
    """Everything joined into a card: the prompt (the joined text cards' words, then its own), the pictures,
    the sounds and the clips; and the cards it still waits for (busy: still generating)."""
    n = next(n for n in c["nodes"] if n["id"] == nid)
    words, pics, sounds, clips, missing, made = [], [], [], [], [], []
    by_id = {x["id"]: x for x in c["nodes"]}
    for e in c["edges"]:
        if e["to"] != nid:
            continue
        src = by_id[e["from"]]
        if src["type"] == "text":
            if (src["data"].get("text") or "").strip():
                words.append(src["data"]["text"].strip())
            continue
        o = output(c, src["id"])
        if not o:
            busy = any(r["status"] not in ("succeeded", "failed", "cancelled") for r in results(src)) if src["type"] in RUNS else False
            missing.append({"card": src["data"].get("title") or KINDS[src["type"]], "busy": busy})
        elif o["kind"] == "image":
            pics.append(o["asset"])
            if src["type"] != "image":
                made.append(o["asset"])            # generated here, not a photo someone brought
        elif o["kind"] == "audio":
            sounds.append({"asset": o["asset"], "kind": {"voice": "voice", "music": "music"}.get(src["type"], "sfx")})
        else:
            clips.append(o["job"])
    own = (n["data"].get("prompt") or n["data"].get("text") or "").strip()
    prompt = " ".join(words + ([own] if own else []))
    for a in pics + [x["asset"] for x in sounds]:
        assets.get(a)                            # a picture or sound deleted from the library fails here, not at the vendor
    return {"prompt": prompt, "pictures": pics, "sounds": sounds, "clips": clips, "waiting": missing, "made": made}
