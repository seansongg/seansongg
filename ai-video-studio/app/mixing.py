"""Sound mixes as jobs, so they can be rebuilt: a mix remembers its stems (voice, music, effects),
which makes language versions a swap of the voice stem instead of a dub of the finished sound."""
import asyncio
import json

from . import assets, finishing, store
from .config import OUTPUTS


async def run_mix(parent: dict, layers: list[dict], original: float, duck: bool, label: str = "",
                  extra_params: dict | None = None) -> dict:
    """layers: [{asset, kind, volume, start}] (asset ids). Creates a finished 'mix' job."""
    src = OUTPUTS / parent["output_path"]
    resolved = []
    for l in layers:
        a = assets.get(l["asset"])
        resolved.append({"path": a["path"], "kind": l["kind"], "volume": l.get("volume", 1), "start": l.get("start", 0),
                         "offset": l.get("offset", 0)})
    params = {"prompt": label or ("Sound mix: " + ", ".join(l["kind"] for l in layers)),
              "layers": layers, "original": original, "duck": duck, "base": parent["id"], **(extra_params or {})}
    job = store.create_job(task_type="mix", provider="local", model="ffmpeg", params=params,
                           inputs={"reference_url": f"/files/outputs/{parent['output_path']}"},
                           project_code=parent.get("project_code"), parent_id=parent["id"])
    store.update_job(job["id"], status="running", progress=0.5)
    out = OUTPUTS / f"{job['id']}.mp4"
    try:
        await asyncio.to_thread(finishing.mix, src, out, original, resolved, duck)
    except RuntimeError as e:
        store.update_job(job["id"], status="failed", error=str(e)[:500])
        raise
    extra = {"reference_url": f"/files/outputs/{parent['output_path']}"}
    thumb = OUTPUTS / f"{job['id']}_thumb.jpg"
    if await asyncio.to_thread(finishing.poster, out, thumb):
        extra["thumb"] = thumb.name
    store.update_job(job["id"], status="succeeded", progress=1, output_path=out.name, inputs=json.dumps(extra))
    return store.get_job(job["id"])


async def finish_localised_voice(tts_job: dict, voice_asset: str) -> None:
    """Called when a language voiceover is ready: rebuild the mix with it in place of the voice."""
    loc = tts_job["inputs"].get("localise") or {}
    mix_job = store.get_job(loc.get("mix_id", ""))
    base = store.get_job((mix_job or {}).get("params", {}).get("base", ""))
    if not mix_job or not base:
        return
    p = mix_job["params"]
    layers = [({**l, "asset": voice_asset} if l["kind"] == "voice" else l) for l in p["layers"]]
    await run_mix(base, layers, p.get("original", 1.0), p.get("duck", True),
                  label=f"{loc.get('lang_name', loc.get('lang'))} version", extra_params={"lang": loc.get("lang")})

