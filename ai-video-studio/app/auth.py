"""Who is using the studio, for a company install behind single sign-on.

STUDIO_AUTH=off (the default, the prototype): no sign-in; people type their name, as before.
STUDIO_AUTH=header: the company's sign-in proxy (oauth2-proxy, or the SSO gateway nginx sends requests through)
signs people in and passes who they are in a request header. The studio trusts that header, so it must only be
reachable through the proxy: listen on 127.0.0.1 (deploy/aurum.service does) and let only nginx talk to it.

Roles: everyone signed in is a maker. Art directors and admins are listed in <data>/roles.json
({"ad": ["kim@company"], "admin": ["lee@company"]}) or STUDIO_ADS / STUDIO_ADMINS (comma-separated). An admin can
do everything. Clients never sign in: they use their review link.
"""
import json
import os

from fastapi import HTTPException, Request

from . import approvals
from .config import DATA

ROLES_PATH = DATA / "roles.json"
COOKIE = "aurum_review"      # set by a client's review page, so its pictures load without signing in


def mode() -> str:
    """Only "off" and "header" are accepted: a typo (or the settings file not loaded) used to turn sign-in off without a
    word, leaving the admin settings open (2026-12-11)."""
    v = os.getenv("STUDIO_AUTH", "off").strip().lower()
    if v not in ("off", "header"):
        raise RuntimeError(f"STUDIO_AUTH must be off or header, not {v!r}. The studio won't start with sign-in unclear.")
    return v


def _header() -> str:
    return os.getenv("STUDIO_AUTH_HEADER", "X-Forwarded-Email")


def _name_header() -> str:
    return os.getenv("STUDIO_AUTH_NAME_HEADER", "X-Forwarded-User")


def _listed() -> dict:
    try:
        d = json.loads(ROLES_PATH.read_text())
    except (FileNotFoundError, ValueError):
        d = {}
    env = lambda k: [x.strip().lower() for x in os.getenv(k, "").split(",") if x.strip()]
    return {"ad": {x.lower() for x in d.get("ad", [])} | set(env("STUDIO_ADS")),
            "admin": {x.lower() for x in d.get("admin", [])} | set(env("STUDIO_ADMINS"))}


def roles_of(email: str) -> list[str]:
    e, l = email.lower(), _listed()
    if e in l["admin"]:
        return ["maker", "ad", "admin"]
    return ["maker", "ad"] if e in l["ad"] else ["maker"]


def user_of(request: Request) -> dict | None:
    email = (request.headers.get(_header()) or "").strip()
    if not email:
        return None
    name = (request.headers.get(_name_header()) or "").strip() or email.split("@")[0]
    return {"email": email, "name": name[:60], "roles": roles_of(email)}


def public(request: Request) -> bool:
    """What a client (not signed in) may reach: their review page and its API, and pictures once a review link
    was opened. Static code and the health check too."""
    p = request.url.path
    if p.startswith(("/review/", "/api/review/", "/static/")) or p == "/api/health":
        return True
    if p.startswith("/files/"):
        # only the files of the run the link is for, not every file in the studio
        return p in approvals.files_for_token(request.cookies.get(COOKIE, ""))
    return False


def me(request: Request) -> dict:
    u = getattr(request.state, "user", None)
    return {"mode": mode(), "user": u}


def require(request: Request, role: str) -> None:
    """403 unless the signed-in person has the role. With sign-in off, everyone may (the prototype)."""
    if mode() == "off":
        return
    u = getattr(request.state, "user", None)
    if not u:
        raise HTTPException(401, "Sign in first.")
    if role not in u["roles"]:
        raise HTTPException(403, {"admin": "Only an admin can do this.", "ad": "Only an art director can do this.",
                                  "client": "Clients approve through their review link."}.get(role, "Not allowed."))


def acting(request: Request, who: str, role: str) -> tuple[str, str]:
    """The name and role an approval step is recorded under: as typed with sign-in off; with it on, the signed-in
    person, and only a role they hold (a maker can't pass a set as the art director)."""
    if mode() == "off":
        return who, role
    require(request, role)
    return request.state.user["name"], role
