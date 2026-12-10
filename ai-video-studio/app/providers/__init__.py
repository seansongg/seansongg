"""Provider registry. Add a vendor: write providers/<vendor>.py and list it here."""
from ..config import ROUTING
from .base import Provider
from .generate import (AlephProvider, FrameRate, Gen45Provider, Kling3Provider, Kling4VideoProvider, VeoFastProvider,
                       VeoProvider, VideoUpscale)
from .image_edit import GeminiEditProvider
from .audio import AUDIO_PROVIDERS
from .avatar import AvatarProvider
from .images import IMAGE_PROVIDERS
from .kling import KlingProvider
from .mock import MockProvider
from .runway import RunwayProvider
from .still import StillMoveProvider

PROVIDERS: dict[str, Provider] = {
    p.id: p for p in (KlingProvider(), RunwayProvider(), GeminiEditProvider(), Gen45Provider(),
                      VeoProvider(), VeoFastProvider(), Kling3Provider(), Kling4VideoProvider(), AlephProvider(), VideoUpscale(), FrameRate(), *IMAGE_PROVIDERS, *AUDIO_PROVIDERS,
                      StillMoveProvider(), AvatarProvider(), MockProvider())
}


def pick(task_type: str, requested: str = "auto") -> Provider:
    """Explicit choice if usable, else the first usable provider in the routing list."""
    if requested and requested != "auto":
        p = PROVIDERS.get(requested)
        if not p or task_type not in p.tasks:
            raise ValueError(f"{requested} cannot run {task_type}.")
        ok, why = p.available()
        if not ok:
            raise ValueError(why)
        return p
    for pid in ROUTING.get(task_type, []):
        p = PROVIDERS[pid]
        if task_type in p.tasks and p.available()[0]:
            return p
    raise ValueError(f"No provider is set up for {task_type}.")
