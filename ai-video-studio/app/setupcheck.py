"""Setup check: does this computer have what the studio needs, and what to do about what's missing.

A colleague setting the studio up for the first time only found out at the first failure that ffmpeg, the fonts
for Korean, or the speech recogniser were missing (health only answered yes or no for a few of them). This lists
every part, whether it is needed or optional, what it is for, and the one thing to do on this kind of computer.
"""
import os
import platform
import shutil
import sys

from .config import DATA


def _os() -> str:
    s = platform.system()
    return {"Darwin": "mac", "Windows": "windows"}.get(s, "linux")


FIX = {
    "ffmpeg": {"mac": "brew install ffmpeg (or run start-mac.command again)", "windows": "winget install ffmpeg",
               "linux": "sudo apt-get install -y ffmpeg"},
    "fonts": {"mac": "macOS has them; if not, install Apple SD Gothic Neo / Hiragino from Font Book",
              "windows": "Settings → Time & language → Language: add Korean, Japanese and Chinese (their fonts come with them)",
              "linux": "sudo apt-get install -y fonts-noto-cjk"},
    "whisper": {"any": "pip install -r requirements-youtube.txt (the model downloads once, about 500 MB)"},
    "python": {"any": "Install Python 3.10 or newer, then run the start script again"},
    "disk": {"any": "Free some space: old results live in the data folder (outputs/)"},
    "write": {"any": "The data folder must be writable by the user running the studio (STUDIO_DATA_DIR)"},
    "faces": {"any": "The face model ships with the code (app/models); get a fresh copy of the code"},
    "runway": {"any": "Set RUNWAYML_API_SECRET, or press Enter at the start for the offline demo (no cost)"},
    "claude": {"any": "Optional: set ANTHROPIC_API_KEY to turn on picture checks and translation"},
    "signin": {"any": "For a team: put the studio behind the company sign-in and set STUDIO_AUTH=header (see deploy/)"},
}


def _fix(key: str) -> str:
    f = FIX[key]
    return f.get(_os()) or f.get("any", "")


def items() -> list[dict]:
    """[{key, label, ok, need: "needed" | "optional", what, fix}]"""
    from . import faces, review, voice, youtube
    out = []

    def add(key, label, ok, need, what, fix_key=None):
        out.append({"key": key, "label": label, "ok": bool(ok), "need": need, "what": what,
                    "fix": "" if ok else _fix(fix_key or key)})
    add("python", f"Python {sys.version_info.major}.{sys.version_info.minor}", sys.version_info >= (3, 10), "needed",
        "Runs the studio.")
    add("ffmpeg", "ffmpeg", shutil.which("ffmpeg") and shutil.which("ffprobe"), "needed",
        "Every video step: cuts, captions, formats, sound.")
    try:
        p = DATA / ".write-test"
        p.write_text("ok")
        p.unlink()
        writable = True
    except OSError:
        writable = False
    add("write", "Data folder can be written", writable, "needed", "Uploads, results and the database.")
    free = shutil.disk_usage(DATA).free / 1e9
    add("disk", f"Free disk space: {free:.0f} GB", free >= 5, "needed", "Videos take room; 5 GB or more is safe.")
    langs = (("한", "ko"), ("日本", "ja"), ("中文", "zh"))
    missing = [lang for t, lang in langs if voice.caption_font(t, None, lang)[0] is None]
    add("fonts", "Fonts for Korean, Japanese and Chinese" + (f" (missing: {', '.join(missing)})" if missing else ""),
        not missing, "needed", "Captions and ad lines in those languages; without them letters print as boxes.")
    add("faces", "Face finder model", faces.MODEL.exists(), "needed",
        "Captions that avoid faces, thumbnails, hiding faces, the keep-faces-in rule.")
    add("whisper", "Speech recognition (Whisper)", youtube.can_transcribe(), "optional",
        "YouTube captions, the speech check on talking videos.")
    add("runway", "Runway key", os.getenv("RUNWAYML_API_SECRET") or os.getenv("RUNWAY_KEY_FROM_PROXY"), "optional",
        "Making new pictures, video and voice. Without it, the offline demo runs at no cost.")
    add("claude", "Claude (picture checks, translation)", review.available(), "optional",
        "Checking generated pictures against the product, translating ad lines.")
    # "Ready" with sign-in off read as ready for a team, while anyone could change the brand rules (2026-12-12)
    from . import auth
    add("signin", "Sign-in for a team", auth.mode() != "off", "team",
        "With sign-in off, anyone who can open the studio can change the brand rules, the AI label and the budgets. "
        "Fine for a demo on one computer.")
    return out


def summary() -> dict:
    it = items()
    ready = all(i["ok"] for i in it if i["need"] == "needed")
    return {"os": _os(), "ready": ready, "team_ready": ready and all(i["ok"] for i in it if i["need"] == "team"), "items": it}


if __name__ == "__main__":                              # check-mac.command prints this
    s = summary()
    for i in s["items"]:
        mark = "OK " if i["ok"] else ("!! " if i["need"] == "needed" else "-- ")
        print(f"{mark}{i['label']}" + ("" if i["ok"] else f"\n     → {i['fix']}"))
    print(("\nReady." if s["team_ready"] else "\nReady for a demo on this computer. For a team, turn sign-in on.")
          if s["ready"] else "\nSomething needed is missing (marked !!).")
