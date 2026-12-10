"""Runway Dev API adapter (Act-Two character performance).

Endpoints, fields and limits from https://docs.dev.runwayml.com (read 2026-12-05):
- POST /v1/uploads {filename, type: "ephemeral"} -> uploadUrl, fields, runwayUri (valid 24h)
- POST /v1/character_performance {model: act_two, character, reference, bodyControl,
  expressionIntensity 1-5, ratio, seed}; reference video 3-30 s; inputs aspect 0.5-2.358
- GET /v1/tasks/{id}: PENDING, THROTTLED, RUNNING, SUCCEEDED, FAILED, CANCELLED;
  output URLs expire in 24-48 h, so the worker downloads them straight away.
"""
import mimetypes
from pathlib import Path

import httpx

from .. import egress
from ..config import RUNWAY
from .base import Estimate, PollResult, Provider

STATUS = {"PENDING": "running", "THROTTLED": "running", "RUNNING": "running",
          "SUCCEEDED": "succeeded", "FAILED": "failed", "CANCELLED": "cancelled"}


class RunwayProvider(Provider):
    id = "runway"
    name = "Runway Act-Two"
    model = "act_two"
    tasks = {"performance"}

    def available(self):
        if RUNWAY["api_key"] or RUNWAY["key_from_proxy"]:
            return True, ""
        return False, "No Runway API key set (RUNWAYML_API_SECRET)."

    def _headers(self) -> dict:
        # With key_from_proxy the proxy swaps this placeholder for the real key.
        key = RUNWAY["api_key"] or "key_injected_by_proxy"
        return {"Authorization": f"Bearer {key}", "X-Runway-Version": RUNWAY["version"]}

    def estimate(self, task_type, params, inputs):
        secs = inputs.get("reference_seconds")
        if secs is None:
            return Estimate(None, None, None, "Length unknown until the video is read.")
        credits = secs * RUNWAY["credits_per_second"]["act_two"]
        return Estimate(secs, credits, round(credits * RUNWAY["usd_per_credit"], 2),
                        "5 credits per second, $0.01 per credit (Runway pricing page).")

    async def _upload(self, client: httpx.AsyncClient, path: str) -> str:
        p = Path(path)
        egress.check_file(p, "runway")          # logged; stopped here if it shows a face and faces may not leave
        r = await client.post("/v1/uploads", json={"filename": p.name, "type": "ephemeral"})
        r.raise_for_status()
        u = r.json()
        ctype = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
        with p.open("rb") as fh:
            # The upload URL is a storage bucket, not the API: no API headers there.
            async with httpx.AsyncClient(timeout=300) as raw:
                up = await raw.post(u["uploadUrl"], data=u.get("fields", {}),
                                    files={"file": (p.name, fh, ctype)})
        up.raise_for_status()
        return u["runwayUri"]

    def _client(self) -> httpx.AsyncClient:
        egress.require_generation()             # the studio's rules can turn outside generation off
        return httpx.AsyncClient(base_url=RUNWAY["base_url"], headers=self._headers(), timeout=120)

    async def submit(self, job):
        inp, prm = job["inputs"], job["params"]
        async with self._client() as c:
            char_uri = await self._upload(c, inp["character"])
            ref_uri = await self._upload(c, inp["reference"])
            body = {
                "model": "act_two",
                "character": {"type": inp.get("character_type", "image"), "uri": char_uri},
                "reference": {"type": "video", "uri": ref_uri},
                "bodyControl": bool(prm.get("body_control", True)),
                "expressionIntensity": int(prm.get("expression_intensity", 3)),
                "ratio": prm.get("ratio", "720:1280"),
            }
            if prm.get("seed") not in (None, ""):
                body["seed"] = int(prm["seed"])
            r = await c.post("/v1/character_performance", json=body)
            if r.status_code >= 400:
                raise RuntimeError(f"Runway {r.status_code}: {r.text[:300]}")
            return r.json()["id"]

    async def poll(self, task_id):
        async with self._client() as c:
            r = await c.get(f"/v1/tasks/{task_id}")
            r.raise_for_status()
            t = r.json()
        st = STATUS.get(t.get("status"), "running")
        out = (t.get("output") or [None])[0]
        cost = (t.get("cost") or {}).get("credits")
        err = t.get("failure")
        if t.get("failureCode"):
            err = f"{err} ({t['failureCode']})"
        return PollResult(status=st, progress=float(t.get("progress") or 0), output=out,
                          error=err, credits=cost)

    async def cancel(self, task_id):
        async with self._client() as c:
            await c.delete(f"/v1/tasks/{task_id}")


def credit_balance() -> int | None:
    """Credits left on the Runway account, or None when there is no account or it can't be read. Free to ask."""
    if not (RUNWAY["api_key"] or RUNWAY["key_from_proxy"]):
        return None
    key = RUNWAY["api_key"] or "key_injected_by_proxy"
    try:
        r = httpx.get(RUNWAY["base_url"] + "/v1/organization", timeout=15,
                      headers={"Authorization": f"Bearer {key}", "X-Runway-Version": RUNWAY["version"]})
        r.raise_for_status()
        return int(r.json()["creditBalance"])
    except Exception:  # noqa: BLE001 - unknown balance never blocks work
        return None
