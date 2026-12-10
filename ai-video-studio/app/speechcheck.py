"""Does a generated video say what its script says? Checked on this computer after the video is made.

Veo 3.1 Fast, asked to say "안녕하세요, 오늘의 날씨입니다.", said "안녕하세요 온치컨의 오토허교 오늘의 날씨입니다.":
syllables that are not words, in the middle of the line (2026-12-10). The picture was good, so it would have been
easy to use without hearing it closely. Every video made with a script (a talking person, or a clip whose prompt
quotes what someone says) is now listened to with the speech recognition the studio already has, and compared
with the script: words that are not in it, or a line that came out very different, are flagged on the video.

The 8-second take said "쌀쌀하겠습니다" as "싼슴하겠습니다" (both speech models heard it so) and the check passed
it, because a word that loosely resembles a script word counted as said (2026-12-10). A Korean, Japanese or Chinese
word heard with two or more syllables different from its script word is now flagged as unclear; one syllable off
("아우름" heard "아우룸") is still taken as the recogniser mishearing a name.
"""
import re
from difflib import SequenceMatcher
from pathlib import Path

QUOTED = re.compile(r"[\"“”「『]([^\"“”」』]{2,300})[\"“”」』]")
PUNCT = re.compile(r"[\s.,!?;:'\"“”‘’()\[\]{}…·~\-–—。、，！？「」『』]+")


def script_of(job: dict) -> str | None:
    """What the video is meant to say: a talking person's script, or the words a clip's prompt quotes (with sound)."""
    p = job.get("params") or {}
    if job.get("task_type") == "talking_video":
        return (p.get("text") or p.get("script") or p.get("prompt") or "").strip() or None
    if job.get("task_type") in ("image_to_video", "text_to_video") and p.get("audio"):
        said = [m.group(1).strip() for m in QUOTED.finditer(p.get("prompt") or "")]
        return " ".join(said) or None
    return None


CJK = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")


def _norm(s: str) -> str:
    return PUNCT.sub("", s).lower()


def _off(a: str, b: str) -> int:
    """Characters of the longer word that the other one doesn't match."""
    m = SequenceMatcher(None, a, b)
    return max(len(a), len(b)) - sum(x.size for x in m.get_matching_blocks())


def _unclear(heard: str, said: str) -> bool:
    """A heard word that resembles its script word but is not it: two syllables off in Korean / Japanese / Chinese,
    or under three-quarters alike in other scripts."""
    if CJK.search(said):
        return _off(heard, said) >= 2
    return SequenceMatcher(None, heard, said).ratio() < 0.75


def compare(script: str, heard: str) -> dict:
    """How closely what was heard follows the script; words heard that the script doesn't have."""
    s, h = _norm(script), _norm(heard)
    ratio = SequenceMatcher(None, s, h).ratio() if s or h else 1.0
    words = [w for w in PUNCT.split(script) if w]
    extra, unclear = [], []
    for w in (x for x in PUNCT.split(heard) if x):
        n = _norm(w)
        if not n or n in s:
            continue
        best = max(words, key=lambda x: SequenceMatcher(None, n, _norm(x)).ratio(), default="")
        if best and SequenceMatcher(None, n, _norm(best)).ratio() >= 0.6:
            if _unclear(n, _norm(best)):
                unclear.append(f"{w} ≠ {best}")
            continue
        extra.append(w)
    missing = [w for w in words if _norm(w) and _norm(w) not in h
               and not any(SequenceMatcher(None, _norm(w), _norm(x)).ratio() >= 0.6 for x in PUNCT.split(heard) if x)]
    ok = ratio >= 0.8 and not extra and not missing and not unclear
    return {"verdict": "ok" if ok else "warn", "match": round(ratio, 2), "heard": heard.strip(), "script": script,
            "extra": extra, "missing": missing, "unclear": unclear}


def check(video: Path, script: str) -> dict | None:
    """Listen to the video and compare. None when speech recognition isn't installed on this computer."""
    from . import voice, youtube
    if not youtube.can_transcribe():
        return None
    segs = youtube.transcribe(Path(video), voice.lang_of(script))
    return compare(script, " ".join(s["text"] for s in segs))
