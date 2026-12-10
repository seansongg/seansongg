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

Both takes cost credits before anything could be checked, so the studio now also acts before the money is spent:
  - guard(): a prompt that quotes speech gets "say only these words, exactly, nothing else" added. The first take
    (without it) put invented syllables mid-line; the second (with it) didn't.
  - preflight(): before a take, the script is read for what went wrong in those takes, and the price line says so:
    Korean words with two final consonants (맑고 came out halting, "맑… 고"), words that repeat a syllable with a
    final consonant (쌀쌀 came out "싼슴"), numbers and Latin letters inside a Korean line, and more syllables than
    the clip has time for (the 8-second take spoke about 5.5 syllables a second).
  - halting(): after a take, a word spoken far more slowly than the rest is flagged ("맑고" took 0.39 s a
    syllable against about 0.16 for the others).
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


HANGUL = re.compile(r"[\uac00-\ud7a3]")
GUARD = ("The speaker says only the quoted words, exactly as written, clearly and at an even pace, "
         "with no other words, syllables or sounds before, between or after them.")
DOUBLE_FINAL = {3, 9, 10, 11, 12, 13, 14, 15, 18}        # ㄳ ㄺ ㄻ ㄼ ㄽ ㄾ ㄿ ㅀ ㅄ (index of the final consonant)
SYL_PER_SEC = 5.5                                       # measured on the 8-second Veo take, 2026-12-10


def guard(prompt: str, audio: bool) -> str:
    """The prompt with the say-only-this line added, when it quotes speech and has sound."""
    if not audio or not QUOTED.search(prompt or "") or "only the quoted words" in prompt:
        return prompt
    return prompt.rstrip() + " " + GUARD


def _final(ch: str) -> int:
    return (ord(ch) - 0xAC00) % 28 if HANGUL.match(ch) else 0


def syllables(text: str) -> int:
    """Spoken syllables, roughly: one per Hangul or CJK character, one per three Latin letters, two per digit."""
    t = PUNCT.sub("", text)
    return len(CJK.findall(t)) + len(re.findall(r"[A-Za-z]", t)) // 3 + 2 * len(re.findall(r"\d", t))


def preflight(prompt: str, seconds: float, audio: bool = True) -> list[str]:
    """What in the quoted script is likely to come out wrong, said before the take is paid for."""
    if not audio:
        return []
    script = " ".join(m.group(1).strip() for m in QUOTED.finditer(prompt or ""))
    if not script:
        return []
    out = []
    if HANGUL.search(script):
        words = [w for w in PUNCT.split(script) if w]
        hard = [w for w in words if any(_final(c) in DOUBLE_FINAL for c in w)]
        rep = [w for w in words if w not in hard and any(a == b and _final(a) for a, b in zip(w, w[1:]))]
        if hard:
            out.append("Words with two final consonants often come out halting or wrong: " + ", ".join(hard)
                       + ". A plainer word is safer.")
        if rep:
            out.append("A repeated syllable is often said wrong: " + ", ".join(rep) + ". A plainer word is safer.")
        odd = [w for w in words if re.search(r"[A-Za-z0-9]", w)]
        if odd:
            out.append("Numbers and Latin letters in a Korean line are often read wrongly: " + ", ".join(odd)
                       + ". Write them out in Hangul.")
    n, room = syllables(script), max(1.0, seconds - 1.5) * SYL_PER_SEC
    if n > room:
        out.append(f"{n} syllables is more than {seconds:g} s holds (about {int(room)}): it may be rushed or cut. "
                   "Shorten it or choose a longer clip.")
    return out


def _gap(loud: list[float] | None, start: float, end: float, step: float) -> bool:
    """A silence of 80 ms or more between sounds inside start..end (loud: dB per step-second frame). A comma's pause
    caught at the edge of a word ("맑고, 아침": 40 ms of 맑고 then the pause, inside 아침's timing) doesn't count."""
    if not loud:
        return True                                    # no sound to look at: timing alone decides
    f = loud[int(start / step):int(end / step) + 1]
    if not f:
        return False
    top = max(f)
    runs = []                                          # [quiet?, frames] stretches of sound and silence
    for v in f:
        q = v < top - 20
        if runs and runs[-1][0] == q:
            runs[-1][1] += 1
        else:
            runs.append([q, 1])
    short = round(0.06 / step)                         # a sliver of sound at an edge is the next word's bleed
    while runs and (runs[0][0] or runs[0][1] < short):
        runs.pop(0)
    while runs and (runs[-1][0] or runs[-1][1] < short):
        runs.pop()
    best = max((n for q, n in runs if q), default=0)
    return best * step >= 0.08


def halting(words: list, loud: list[float] | None = None, step: float = 0.02) -> list[str]:
    """Words that stall: said over 1.4 times the usual time a syllable (at least 0.28 s) with a silence inside.
    "맑고" came out "맑… 고": 0.32 s a syllable against about 0.2, with 0.1 s of silence between its two syllables.
    The recogniser's word timings alone are too rough, so the sound is looked at too. The last word of each stretch
    of speech is left out: its end runs into the silence after it."""
    rates, rows = [], []
    for seg in words:
        for start, end, w in seg[:-1]:
            n = syllables(w)
            if n:
                r = (float(end) - float(start)) / n
                rates.append(r)
                rows.append((w.strip(), r, float(start), float(end)))
    if len(rates) < 4:
        return []
    med = sorted(rates)[len(rates) // 2]
    return [PUNCT.sub("", w) for w, r, a, b in rows if r > 1.4 * med and r >= 0.28 and _gap(loud, a, b, step)]


def loudness(video: Path, step: float = 0.02) -> list[float]:
    """The sound's level in dB, one value per step seconds."""
    import subprocess

    import numpy as np
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-vn", "-ac", "1", "-ar", "16000", "-f", "s16le", "-"],
                         capture_output=True, check=True).stdout
    a = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768
    n = int(16000 * step)
    return [float(20 * np.log10(np.sqrt((a[i:i + n] ** 2).mean()) + 1e-9)) for i in range(0, len(a) - n + 1, n)]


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


def compare(script: str, heard: str, slow: list[str] | None = None) -> dict:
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
    slow = slow or []
    ok = ratio >= 0.8 and not extra and not missing and not unclear and not slow
    return {"verdict": "ok" if ok else "warn", "match": round(ratio, 2), "heard": heard.strip(), "script": script,
            "extra": extra, "missing": missing, "unclear": unclear, "slow": slow}


def check(video: Path, script: str) -> dict | None:
    """Listen to the video and compare. None when speech recognition isn't installed on this computer."""
    from . import voice, youtube
    if not youtube.can_transcribe():
        return None
    segs = youtube.transcribe(Path(video), voice.lang_of(script))
    try:
        loud = loudness(Path(video))
    except Exception:
        loud = None
    slow = halting([s.get("words") or [] for s in segs], loud)
    return compare(script, " ".join(s["text"] for s in segs), slow)
