"""A person in a photo speaking a script or a recording: Runway avatar videos (gwm1_avatars).

From https://docs.dev.runwayml.com (read 2026-12-10):
- POST /v1/avatars {name <=50, referenceImage (https / runway uri / data uri), personality <=10000 (required),
  voice {type: "runway-live-preset", presetId} } -> the avatar at once, status PROCESSING -> READY | FAILED
  (GET /v1/avatars/{id}); DELETE /v1/avatars/{id}.
- POST /v1/avatar_videos {model: "gwm1_avatars", avatar {type: "custom", avatarId},
  speech {type: "text", text <=5000, voice {type: "preset", presetId}} | {type: "audio", audio}} -> task id,
  polled at /v1/tasks/{id} like every other Runway task.
- Price (pricing page): 1 credit per 3 s of video; a text script adds 1 credit per 50 characters, rounded up,
  at least 2 per video. Setting up an avatar from a photo has no listed price: unknown until measured, and then
  recorded in config.MEASURED_CREDITS["avatar_setup"].

One avatar is made per photo and reused (data/avatars.json), so the set-up is paid once per person.

Measured on real runs (2026-12-10): set-up cost nothing (MEASURED_CREDITS["avatar_setup"]). The clip always came back
landscape, 1088x704, whatever the photo's shape, and the person was re-framed to the centre with the background
redrawn: a weather map beside the presenter was gone. The studio cuts the other shapes around the face
(reframe.render_face) and says so before a photo with a set behind the person is used. With imageProcessing "none"
the same photo kept more of the set (the edge of the map screen stayed) but the map on it was still redrawn blank.
A Korean line read by ElevenLabs and sent as audio costs 1 credit for the voice and no script charge.
"""
import asyncio
import json
import math
import threading

import httpx

from .. import voice as speech
from ..config import DATA, MEASURED_CREDITS, RUNWAY
from .base import Estimate, PollResult
from .runway import STATUS, RunwayProvider

PRESET_VOICES = ["victoria", "vincent", "clara", "drew", "skye", "max", "morgan", "felix", "mia", "marcus", "summer",
                 "ruby", "aurora", "jasper", "leo", "adrian", "nina", "emma", "blake", "david", "maya", "nathan", "sam",
                 "georgia", "petra", "adam", "zach", "violet", "roman", "luna"]
FILE = DATA / "avatars.json"
_lock = threading.Lock()


def known(asset_id: str) -> str | None:
    """The Runway avatar already made from this photo, if any."""
    with _lock:
        d = json.loads(FILE.read_text()) if FILE.exists() else {}
    return d.get(asset_id)


def remember(asset_id: str, avatar_id: str) -> None:
    with _lock:
        d = json.loads(FILE.read_text()) if FILE.exists() else {}
        d[asset_id] = avatar_id
        FILE.write_text(json.dumps(d, indent=1))


def _key(asset_id: str, params: dict) -> str:
    """One avatar per photo and way of preparing it: Runway's default ('optimize') or the photo as it is ('none')."""
    return asset_id if params.get("image_processing") in (None, "optimize") else f"{asset_id}:{params['image_processing']}"


def seconds_for(params: dict, inputs: dict) -> float:
    """How long the clip will be: the recording's length, or the script read at a natural pace."""
    if inputs.get("audio_seconds"):
        return float(inputs["audio_seconds"])
    return max(1.0, speech.spoken_seconds(params.get("text") or ""))


def price(params: dict, inputs: dict, setup: float | None) -> Estimate:
    secs = seconds_for(params, inputs)
    credits = math.ceil(secs / 3)
    if not inputs.get("audio"):
        credits += max(2, math.ceil(len(params.get("text") or "") / 50))
    note = "1 credit per 3 s of video; a script adds 1 credit per 50 characters, at least 2 (Runway pricing page)."
    if setup is None:
        return Estimate(secs, None, None, note + " Setting up this person as an avatar is paid once and its price "
                                                 "isn't published, so the total is unknown until it is measured.")
    credits += setup
    return Estimate(secs, credits, round(credits * RUNWAY["usd_per_credit"], 2),
                    note + (f" Plus {setup:g} credits to set up this person once (measured)." if setup else ""))


def validate(params: dict) -> None:
    """What any model needs to make a person speak; checked before any provider, the demo included."""
    if not (params.get("text") or "").strip() and not params.get("has_audio"):
        raise ValueError("Write what the person says, or join a voiceover.")
    if len(params.get("text") or "") > 5000:
        raise ValueError("The script can be at most 5,000 characters.")
    if params.get("voice") and params["voice"] not in PRESET_VOICES:
        raise ValueError("Unknown voice.")


class AvatarProvider(RunwayProvider):
    id = "runway_avatar"
    name = "Runway Avatars"
    model = "gwm1_avatars"
    tasks = {"talking_video"}

    def options(self):
        return {"talking_video": {"voices": PRESET_VOICES}}

    def check(self, task_type, params):
        validate(params)

    def estimate(self, task_type, params, inputs):
        setup = 0 if known(_key(inputs.get("asset") or "", params)) else (MEASURED_CREDITS.get("avatar_setup") or {}).get("credits")
        return price(params, inputs, setup)

    async def _avatar(self, c: httpx.AsyncClient, inp: dict, prm: dict) -> str:
        key = _key(inp["asset"], prm)
        aid = known(key)
        if aid:
            return aid
        uri = await self._upload(c, inp["image"])
        body = {"name": (prm.get("name") or "Presenter")[:50], "referenceImage": uri,
                "personality": "A calm, friendly presenter who speaks clearly to camera.",
                "voice": {"type": "runway-live-preset", "presetId": prm.get("voice") or "victoria"}}
        if prm.get("image_processing") in ("optimize", "none"):
            body["imageProcessing"] = prm["image_processing"]
        r = await c.post("/v1/avatars", json=body)
        if r.status_code >= 400:
            raise RuntimeError(f"Runway {r.status_code}: {r.text[:300]}")
        av = r.json()
        for _ in range(120):                       # PROCESSING -> READY, checked every 5 s (Runway's minimum)
            if av.get("status") == "READY":
                remember(key, av["id"])
                return av["id"]
            if av.get("status") == "FAILED":
                raise RuntimeError("Runway couldn't use this photo as a person: " + str(av.get("failureReason") or "no reason given"))
            await asyncio.sleep(5)
            g = await c.get(f"/v1/avatars/{av['id']}")
            g.raise_for_status()
            av = g.json()
        raise RuntimeError("Setting up the person took more than 10 minutes.")

    async def submit(self, job):
        inp, prm = job["inputs"], job["params"]
        async with self._client() as c:
            aid = await self._avatar(c, inp, prm)
            if inp.get("audio"):
                sp = {"type": "audio", "audio": await self._upload(c, inp["audio"])}
            else:
                sp = {"type": "text", "text": prm["text"][:5000], "voice": {"type": "preset", "presetId": prm.get("voice") or "victoria"}}
            r = await c.post("/v1/avatar_videos", json={"model": "gwm1_avatars", "avatar": {"type": "custom", "avatarId": aid}, "speech": sp})
            if r.status_code >= 400:
                raise RuntimeError(f"Runway {r.status_code}: {r.text[:300]}")
            return r.json()["id"]

    async def poll(self, task_id):
        return await super().poll(task_id)


__all__ = ["AvatarProvider", "PRESET_VOICES", "STATUS", "PollResult", "known", "remember", "price", "seconds_for"]
