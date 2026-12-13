"""The page itself, the app's settings for the page, health and the setup check."""
import os

from fastapi import APIRouter
from fastapi.responses import FileResponse, JSONResponse

from .. import filmreview, finishing
from .. import review as picreview, translate, auth
from ..config import DATA, ROOT, RUNWAY, TASKS
from ..providers import PROVIDERS
from .brand import studio, get_brand

api = APIRouter()


@api.get("/")
def index():
    return FileResponse(ROOT / "static" / "index.html")


@api.get("/api/config")
def config():
    provs = []
    for p in PROVIDERS.values():
        ok, why = p.available()
        provs.append({"id": p.id, "name": p.name, "model": p.model, "tasks": sorted(p.tasks),
                      "available": ok, "reason": why, "options": p.options()})
    return {"studio": studio(), "brand": get_brand(), "tasks": TASKS, "providers": provs, "ratios": RUNWAY["ratios"],
            "formats": list(finishing.FORMATS), "review_available": picreview.available(),
            "film_review": dict(zip(("available", "reason"), filmreview.available()), model=filmreview.MODEL),
            "translate_usd": translate.USD_PER_TRANSLATION}


@api.get("/api/health")
def health():
    """For the server's monitoring: is the studio up, and does this machine have what it needs."""
    import shutil as sh
    from .. import voice
    du = sh.disk_usage(DATA)
    try:
        probe = DATA / ".write-test"
        probe.write_text("ok")
        probe.unlink()
        writable = True
    except OSError:
        writable = False
    cjk = all(voice.caption_font(t, None, l)[0] is not None for t, l in (("한", "ko"), ("日本", "ja"), ("中文", "zh")))
    checks = {"ffmpeg": bool(sh.which("ffmpeg")), "data_writable": writable, "cjk_fonts": cjk,
              "disk_free_gb": round(du.free / 1e9, 1), "runway_key": bool(os.getenv("RUNWAYML_API_SECRET") or os.getenv("RUNWAY_KEY_FROM_PROXY")),
              "claude": picreview.available(), "sign_in": auth.mode()}
    ok = checks["ffmpeg"] and writable and du.free > 2e9
    return JSONResponse({"ok": ok, **checks}, status_code=200 if ok else 503)


@api.get("/api/setup-check")
def setup_check():
    """Every part this computer needs (and the optional ones), with what to do about what's missing."""
    from .. import setupcheck
    return setupcheck.summary()
