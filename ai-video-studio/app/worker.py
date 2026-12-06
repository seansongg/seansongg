"""Background loop: submit queued jobs, poll running ones, save finished videos locally."""
import asyncio
import logging
import shutil
from pathlib import Path

import httpx

from . import store
from .config import OUTPUTS, POLL_SECONDS, RUNWAY
from .providers import PROVIDERS

log = logging.getLogger("studio.worker")
_busy: set[str] = set()


async def submit(job: dict) -> None:
    if job["id"] in _busy:
        return
    _busy.add(job["id"])
    try:
        store.update_job(job["id"], status="running", progress=0)
        tid = await PROVIDERS[job["provider"]].submit(job)
        store.update_job(job["id"], provider_task_id=tid)
    except Exception as e:  # noqa: BLE001 - surface any vendor error on the job card
        log.exception("submit failed")
        store.update_job(job["id"], status="failed", error=str(e)[:500])
        store.add_usage(job, 0, 0, "failed")
    finally:
        _busy.discard(job["id"])


async def _save_output(job: dict, src: str) -> str:
    dest = OUTPUTS / f"{job['id']}.mp4"
    if src.startswith("http"):
        async with httpx.AsyncClient(timeout=300, follow_redirects=True) as c:
            async with c.stream("GET", src) as r:
                r.raise_for_status()
                with dest.open("wb") as fh:
                    async for chunk in r.aiter_bytes():
                        fh.write(chunk)
    else:
        shutil.copy(Path(src), dest)
    return dest.name


async def poll(job: dict) -> None:
    if not job.get("provider_task_id") or job["id"] in _busy:
        return
    res = await PROVIDERS[job["provider"]].poll(job["provider_task_id"])
    if res.status == "running":
        store.update_job(job["id"], progress=res.progress)
    elif res.status == "succeeded":
        name = await _save_output(job, res.output)
        credits = res.credits if res.credits is not None else job.get("est_credits")
        billed_by_runway = job["provider"] in ("runway", "kling")
        usd = round(credits * RUNWAY["usd_per_credit"], 2) if billed_by_runway and credits else 0
        store.update_job(job["id"], status="succeeded", progress=1, output_path=name)
        store.add_usage(job, credits, usd, "succeeded")
    else:
        store.update_job(job["id"], status=res.status, error=res.error)
        store.add_usage(job, res.credits or 0, 0, res.status)


async def run() -> None:
    # Jobs left "running" with no vendor task id were cut off by a restart: retry them.
    for j in store.jobs_in(("queued",)):
        asyncio.create_task(submit(j))
    while True:
        try:
            for j in store.jobs_in(("running",)):
                await poll(j)
        except Exception:  # noqa: BLE001 - keep the loop alive; the next tick retries
            log.exception("poll tick failed")
        await asyncio.sleep(POLL_SECONDS)
