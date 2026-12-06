"""The adapter contract. Every model vendor (or a self-hosted GPU box) is one Provider.

The rest of the app only talks to this interface, so swapping Runway for Veo, Firefly or an
in-house model means adding one file here and one line in config.ROUTING.
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class Estimate:
    seconds: float | None
    credits: float | None
    usd: float | None
    note: str = ""


@dataclass
class PollResult:
    status: str               # running, succeeded, failed, cancelled
    progress: float = 0.0     # 0..1
    output: str | None = None  # https URL or local file path
    error: str | None = None
    credits: float | None = None


class Provider(ABC):
    id: str
    name: str
    model: str
    tasks: set[str]

    def options(self) -> dict:
        """Per-task choices the UI offers (durations, ratios, sound). Empty when fixed."""
        return {}

    def check(self, task_type: str, params: dict) -> None:
        """Raise ValueError if params are outside what the vendor accepts."""
        return None

    def available(self) -> tuple[bool, str]:
        """(usable now?, reason shown in the UI when not)."""
        return True, ""

    @abstractmethod
    def estimate(self, task_type: str, params: dict, inputs: dict) -> Estimate: ...

    @abstractmethod
    async def submit(self, job: dict) -> str:
        """Start the generation; return the vendor's task id."""

    @abstractmethod
    async def poll(self, task_id: str) -> PollResult: ...

    async def cancel(self, task_id: str) -> None:
        return None
