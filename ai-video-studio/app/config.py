"""Settings for the studio. Everything a deployment changes lives here or in env vars.

White-label: the brand block is the only place the product name and colours are set,
so the same code can run under any company's name without edits elsewhere.
"""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.getenv("STUDIO_DATA_DIR", ROOT / "data"))
INPUTS = DATA / "inputs"
OUTPUTS = DATA / "outputs"
DB_PATH = DATA / "studio.db"
for d in (INPUTS, OUTPUTS):
    d.mkdir(parents=True, exist_ok=True)

BRAND = {
    "name": os.getenv("STUDIO_BRAND_NAME", "Aurum"),
    "name_ko": os.getenv("STUDIO_BRAND_NAME_KO", "아우름"),      # how it is said in Korean (speech recognition hears it)
    "tagline": os.getenv("STUDIO_BRAND_TAGLINE", "Creative AI studio"),
    "primary": os.getenv("STUDIO_BRAND_PRIMARY", "#ededf0"),
    "accent": os.getenv("STUDIO_BRAND_ACCENT", "#8f7bff"),
}

# Task types the studio offers. A provider declares which of these it can run.
TASKS = {
    "templates": {"label": "Templates", "hint": "Finished multi-step flows."},
    "canvas": {"label": "Canvas", "hint": "Cards joined by lines: try ideas side by side and branch from any result."},
    "timeline": {"label": "Timeline", "hint": "Edit by hand: clips, trims, music, voice and captions."},
    "model3d": {"label": "3D", "hint": "A product's 3D file: exact angles as product photos, and turntable clips. Free."},
    "office": {"label": "Office plan", "hint": "Who sits where, the rooms and the size of an office, drawn to scale. Free."},
    "photo_edit": {"label": "Photo clean-up", "hint": "Remove clutter or objects from a photo.", "hidden": True},
    "performance": {
        "label": "Dance & motion",
        "hint": "A photo of a person plus a reference dance video. The person performs the reference moves.",
    },
    "image_gen": {"label": "Images", "hint": "Generate images from a prompt and references."},
    "image_upscale": {"label": "Upscale", "hint": "Enlarge an image.", "hidden": True},
    "audio": {"label": "Audio", "hint": "Voiceover, sound effects and music."},
    "tts": {"label": "Voiceover", "hint": "", "hidden": True},
    "sfx": {"label": "Sound effect", "hint": "", "hidden": True},
    "music": {"label": "Music", "hint": "", "hidden": True},
    "video_sfx": {"label": "Sound for a video", "hint": "", "hidden": True},
    "dub": {"label": "Dub", "hint": "", "hidden": True},
    "mix": {"label": "Mix", "hint": "", "hidden": True},
    "video_upscale": {"label": "Upscale video", "hint": "", "hidden": True},
    "frame_rate": {"label": "Frame rate", "hint": "", "hidden": True},
    "text_to_video": {"label": "Video", "hint": "A prompt, optionally with a first frame."},
    "talking_video": {"label": "Talking person", "hint": "A person in a photo says a script.", "hidden": True},
    "face_blur": {"label": "Faces hidden", "hint": "A video with faces blurred or mosaicked, on this computer.", "hidden": True},
    "image_to_video": {"label": "Image to video", "hint": "Animate a still image.", "hidden": True},
    "video_edit": {"label": "Edit a video", "hint": "Change an existing clip with a written instruction."},
}

# Which provider "Auto" picks for each task, in order of preference.
# A company deployment changes this list, not the UI.
ROUTING = {
    # Kling first: in a side-by-side test it kept face and body far better than Act-Two,
    # which is built for facial and upper-body performance.
    "performance": ["kling", "runway", "mock"],
    "photo_edit": ["gemini_edit", "mock"],
    # Gen-4.5 first: 12 credits/s against Veo's 20-40. Veo when sound or 1080p is needed.
    # with "Auto", video goes through app/router.py, which reads each shot; this order is only its fallback
    "text_to_video": ["gen45", "veo_fast", "kling3", "veo", "mock"],
    "image_to_video": ["gen45", "veo_fast", "kling3", "kling4", "veo", "mock"],
    "video_edit": ["aleph", "mock"],
    "image_gen": ["nano2", "seedream", "gptimage", "ideogram", "nanopro", "gen4img", "mock"],
    "image_upscale": ["magnific", "mock"],
    "tts": ["voice_turbo", "voice_v3", "mock"],
    "sfx": ["sfx", "mock"],
    "music": ["music", "mock"],
    "video_sfx": ["mirelo", "mock"],
    "dub": ["dub", "mock"],
    "video_upscale": ["vupscale", "mock"],
    "frame_rate": ["framerate", "mock"],
    "talking_video": ["runway_avatar", "mock"],
}

# Runway Dev API. Facts from https://docs.dev.runwayml.com (read 2026-12-05):
# base URL, X-Runway-Version 2024-11-06, act_two = 5 credits per second,
# credits $0.01 each (https://docs.dev.runwayml.com/guides/pricing).
RUNWAY = {
    "base_url": os.getenv("RUNWAY_BASE_URL", "https://api.dev.runwayml.com"),
    "version": "2024-11-06",
    # Either a real key in RUNWAYML_API_SECRET, or RUNWAY_KEY_FROM_PROXY=1 when a network
    # proxy injects the Authorization header (as in a Claude Code cloud environment).
    "api_key": os.getenv("RUNWAYML_API_SECRET", ""),
    "key_from_proxy": os.getenv("RUNWAY_KEY_FROM_PROXY", "") == "1",
    "credits_per_second": {"act_two": 5},
    "usd_per_credit": 0.01,
    "ratios": ["720:1280", "1280:720", "960:960", "832:1104", "1104:832", "1584:672"],
}

POLL_SECONDS = 5  # Runway: "should not expect updates more frequent than once every five seconds"
MAX_UPLOAD_MB = 200


# Prices Runway's pricing page doesn't list, measured from the credit balance before and after one real call.
# A guess for voice design was 2-5 credits; it was 50 (it reads a ~107 s preview sample), 2026-12-08.
MEASURED_CREDITS = {
    "voice_design": {"credits": 50, "measured": "2026-12-08", "note": "eleven_ttv_v3 voice design from a text prompt"},
    # a first avatar video, set-up included, took 4 credits (9.0 s, 63-character Korean script); a second person's,
    # 7.7 s and 50 characters, also 4: setting a person up cost nothing, and the published rule (5 and 4) is an upper bound
    "avatar_setup": {"credits": 0, "measured": "2026-12-10", "note": "Runway POST /v1/avatars from a photo"},
}
