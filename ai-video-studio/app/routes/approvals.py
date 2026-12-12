"""Agency sign-off and the client's review link."""
import uuid

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field

from .. import approvals, assets, audit, notify, recipes, store
from .. import auth
from ..config import ROOT
from .runs import _run_or_404

api = APIRouter()


# ---------- agency sign-off ----------
def _approval_payload(run: dict, for_client: bool = False, request: Request | None = None) -> dict:
    run = recipes.refresh_guide(run)
    a = approvals.view(run)
    if for_client:
        a = approvals.client_view(a, approvals.get(run["id"]).get("history"))
    elif auth.mode() != "off":
        # the client link goes out from the art director: a maker holding it could sign off in the client's name from
        # a private window (2026-12-11)
        u = getattr(request.state, "user", None) if request else None
        if not (u and "ad" in u["roles"]):
            a["token"] = None
    if a.get("token"):
        a["link_days"] = approvals.link_days()
    outs = [{"slot": approvals._key(o), "label": o.get("label", approvals._key(o)), "url": o["url"],
             "video": o["url"].lower().endswith(".mp4"), "before": a["before"].get(approvals._key(o))}
            for o in run["outputs"] if approvals._key(o) and (o.get("asset") or o.get("job"))]
    title = (run.get("fields") or {}).get("product_name") or run["recipe"]
    out = {"run": run["id"], "recipe": run["recipe"], "title": title, "project_code": run.get("project_code"),
           "outputs": outs, "approval": a, "fingerprint": approvals.fingerprint(run)}
    if for_client:
        # the page carries the studio's own (white-label) name and the client's logo: it was a bare "Review" page
        from ..config import BRAND
        from .brand import _brand_and_logo
        kit, _ = _brand_and_logo((run.get("fields") or {}).get("brand_kit"))
        logo = None
        try:
            logo = assets.get(kit["logo"])["url"] if kit.get("logo") else None
        except HTTPException:
            pass
        out["studio"] = {"name": BRAND["name"], "accent": BRAND["accent"]}
        out["client_brand"] = {"name": kit.get("name") or "", "logo": logo}
    return out


def _title(run: dict) -> str:
    return (run.get("fields") or {}).get("product_name") or run["recipe"]


class ApprovalReq(BaseModel):
    action: str
    who: str = Field(max_length=60)
    role: str = Field(pattern="^(maker|ad|client)$")
    note: str = Field("", max_length=500)
    confirm_open: bool = False             # pass on although the client's comments are open (they are answered)


CLIENT_ONLY = ("The client decides and comments through their review link. If they approved by email or phone, "
               "the art director records it with \"Record the client's approval\".")


class Pin(BaseModel):
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)


class CommentReq(BaseModel):
    who: str = Field(max_length=60)
    role: str = Field("maker", pattern="^(maker|ad|client)$")
    text: str = Field(max_length=500)
    slot: str | None = None
    at: float | None = Field(None, ge=0, le=36000)      # the second in a video
    pin: Pin | None = None                              # the spot on a picture
    reply_to: str | None = Field(None, max_length=16)   # the comment this answers
    to_client: bool = False                             # a reply the client sees on their page


@api.get("/api/runs/{rid}/approval")
def approval_get(rid: str, request: Request):
    run = _run_or_404(rid)
    approvals.ensure(rid)
    return _approval_payload(run, request=request)


@api.post("/api/runs/{rid}/approval/link")
def approval_new_link(rid: str, request: Request):
    """A new client link (art director); the old one stops working."""
    run = _run_or_404(rid)
    auth.require(request, "ad")
    approvals.rotate(rid)
    audit.log("client link", f"New client link for {rid}; the old one stopped working", audit.who_of(request), run=rid)
    return _approval_payload(run, request=request)


@api.post("/api/runs/{rid}/approval")
def approval_act(rid: str, req: ApprovalReq, request: Request):
    run = _run_or_404(rid)
    if req.role == "client" or req.action == "client_approve":
        raise HTTPException(400, CLIENT_ONLY)
    who, role = auth.acting(request, req.who, req.role)
    try:
        approvals.act(run, req.action, who, role, req.note, confirm_open=req.confirm_open)
    except ValueError as e:
        raise HTTPException(400, str(e))
    audit.log("sign-off", f"{req.action.replace('_', ' ')} on {rid}" + (f": “{req.note[:120]}”" if req.note else ""), who, run=rid, role=role)
    notify.send(req.action, _title(run), who, rid, req.note)
    return _approval_payload(run, request=request)


@api.post("/api/runs/{rid}/approval/comments")
def approval_comment(rid: str, req: CommentReq, request: Request):
    run = _run_or_404(rid)
    if req.role == "client":
        raise HTTPException(400, CLIENT_ONLY)
    who, role = auth.acting(request, req.who, req.role)
    try:
        approvals.comment(run, who, role, req.text, req.slot, req.at, req.pin.model_dump() if req.pin else None,
                          reply_to=req.reply_to, to_client=req.to_client)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return _approval_payload(run, request=request)


class ResolveReq(BaseModel):
    who: str = Field("", max_length=60)


@api.post("/api/runs/{rid}/approval/comments/{cid}/resolve")
def approval_resolve(rid: str, cid: str, req: ResolveReq, request: Request):
    run = _run_or_404(rid)
    # with sign-in on, resolved under the signed-in name, not whatever name was typed (2026-12-12)
    who = req.who if auth.mode() == "off" else audit.who_of(request)
    try:
        approvals.resolve(run, cid, who)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return _approval_payload(run, request=request)


def _client_run(token: str) -> dict:
    rid = approvals.run_for_token(token)
    if not rid:
        raise HTTPException(404, "This review link is not valid.")
    return _run_or_404(rid)


_DEAD_LINK = """<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Review link</title><link href="/static/fonts.css" rel="stylesheet"><style>
body{margin:0;min-height:100vh;display:grid;place-items:center;background:#0d0d10;color:#ededf0;
font:16px/1.6 Geist,"Pretendard Variable","Apple SD Gothic Neo","Malgun Gothic",system-ui,sans-serif;word-break:keep-all}
main{max-width:440px;padding:32px 24px}h1{font-size:20px;margin:0 0 12px}p{margin:0 0 10px;color:#a8a8b3}</style></head>
<body><main><h1>{ko_title}</h1><p>{ko_body}</p><h1 lang="en" style="margin-top:28px">{en_title}</h1><p lang="en">{en_body}</p></main></body></html>"""


@api.get("/review/{token}")
def client_page(token: str, request: Request):
    """The client's review page. A link that has expired or was replaced gets a short page saying so, in Korean and
    English: it used to show the client raw JSON (2026-12-11)."""
    state = approvals.token_state(token)
    if state != "ok":
        expired = state == "expired"
        words = {"{ko_title}": "검토 링크가 만료되었어요" if expired else "검토 링크를 열 수 없어요",
                 "{ko_body}": "이 링크는 사용 기간이 지났어요. 담당 에이전시에 새 링크를 요청해 주세요." if expired else
                              "링크가 바뀌었거나 잘못된 주소예요. 담당 에이전시에 새 링크를 요청해 주세요.",
                 "{en_title}": "This review link has expired" if expired else "This review link can't be opened",
                 "{en_body}": "Ask your agency contact for a new link." if expired else
                              "It was replaced or the address is wrong. Ask your agency contact for a new link."}
        html = _DEAD_LINK
        for k, v in words.items():
            html = html.replace(k, v)
        return HTMLResponse(html, status_code=410 if expired else 404)
    _client_run(token)
    r = FileResponse(ROOT / "static" / "review.html")
    # its pictures load without signing in (sign-in on): only while this link is valid
    https = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    r.set_cookie(auth.COOKIE, token, httponly=True, samesite="lax", path="/files", max_age=7 * 24 * 3600, secure=https)
    return r


@api.get("/api/review/{token}")
def client_get(token: str):
    return _approval_payload(_client_run(token), for_client=True)


class ClientActReq(BaseModel):
    action: str = Field(pattern="^(client_approve|request_changes)$")
    who: str = Field(max_length=60)
    note: str = Field("", max_length=500)
    seen: str | None = Field(None, max_length=64)      # the fingerprint of what the page showed


@api.post("/api/review/{token}")
def client_act(token: str, req: ClientActReq, request: Request):
    run = _client_run(token)
    # staff signed in can't sign off in the client's name: any maker could, with the link and a typed name (2026-12-11)
    if auth.mode() != "off" and getattr(request.state, "user", None):
        raise HTTPException(403, "Signed-in staff can't sign off for the client; the client uses their link.")
    if approvals.view(run)["stage"] != "client_review":
        raise HTTPException(400, "This isn't waiting for your review right now.")
    if req.seen and req.seen != approvals.fingerprint(run):
        raise HTTPException(409, "The work changed since you opened this page. Reload to see the new version.")
    try:
        via = f"{request.client.host if request.client else ''} · {request.headers.get('user-agent', '')[:120]}"
        approvals.act(run, req.action, req.who, "client", req.note, via=via)
    except ValueError as e:
        raise HTTPException(400, str(e))
    audit.log("sign-off", f"Client: {req.action.replace('_', ' ')} on {run['id']}", f"{req.who} (client link)", run=run["id"], via=via)
    notify.send(req.action, _title(run), f"{req.who} (client)", run["id"], req.note)
    return _approval_payload(run, for_client=True)


class ClientCommentReq(BaseModel):
    who: str = Field(max_length=60)
    text: str = Field(max_length=500)
    slot: str | None = None
    at: float | None = Field(None, ge=0, le=36000)
    pin: Pin | None = None


@api.post("/api/review/{token}/comments")
def client_comment(token: str, req: ClientCommentReq):
    run = _client_run(token)
    try:
        approvals.comment(run, req.who, "client", req.text, req.slot, req.at, req.pin.model_dump() if req.pin else None)
    except ValueError as e:
        raise HTTPException(400, str(e))
    notify.send("client_comment", _title(run), f"{req.who} (client)", run["id"], req.text)
    return _approval_payload(run, for_client=True)


# ---------- a single video to sign off: a timeline edit, a canvas result, a generated clip ----------
class ReviewReq(BaseModel):
    title: str = Field("", max_length=80)


class ReviewSetReq(BaseModel):
    jobs: list[str] = Field(min_length=1, max_length=24)
    title: str = Field("", max_length=80)


@api.post("/api/review-set")
def send_pictures_for_review(req: ReviewSetReq, request: Request):
    """Pictures from the library through sign-off as one contact sheet (maker, art director, client, with pins).
    Single pictures could not be sent for sign-off at all (2026-12-12)."""
    outs = []
    for n, jid in enumerate(dict.fromkeys(req.jobs), 1):
        j = store.get_job(jid)
        res = ((j or {}).get("inputs") or {}).get("result_asset") or {}
        if not j or j["status"] != "succeeded" or not res.get("id"):
            raise HTTPException(400, "Only finished pictures can be sent for sign-off.")
        try:
            a = assets.get(res["id"])
        except HTTPException:
            raise HTTPException(400, "A picture's file is missing.") from None
        if a["kind"] != "image":
            raise HTTPException(400, "Only pictures go in a contact sheet; send a video on its own.")
        outs.append({"slot": f"pic{n}", "label": f"Picture {n}", "url": a["url"], "asset": a["id"], "job": jid})
    first = store.get_job(req.jobs[0])
    title = req.title.strip() or ((first.get("params") or {}).get("user_prompt") or "Pictures")[:80]
    now_ = store.now()
    run = {"id": "run_" + uuid.uuid4().hex[:10], "created_at": now_, "updated_at": now_, "recipe": "review",
           "status": "done", "fields": {"product_name": title, "_review_of": "pictures"}, "steps": [], "outputs": outs,
           "error": None, "project_code": first.get("project_code")}
    recipes._save(run)
    approvals.ensure(run["id"])
    audit.log("sign-off", f"{len(outs)} picture(s) sent for sign-off as {run['id']}", audit.who_of(request), run=run["id"])
    return _approval_payload(run, request=request)


@api.post("/api/jobs/{jid}/review")
def send_video_for_review(jid: str, req: ReviewReq, request: Request):
    """Put a finished video through sign-off. A newer cut of the same timeline edit becomes the next version of its
    review (the old one kept for before-and-after) instead of a second review."""
    j = store.get_job(jid)
    if not j or j["status"] != "succeeded" or not str(j.get("output_path") or "").endswith(".mp4"):
        raise HTTPException(400, "Only a finished video can be sent for review.")
    tid = (j.get("params") or {}).get("timeline")
    of = f"timeline:{tid}" if tid else f"job:{jid}"
    title = req.title.strip() or (j.get("params") or {}).get("prompt") or "Video"
    out = {"slot": "video", "label": "Video", "url": f"/files/outputs/{j['output_path']}", "job": jid}
    run = next((r for r in recipes.list_runs(500) if r["recipe"] == "review" and (r.get("fields") or {}).get("_review_of") == of), None)
    if run:
        run = recipes.get_run(run["id"])
        run["outputs"] = [out]
    else:
        now_ = store.now()
        run = {"id": "run_" + uuid.uuid4().hex[:10], "created_at": now_, "updated_at": now_, "recipe": "review",
               "status": "done", "fields": {"product_name": title[:80], "_review_of": of}, "steps": [], "outputs": [out],
               "error": None, "project_code": None}
    recipes._save(run)
    approvals.ensure(run["id"])
    return _approval_payload(run, request=request)
