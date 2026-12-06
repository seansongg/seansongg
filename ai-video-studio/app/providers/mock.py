"""Offline provider for demos and tests: no network, no cost.

It "renders" for about 12 seconds and returns the reference video as the output,
so the whole flow (upload, queue, progress, result, usage log) can be tried without a key.
"""
import time

from .base import Estimate, PollResult, Provider

RENDER_SECONDS = 12
_tasks: dict[str, dict] = {}


class MockProvider(Provider):
    id = "mock"
    name = "Mock (offline demo)"
    model = "mock-1"
    tasks = {"performance", "photo_edit", "text_to_video", "image_to_video"}

    def estimate(self, task_type, params, inputs):
        return Estimate(seconds=inputs.get("reference_seconds") or 5, credits=0, usd=0,
                        note="Demo only: returns the input unchanged.")

    async def submit(self, job):
        tid = "mock_" + job["id"]
        inp = job["inputs"]
        out = inp.get("image") or inp.get("reference") or inp.get("character")
        _tasks[tid] = {"start": time.time(), "output": out}
        return tid

    async def poll(self, task_id):
        t = _tasks.get(task_id)
        if not t:  # server restarted mid-render
            return PollResult(status="failed", error="Mock task lost after restart.")
        p = (time.time() - t["start"]) / RENDER_SECONDS
        if p < 1:
            return PollResult(status="running", progress=round(p, 2))
        return PollResult(status="succeeded", progress=1, output=t["output"], credits=0)
