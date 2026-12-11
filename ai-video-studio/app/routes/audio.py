"""Sound: music, effects, voices, dubbing, mixing, localising, voiceover fit and translation."""
import asyncio
import uuid

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .. import assets, voices, voice, finishing, media, mixing, recipes, store, worker
from .. import review as picreview, speechcheck
from ..config import INPUTS, MEASURED_CREDITS
from ..providers import pick
from .generate import _times, _launch
from .models import AudioReq
from .jobs import _video_of
from .brand import brand, _brand_and_logo

api = APIRouter()


class SoundReq(BaseModel):
    prompt: str | None = Field(None, max_length=2000)
    preserve_speech: bool = True
    takes: int = Field(1, ge=1, le=3)


class DubReq(BaseModel):
    lang: str
    clone_voice: bool = True


class MixLayer(BaseModel):
    asset: str
    kind: str = Field(pattern="^(voice|music|sfx)$")
    volume: float = Field(1.0, ge=0, le=2)
    start: float = Field(0, ge=0)
    offset: float = Field(0, ge=0, le=600)   # seconds into the sound to start from (music: its steadiest part)


class MixReq(BaseModel):
    original: float = Field(1.0, ge=0, le=2)
    layers: list[MixLayer] = Field(min_length=1, max_length=8)
    duck: bool = True


class VoiceDesignReq(BaseModel):
    name: str = Field(min_length=3, max_length=100)
    prompt: str = Field(min_length=20, max_length=1000)
    quote_only: bool = False


@api.get("/api/voices")
def designed_voices():
    return {"voices": voices.all_(), "design_credits": MEASURED_CREDITS["voice_design"]["credits"]}


@api.post("/api/voices/design")
async def design_voice(req: VoiceDesignReq):
    """Design a narrator from a description (accent, age, tone). Runway doesn't publish the price; it was measured
    at 50 credits (2026-12-08). The voice is kept and then costs only normal speech."""
    cost = MEASURED_CREDITS["voice_design"]["credits"]
    if req.quote_only:
        return {"credits": cost, "note": "Measured price (Runway doesn't publish one); the voice is kept for reuse."}
    from ..providers.runway import RunwayProvider
    rp = RunwayProvider()
    ok, why = rp.available()
    if not ok:
        raise HTTPException(400, why)
    recipes._check_credits(cost)
    async with rp._client() as c:
        r = await c.post("/v1/voices", json={"name": req.name, "from": {"type": "text", "prompt": req.prompt, "model": "eleven_ttv_v3"}})
        if r.status_code >= 400:
            raise HTTPException(400, f"Runway {r.status_code}: {r.text[:300]}")
        vid = r.json()["id"]
    v = voices.add(req.name, vid, req.prompt, status="PROCESSING")

    async def wait():
        for _ in range(120):
            await asyncio.sleep(5)
            try:
                async with rp._client() as c:
                    d = (await c.get(f"/v1/voices/{vid}")).json()
            except Exception:  # noqa: BLE001
                continue
            if d.get("status") in ("READY", "FAILED"):
                voices.update(vid, status=d["status"], preview=d.get("previewUrl"))
                return
    asyncio.create_task(wait())
    return v


# ---------- audio ----------
@api.post("/api/audio")
async def make_audio(req: AudioReq):
    try:
        prov = pick(req.kind, req.provider)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    if req.kind == "tts":
        if not (req.text or "").strip():
            raise HTTPException(400, "Write the voiceover script.")
        voices = prov.options().get("tts", {}).get("voices", [])
        if voices and req.voice not in voices:
            raise HTTPException(400, "Unknown voice.")
        spoken = voice.pronounce(req.text.strip(), _brand_and_logo(req.brand_kit)[0].get("pronunciations"))   # brand words said right
        params = {"text": spoken, "script": req.text.strip(), "voice": req.voice, "speed": req.speed, "language": req.language,
                  "prompt": req.text.strip()[:120], "stability": req.stability, "style": req.style}
    else:
        if not (req.prompt or "").strip():
            raise HTTPException(400, "Describe the sound.")
        params = {"prompt": req.prompt.strip(), "duration": req.duration, "loop": req.loop,
                  "instrumental": req.instrumental}
        if req.kind == "music" and not req.duration:
            params["duration"] = 30
    est = prov.estimate(req.kind, params, {})
    if req.quote:
        # a voiceover reads its script as written, so it has no speech check: this line was copied from the video
        # quote and named things that don't exist here, so every voice and music quote failed (2026-12-11)
        return {"credits": _times(est.credits, req.takes), "usd": _times(est.usd, req.takes), "provider": prov.name, "note": est.note}
    return _launch(req.takes, task_type=req.kind, provider=prov.id, model=prov.model, params=params, inputs={},
                   est_seconds=est.seconds, est_credits=est.credits, est_usd=est.usd, project_code=req.project_code or None)


@api.post("/api/jobs/{jid}/sound")
async def sound_for_video(jid: str, req: SoundReq):
    j, src = _video_of(jid)
    try:
        prov = pick("video_sfx")
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    secs = media.probe(src).get("seconds") or 5
    params = {"prompt": req.prompt or "", "preserve_speech": req.preserve_speech}
    inputs = {"video": str(src), "reference_seconds": secs, "reference_url": f"/files/outputs/{j['output_path']}"}
    est = prov.estimate("video_sfx", params, inputs)
    return _launch(req.takes, task_type="video_sfx", provider=prov.id, model=prov.model, params=params, inputs=inputs,
                   est_seconds=secs, est_credits=est.credits, est_usd=est.usd, project_code=j.get("project_code"),
                   parent_id=jid)


@api.post("/api/jobs/{jid}/dub")
async def dub(jid: str, req: DubReq):
    j, src = _video_of(jid)
    try:
        prov = pick("dub")
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    langs = prov.options().get("dub", {}).get("languages", {})
    if langs and req.lang not in langs:
        raise HTTPException(400, "Unsupported language.")
    if not media.probe(src).get("has_audio"):
        raise HTTPException(400, "This clip has no sound to dub.")
    audio_in = INPUTS / f"dub_{uuid.uuid4().hex[:10]}.m4a"
    if not await asyncio.to_thread(finishing.extract_audio_full, src, audio_in):
        raise HTTPException(500, "Could not read the clip's sound.")
    secs = media.probe(src).get("seconds") or 5
    params = {"lang": req.lang, "clone_voice": req.clone_voice, "prompt": f"Dub to {langs.get(req.lang, req.lang)}"}
    inputs = {"video": str(src), "audio_in": str(audio_in), "reference_seconds": secs,
              "reference_url": f"/files/outputs/{j['output_path']}"}
    est = prov.estimate("dub", params, inputs)
    job = store.create_job(task_type="dub", provider=prov.id, model=prov.model, params=params, inputs=inputs,
                           est_seconds=secs, est_credits=est.credits, est_usd=est.usd,
                           project_code=j.get("project_code"), parent_id=jid)
    asyncio.create_task(worker.submit(job))
    return job


@api.post("/api/jobs/{jid}/mix")
async def mix_audio(jid: str, req: MixReq):
    j, _ = _video_of(jid)
    if j["task_type"] == "mix":   # remixing a mix: start again from its picture
        j = store.get_job(j["params"]["base"])
    for l in req.layers:
        if assets.get(l.asset)["kind"] not in ("audio", "video"):
            raise HTTPException(400, "Mix layers must be audio.")
    try:
        return await mixing.run_mix(j, [l.model_dump() for l in req.layers], req.original, req.duck)
    except RuntimeError as e:
        raise HTTPException(500, str(e)) from e


class LocaliseReq(BaseModel):
    lang: str = Field(min_length=2, max_length=8)
    text: str = Field(min_length=1, max_length=5000)
    voice: str | None = None
    speed: float | None = Field(None, ge=0.7, le=1.2)


@api.post("/api/jobs/{jid}/localise")
async def localise(jid: str, req: LocaliseReq):
    """A language version of a mixed spot: new voiceover in that language, same music and effects."""
    j = store.get_job(jid)
    if not j or j["task_type"] != "mix" or j["status"] != "succeeded" or not j["params"].get("layers"):
        raise HTTPException(400, "Pick a finished sound mix that has a voiceover.")
    voice_layer = next((l for l in j["params"]["layers"] if l["kind"] == "voice"), None)
    if not voice_layer:
        raise HTTPException(400, "This mix has no voiceover to replace.")
    src_voice_job = next((x for x in store.list_jobs(500) if (x["inputs"].get("result_asset") or {}).get("id") == voice_layer["asset"]), None)
    voice = req.voice or (src_voice_job or {}).get("params", {}).get("voice") or "Maya"
    try:
        prov = pick("tts")
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    from ..providers.audio import DUB_LANGS
    params = {"text": req.text.strip(), "voice": voice, "speed": req.speed, "language": req.lang,
              "prompt": f"{DUB_LANGS.get(req.lang, req.lang)} voiceover: {req.text.strip()[:80]}"}
    inputs = {"localise": {"mix_id": jid, "lang": req.lang, "lang_name": DUB_LANGS.get(req.lang, req.lang)}}
    est = prov.estimate("tts", params, inputs)
    job = store.create_job(task_type="tts", provider=prov.id, model=prov.model, params=params, inputs=inputs,
                           est_credits=est.credits, est_usd=est.usd, project_code=j.get("project_code"), parent_id=jid)
    asyncio.create_task(worker.submit(job))
    return job


# ---------- voiceover finishing ----------
@api.get("/api/voice/fit")
def voice_fit(text: str, seconds: float):
    """How long a script takes to say against a film's length (free, before any voice is made)."""
    b = brand()
    return {**voice.fit(text, seconds), "spoken": voice.pronounce(text, b.get("pronunciations"))}


class TranslateReq(BaseModel):
    text: str = Field(min_length=2, max_length=2000)
    langs: list[str] = Field(min_length=1, max_length=5)
    seconds: float = Field(15, ge=1, le=600)


@api.post("/api/voice/translate")
async def voice_translate(req: TranslateReq):
    """Scripts in other languages written to be said in the same time (Claude, about $0.02)."""
    if not picreview.available():
        raise HTTPException(400, "Translation needs Claude: run `ant auth login` or set ANTHROPIC_API_KEY, then restart.")
    keep = [a for a, _ in voice.parse_dict(brand().get("pronunciations"))] + [brand().get("name") or ""]
    try:
        out = await asyncio.to_thread(voice.translate, req.text, req.langs, req.seconds, [k for k in keep if k])
    except (RuntimeError, ValueError) as e:
        raise HTTPException(400, str(e))
    return {"versions": [{**v, "fit": voice.fit(v["script"], req.seconds, v["lang"])} for v in out]}
