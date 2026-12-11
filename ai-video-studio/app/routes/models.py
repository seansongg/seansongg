"""Request models shared by several route files."""
from pydantic import BaseModel, Field


class GenReq(BaseModel):
    provider: str = "auto"
    prompt: str = Field(min_length=3, max_length=1000)
    image: str | None = None          # asset id of a first frame -> image_to_video
    duration: int = 5
    ratio: str = "720:1280"
    audio: bool | None = None         # None: on Auto the shot's words decide (speech, a click); a named model makes sound
    project_code: str = ""
    takes: int = Field(1, ge=1, le=4)
    board: str | None = None
    brand: bool = False               # add the brand kit's look and people line
    camera: str | None = Field(None, max_length=40)   # the named camera move, kept for what the studio learns
    priority: str = "balanced"        # Auto only: balanced (cost of a usable clip), cheapest, best
    compare: bool = False             # Auto only: also one take on the runner-up model, side by side
    used: float | None = Field(None, ge=0.3, le=15)   # free still move only: seconds of the clip the film uses
    quote: bool = False               # only say what it would cost; start nothing
    sweep: bool = False               # free still move only: a key light crosses the picture (an ad revealed by light)


class ImageRef(BaseModel):
    asset: str
    tag: str | None = None
    person: bool = False


class ImageReq(BaseModel):
    provider: str = "auto"
    prompt: str = Field(min_length=3, max_length=3000)
    aspect: str = "1:1"
    count: int = Field(4, ge=1, le=4)
    quality: str | None = None
    refs: list[ImageRef] = Field(default_factory=list, max_length=16)
    project_code: str = ""
    parent_id: str | None = None      # set by "Vary"
    board: str | None = None
    brand: bool = False               # add the brand kit's look and people line
    quote: bool = False               # only say what it would cost; start nothing


class AudioReq(BaseModel):
    kind: str = Field(pattern="^(tts|sfx|music)$")
    provider: str = "auto"
    text: str | None = Field(None, max_length=5000)        # voiceover script
    prompt: str | None = Field(None, max_length=4000)      # sound effect / music description
    voice: str = "Maya"
    speed: float | None = Field(None, ge=0.7, le=1.2)
    stability: float | None = Field(None, ge=0, le=1)    # lower: wider emotional range
    style: float | None = Field(None, ge=0, le=1)        # higher: more of the speaker's own manner
    language: str | None = Field(None, max_length=8)
    duration: float | None = Field(None, ge=0.5, le=600)
    loop: bool = False
    instrumental: bool | None = None
    takes: int = Field(1, ge=1, le=4)
    project_code: str = ""
    quote: bool = False               # only say what it would cost; start nothing
    brand_kit: str | None = None       # whose pronunciations: a run's own brand, else the one in use
