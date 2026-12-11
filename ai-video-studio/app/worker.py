"""Background loop: submit queued jobs, poll running ones, save and finish results.

Finishing a dance video = put the song back on and build a side-by-side with the reference,
the two steps that were done by hand on the first real job.
"""
import asyncio
import json
import logging
import shutil
from pathlib import Path

import httpx

from . import assets, budget, egress, finishing, media, mixing, regions, speechcheck, store, keepset
from .config import OUTPUTS, POLL_SECONDS, RUNWAY
from .providers import PROVIDERS
from .providers.image_edit import IMAGE_TASKS, output_suffix

AUDIO_TASKS = {"tts", "sfx", "music", "video_sfx"}
from .providers.runway import RunwayProvider

log = logging.getLogger("studio.worker")
_busy: set[str] = set()
_polling: set[str] = set()      # jobs whose check is in flight, so a slow one isn't started twice
POLL_TIMEOUT = 90               # a check that hangs longer is dropped and tried again next tick


async def submit(job: dict) -> None:
    if job["id"] in _busy:
        return
    _busy.add(job["id"])
    prov = PROVIDERS[job["provider"]]
    outside = isinstance(prov, RunwayProvider)          # what leaves this computer is logged (egress)
    tok = egress.begin(job) if outside else None
    err = ""
    try:
        store.update_job(job["id"], status="running", progress=0)
        if outside:
            budget.check_job(job)                # over a monthly limit: stopped before anything is sent
        tid = await prov.submit(job)
        store.update_job(job["id"], provider_task_id=tid)
    except Exception as e:  # noqa: BLE001 - surface any vendor error on the job card
        log.exception("submit failed")
        # stopped by a rule or a budget: nothing left this computer, so the log says blocked, not sent (2026-12-11)
        err = ("[blocked]" if isinstance(e, (egress.Blocked, budget.OverBudget)) else "") + str(e)
        store.update_job(job["id"], status="failed", error=str(e)[:500])
        store.add_usage(job, 0, 0, "failed")
    finally:
        if tok is not None:
            egress.end(tok, "runway", err)
        _busy.discard(job["id"])


async def _download(src: str, dest: Path) -> None:
    if src.startswith("http"):
        async with httpx.AsyncClient(timeout=300, follow_redirects=True) as c:
            async with c.stream("GET", src) as r:
                r.raise_for_status()
                with dest.open("wb") as fh:
                    async for chunk in r.aiter_bytes():
                        fh.write(chunk)
    else:
        shutil.copy(Path(src), dest)


def motion_check(job: dict, raw: Path, box=None) -> dict:
    """Run the local motion check on a generated clip; never fails the job."""
    from . import review, vcheck
    try:
        inp = job["inputs"]
        box = box or inp.get("vcheck_box") or review.marked_box(inp.get("asset"))
        start = Path(inp["image"]) if inp.get("image") and not inp.get("continues") else None
        sheet = OUTPUTS / f"{job['id']}_frames.jpg"
        r = vcheck.check(raw, start, tuple(box) if box else None, sheet, lit=bool((job.get("params") or {}).get("sweep")))
        return {"vcheck": r, "vcheck_sheet": sheet.name if sheet.exists() else None}
    except Exception as e:  # noqa: BLE001
        log.exception("motion check failed")
        return {"vcheck": {"checks": [{"level": "info", "text": f"Motion check could not run: {str(e)[:120]}"}], "verdict": None}}


async def _finish(job: dict, src: str) -> tuple[str, dict]:
    """Save the result; returns (output name, extra fields for job.inputs)."""
    if job["task_type"] in AUDIO_TASKS:
        tmp = OUTPUTS / f"{job['id']}.audio"
        await _download(src, tmp)
        named = tmp.with_suffix(await asyncio.to_thread(finishing.audio_ext, tmp))
        tmp.rename(named)
        a = assets.register(named, origin=job["id"])
        return a["id"], {"result_asset": a}
    if job["task_type"] == "dub":
        # the dubbed voice comes back as audio; put it back on the picture
        tmp = OUTPUTS / f"{job['id']}.audio"
        await _download(src, tmp)
        named = tmp.with_suffix(await asyncio.to_thread(finishing.audio_ext, tmp))
        tmp.rename(named)
        out = OUTPUTS / f"{job['id']}.mp4"
        await asyncio.to_thread(finishing.replace_audio, Path(job["inputs"]["video"]), named, out)
        extra = {"raw": out.name, "dub_audio": named.name}
        thumb = OUTPUTS / f"{job['id']}_thumb.jpg"
        if await asyncio.to_thread(finishing.poster, out, thumb):
            extra["thumb"] = thumb.name
        return out.name, extra
    if job["task_type"] in IMAGE_TASKS:
        # images become assets, ready to use as a dancer, a first frame or a reference
        tmp = OUTPUTS / f"{job['id']}{output_suffix(job['task_type'])}"
        await _download(src, tmp)
        mask = job["inputs"].get("mask")
        if job["task_type"] == "photo_edit" and mask:
            # partial edit: keep the AI's change only inside the painted part
            raw = assets.register(tmp, origin=job["inputs"].get("asset"))
            out = OUTPUTS / f"{job['id']}_fixed.png"
            await asyncio.to_thread(regions.restore_outside, Path(job["inputs"]["image"]), Path(assets.get(raw["id"])["path"]),
                                    Path(mask["path"]), out)
            a = assets.register(out, origin=job["inputs"].get("asset"))
            return a["id"], {"result_asset": a, "raw_asset": raw}
        a = assets.register(tmp, origin=job["inputs"].get("asset"))
        return a["id"], {"result_asset": a}

    raw = OUTPUTS / f"{job['id']}.mp4"
    await _download(src, raw)
    extra, name = {"raw": raw.name}, raw.name
    thumb = OUTPUTS / f"{job['id']}_thumb.jpg"
    if await asyncio.to_thread(finishing.poster, raw, thumb):
        extra["thumb"] = thumb.name
    if job["task_type"] in ("video_upscale", "frame_rate"):
        src_video = Path(job["inputs"]["video"])
        if media.probe(src_video).get("has_audio") and not media.probe(raw).get("has_audio"):
            with_sound = OUTPUTS / f"{job['id']}_av.mp4"
            await asyncio.to_thread(finishing.replace_audio, raw, src_video, with_sound)
            name = with_sound.name
        return name, extra
    if job["task_type"] in ("image_to_video", "text_to_video"):
        extra.update(await asyncio.to_thread(motion_check, job, raw))
    if job["task_type"] == "talking_video" and job["params"].get("keep_set") and job["inputs"].get("image"):
        # the avatar redraws the set behind the person; put the talking head back on the photo (see keepset)
        kept = OUTPUTS / f"{job['id']}_set.mp4"
        try:
            extra["keep_set"] = await asyncio.to_thread(keepset.onto_photo, Path(job["inputs"]["image"]), raw, kept)
            name = kept.name
            if await asyncio.to_thread(finishing.poster, kept, thumb):
                extra["thumb"] = thumb.name
        except Exception as e:  # noqa: BLE001 - the avatar clip itself is still good
            log.exception("keeping the set failed")
            extra["keep_set_error"] = str(e)[:300]
        return name, extra
    if job["task_type"] not in ("performance", "video_edit"):
        return name, extra  # generated clips come back finished (Veo adds its own sound)
    audio = job["inputs"].get("audio")
    ref = job["inputs"].get("reference")
    try:
        if audio and Path(audio).exists():
            song = OUTPUTS / f"{job['id']}_song.mp4"
            await asyncio.to_thread(media.merge_audio, raw, Path(audio), song)
            name = song.name
        if ref and Path(ref).exists():
            cmp_ = OUTPUTS / f"{job['id']}_compare.mp4"
            await asyncio.to_thread(media.side_by_side, Path(ref), raw,
                                    Path(audio) if audio and Path(audio).exists() else None, cmp_)
            extra["compare"] = cmp_.name
    except Exception as e:  # noqa: BLE001 - the raw video is still good; note what went wrong
        log.exception("finishing failed")
        extra["finish_error"] = str(e)[:300]
    return name, extra


async def poll(job: dict) -> None:
    if not job.get("provider_task_id") or job["id"] in _busy:
        return
    if job["provider"] not in PROVIDERS:     # e.g. a service removed from the install: say so instead of raising forever
        store.update_job(job["id"], status="failed", error=f"The service {job['provider']!r} is no longer set up")
        return
    res = await PROVIDERS[job["provider"]].poll(job["provider_task_id"])
    if res.status == "running":
        store.update_job(job["id"], progress=res.progress)
        return
    credits = res.credits if res.credits is not None else (job.get("est_credits") if res.status == "succeeded" else 0)
    # every adapter built on RunwayProvider is billed in Runway credits
    billed = isinstance(PROVIDERS[job["provider"]], RunwayProvider)
    usd = round(credits * RUNWAY["usd_per_credit"], 2) if billed and credits else 0
    if res.status == "succeeded":
        try:
            name, extra = await _finish(job, res.output)
        except Exception as e:  # noqa: BLE001
            # an expired download link or a failed remux used to leave the job "running" for good, downloaded again
            # every poll, its charge never logged and its estimate held against the budget (2026-12-11)
            log.exception("finishing %s failed", job["id"])
            store.update_job(job["id"], status="failed", error=f"Made, but saving it failed: {str(e)[:300]}")
            store.add_usage(job, credits, usd, "succeeded")
            return
        inputs = {**job["inputs"], **extra, **({"note": res.error} if res.error else {})}   # a note, not a failure
        store.update_job(job["id"], status="succeeded", progress=1, output_path=name, inputs=json.dumps(inputs))
        script = speechcheck.script_of(job)
        if script and str(name).endswith(".mp4"):     # listen for words that aren't in the script (after, not holding it up)
            asyncio.create_task(_speech_check(job["id"], OUTPUTS / name, script))
        if job["task_type"] == "tts" and job["inputs"].get("localise"):
            try:
                await mixing.finish_localised_voice(job, extra["result_asset"]["id"])
            except Exception:  # noqa: BLE001 - the voiceover itself is saved; the mix can be redone
                log.exception("localised remix failed")
    else:
        # vendors can charge for rejected jobs (moderation): log what they report, not zero
        store.update_job(job["id"], status=res.status, error=res.error)
    store.add_usage(job, credits, usd, res.status)


async def _speech_check(jid: str, video: Path, script: str) -> None:
    try:
        r = await asyncio.to_thread(speechcheck.check, video, script)
    except Exception:  # noqa: BLE001 - the video stands; the check just didn't run
        log.exception("speech check failed")
        return
    if r is None:
        return
    j = store.get_job(jid)
    if j:
        store.update_job(jid, inputs=json.dumps({**(j.get("inputs") or {}), "speech_check": r}))


async def backfill_posters() -> None:
    """Older finished clips get a gallery poster once (added after the first release)."""
    for j in store.list_jobs(500):
        if j["status"] == "succeeded" and j["task_type"] not in IMAGE_TASKS | AUDIO_TASKS and j.get("output_path") \
                and not j["inputs"].get("thumb") and (OUTPUTS / j["output_path"]).exists():
            thumb = OUTPUTS / f"{j['id']}_thumb.jpg"
            if await asyncio.to_thread(finishing.poster, OUTPUTS / j["output_path"], thumb):
                store.update_job(j["id"], inputs=json.dumps({**j["inputs"], "thumb": thumb.name}))


def fail_interrupted() -> list[str]:
    """Jobs left "running" with no task at the provider when the studio stopped: nothing will ever finish them
    (a restart during sending, or during work done on this computer), so they sat "running" for good (2026-12-11)."""
    out = []
    for j in store.jobs_in(("running",)):
        if not j.get("provider_task_id"):
            store.update_job(j["id"], status="failed",
                             error="Stopped by a restart before it finished. If it was being sent, check the provider's "
                                   "history before running it again.")
            out.append(j["id"])
    return out


async def run() -> None:
    fail_interrupted()
    asyncio.create_task(backfill_posters())
    for j in store.jobs_in(("queued",)):
        asyncio.create_task(submit(j))
    while True:
        try:
            for j in store.jobs_in(("running",)):
                if j["id"] not in _polling:
                    _polling.add(j["id"])
                    asyncio.create_task(_poll_one(j))
        except Exception:  # noqa: BLE001 - keep the loop alive; the next tick retries
            log.exception("poll tick failed")
        await asyncio.sleep(POLL_SECONDS)


async def _poll_one(job: dict) -> None:
    """One job's check, on its own: jobs used to be checked one after another, so a job whose service had gone
    raised on every tick and every job behind it was never checked again, and one slow service call held up all
    the rest (2026-12-11)."""
    try:
        await asyncio.wait_for(poll(job), POLL_TIMEOUT)
    except asyncio.TimeoutError:
        log.warning("checking %s took over %ss; trying again next tick", job["id"], POLL_TIMEOUT)
    except Exception:  # noqa: BLE001 - this job only; the next tick retries it
        log.exception("checking %s failed", job["id"])
    finally:
        _polling.discard(job["id"])
