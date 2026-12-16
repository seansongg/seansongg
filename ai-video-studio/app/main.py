"""HTTP API and static UI.  Run:  uvicorn app.main:app --port 8000

Flow (what the first real job taught us to do, now one screen):
  1. upload a photo and a reference video  -> /api/assets (sizes, sound, suggested crop)
  2. optional photo clean-up                -> /api/photo-edit (returns a new photo asset)
  3. pick segment + crop, read the checks   -> /api/checks
  4. generate (optionally a 3 s test first) -> /api/jobs; the worker adds the song and a
     side-by-side when the video comes back
"""
import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from . import auth, egress, recipes, router, routes, store, worker
from .config import INPUTS, OUTPUTS, ROOT
from .providers import PROVIDERS, pick
# what the templates call (recipes.bind below); BRAND_FILE, KITS_FILE and _route are also read and swapped by tests
from .routes.audio import DubReq, LocaliseReq, MixLayer, MixReq, dub, localise, make_audio, mix_audio
from .routes.brand import BRAND_FILE, KITS_FILE, _brand_and_logo, learn_words  # noqa: F401
from .routes.generate import Crop, JobReq, TalkingReq, _route, create_job, generate, images, talking_job  # noqa: F401
from .routes.jobs import DeliverReq, SequenceReq, UpscaleReq, deliver, make_sequence, upscale
from .routes.models import AudioReq, GenReq, ImageRef, ImageReq
from .routes.runs import _import_video, runway_balance


@asynccontextmanager
async def lifespan(_app):
    auth.mode()            # stops the start when STUDIO_AUTH is neither off nor header
    store.init()
    recipes.init()
    loop_task = asyncio.create_task(worker.run())
    recipes.clear_interrupted()
    recipes.resume_collectors()
    yield
    loop_task.cancel()


app = FastAPI(title="Aurum", lifespan=lifespan)


@app.middleware("http")
async def body_size(request: Request, call_next):
    """A request far bigger than any upload is refused before its body is read: the size check in the upload
    handler came after the whole body had already been written to a temporary file (2026-12-11)."""
    from .config import MAX_UPLOAD_MB
    try:
        n = int(request.headers.get("content-length") or 0)
    except ValueError:
        n = 0
    if n > (MAX_UPLOAD_MB + 20) << 20:
        return JSONResponse({"detail": f"That is over {MAX_UPLOAD_MB} MB."}, status_code=413)
    # the client review API is open without sign-in and only ever takes a name and a comment: anyone could post
    # 200 MB of JSON with a made-up link and fill the server's memory (2026-12-11)
    if request.url.path.startswith("/api/review/") and request.method not in ("GET", "HEAD"):
        if not request.headers.get("content-length"):
            return JSONResponse({"detail": "Send the size of the request."}, status_code=411)
        if n > 64 << 10:
            return JSONResponse({"detail": "That is too long."}, status_code=413)
    return await call_next(request)


@app.middleware("http")
async def sign_in(request: Request, call_next):
    """With sign-in on, everything but a client's review link needs the person the sign-in proxy names."""
    if auth.mode() == "off":
        return await call_next(request)
    user = auth.user_of(request)
    if user:
        request.state.user = user
        egress.set_user(user["email"])
    elif not auth.public(request):
        return JSONResponse({"detail": "Sign in first."}, status_code=401)
    return await call_next(request)


class _TextGzip:
    """Compress only text (pages, scripts, styles, JSON): about 800 KB of scripts and styles went uncompressed on every
    first load (2026-12-11). Pictures, videos, downloads and ZIPs pass untouched, so a video's range requests work."""

    def __init__(self, app_):
        from starlette.middleware.gzip import GZipMiddleware
        self.app, self.gzip = app_, GZipMiddleware(app_, minimum_size=1024)

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "") if scope["type"] == "http" else ""
        text = (path.startswith("/static/") and path.endswith((".js", ".css", ".html"))) or path == "/" or \
            (path.startswith("/api/") and "/zip" not in path and not path.endswith(".hdr"))
        await (self.gzip if text else self.app)(scope, receive, send)


app.add_middleware(_TextGzip)
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")
# only uploads and results are served. The whole data folder was, so the database and approvals.json (with every
# client review link's token) could be downloaded by anyone who could reach the studio (2026-12-10)
app.mount("/files/inputs", StaticFiles(directory=INPUTS, check_dir=False), name="inputs")
app.mount("/files/outputs", StaticFiles(directory=OUTPUTS, check_dir=False), name="outputs")

# the API, one file per feature in app/routes/
app.include_router(routes.system.api)
app.include_router(routes.assets.api)
app.include_router(routes.generate.api)
app.include_router(routes.jobs.api)
app.include_router(routes.direction.api)
app.include_router(routes.audio.api)
app.include_router(routes.spend.api)
app.include_router(routes.brand.api)
app.include_router(routes.boards.api)
app.include_router(routes.timeline.api)
app.include_router(routes.canvas.api)
app.include_router(routes.media.api)
app.include_router(routes.runs.api)
app.include_router(routes.approvals.api)
app.include_router(routes.ads.api)
app.include_router(routes.finish.api)
app.include_router(routes.storyboard.api)
app.include_router(routes.quality.api)
app.include_router(routes.model3d.api)
app.include_router(routes.office.api)


recipes.bind({
    "generate": lambda prompt, image=None, duration=5, ratio="720:1280", project_code="", board=None, brand=False, camera=None,
                       provider="auto", audio=None, priority="balanced", used=None, sweep=False:
        generate(GenReq(prompt=prompt, image=image, duration=duration, ratio=ratio, project_code=project_code, board=board,
                        brand=brand, camera=camera, provider=provider, audio=audio, priority=priority, used=used, sweep=sweep)),
    "route": lambda text, camera, secs, ratio, priority="balanced", sound=None:
        router.choose(router.read_need(text, camera, secs, ratio, image=True, sound=sound, priority=priority), PROVIDERS),
    "video_model": lambda: pick("image_to_video").model,
    "audio": lambda kind, **kw: make_audio(AudioReq(kind=kind, **kw)),
    "sequence": lambda ids, fmt, xf, project="", lengths=None, fades=None:
        make_sequence(SequenceReq(clips=ids, format=fmt, crossfade=xf, project_code=project, lengths=lengths, fades=fades)),
    "mix": lambda jid, layers, original=1.0: mix_audio(jid, MixReq(original=original, layers=[MixLayer(**l) for l in layers])),
    "deliver": lambda jid, formats: deliver(jid, DeliverReq(formats=formats)),
    "localise": lambda jid, lang, text: localise(jid, LocaliseReq(lang=lang, text=text)),
    "dance": lambda photo, video, start, end, crop, test, project="":
        create_job(JobReq(character=photo, reference=video, start=start, end=end, crop=Crop(**crop),
                          test_seconds=test, project_code=project)),
    "images": lambda prompt, refs, aspect="4:5", project_code="", board=None, brand=False:
        images(ImageReq(prompt=prompt, refs=[ImageRef(**r) for r in refs], aspect=aspect, count=1,
                        project_code=project_code, board=board, brand=brand)),
    "upscale": lambda jid: upscale(jid, UpscaleReq()),
    "dub": lambda jid, lang: dub(jid, DubReq(lang=lang)),
    "import_video": _import_video,
    "audio_credits": lambda kind, params: pick(kind).estimate(kind, params, {}).credits or 0,
    "video_credits": lambda secs: pick("image_to_video").estimate("image_to_video", {"duration": secs}, {}).credits or 0,
    "credits": lambda: runway_balance(),
    "brand": lambda kit=None: _brand_and_logo(kit),
    "learn_words": learn_words,
    "talking": lambda photo, text, voice="victoria", project_code="": talking_job(TalkingReq(photo=photo, text=text, voice=voice, project_code=project_code)),
    "talking_quote": lambda photo, text, voice="victoria": talking_job(TalkingReq(photo=photo, text=text, voice=voice, quote=True)),
})
