"""Cut on the beat: find the music's beats and move each cut onto one.

Cuts that land on the beat feel edited; cuts a little off it feel accidental. The music for a film is made after
the clips are joined, so once it exists, each shot's end is trimmed back (never stretched: there is nothing after
a clip's last frame) to the nearest beat within a second, keeping every shot at least 2.5 s long. Beats come from
the music itself: how much the sound changes moment to moment (spectral flux), its steady pulse (autocorrelation,
60-180 BPM) and where that pulse falls. Numpy only.
"""
import subprocess
from pathlib import Path

import numpy as np

SR = 11025
HOP = 128
MAX_TRIM = 1.0          # a shot gives up at most this much of its end to land on a beat
MIN_SHOT = 2.5          # and stays at least this long


def _samples(path: Path) -> np.ndarray:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                         capture_output=True, check=True, timeout=120).stdout
    return np.frombuffer(raw, np.float32)


def onset_envelope(x: np.ndarray) -> np.ndarray:
    """How much the sound changes at each moment (half-wave rectified spectral flux on a log spectrum)."""
    n = 1024
    if len(x) < n * 2:
        return np.zeros(1, np.float32)
    frames = np.lib.stride_tricks.sliding_window_view(x, n)[::HOP] * np.hanning(n)
    mag = np.log1p(np.abs(np.fft.rfft(frames, axis=1)) * 10)
    flux = np.maximum(0, np.diff(mag, axis=0)).sum(axis=1)
    flux = np.concatenate([[0], flux])
    flux -= np.convolve(flux, np.ones(16) / 16, mode="same")        # what stands out from its surroundings
    return np.maximum(flux, 0).astype(np.float32)


def beats(path: Path) -> tuple[list[float], float | None]:
    """The beat times in seconds and the tempo (BPM); ([], None) when the music has no steady pulse."""
    env = onset_envelope(_samples(path))
    fps = SR / HOP
    if env.size < fps * 4 or env.max() <= 0:
        return [], None
    e = env - env.mean()
    ac = np.correlate(e, e, mode="full")[e.size - 1:]
    lo, hi = int(fps * 60 / 180), int(fps * 60 / 60)
    lags = np.arange(lo, min(hi, ac.size - 1))
    if lags.size == 0:
        return [], None
    w = np.exp(-0.5 * (np.log2(lags / (fps * 60 / 110)) / 0.9) ** 2)    # prefer tempos near 110 BPM
    k = int(lags[np.argmax(ac[lags] * w)])
    if ac[k] <= 0.1 * ac[0]:
        return [], None                                                 # no steady pulse: leave the cuts alone
    # the period between frames (a whole number of frames drifted 0.3 s over 15 s on a 120 BPM click track)
    a, b, c = ac[k - 1], ac[k], ac[k + 1]
    period = k + (0.5 * (a - c) / (a - 2 * b + c) if (a - 2 * b + c) != 0 else 0.0)
    n = int((env.size - 1) / period)
    best, phase = -1.0, 0.0
    for p in np.arange(0, period, 0.5):
        idx = np.round(p + period * np.arange(n)).astype(int)
        idx = idx[idx < env.size]
        sc = float(env[idx].sum())
        if sc > best:
            best, phase = sc, p
    # each value describes a window starting at its frame: the beat is at the window's middle, not its start
    centre = 512 / SR
    times = [(phase + i * period) / fps + centre for i in range(n + 1) if (phase + i * period) < env.size]
    return [round(float(t), 3) for t in times], round(float(60 * fps / period), 1)


def snap_cuts(lengths: list[float], beat_times: list[float], max_trim: float = MAX_TRIM,
              min_shot: float = MIN_SHOT) -> list[float]:
    """New shot lengths with each cut (and the end) moved back onto a beat where one is near enough."""
    if not beat_times:
        return list(lengths)
    bt = np.array(beat_times)
    out, start = [], 0.0
    for ln in lengths:
        end = start + ln
        ok = bt[(bt <= end + 1e-6) & (bt >= end - max_trim) & (bt - start >= min_shot)]
        new = float(ok.max() - start) if ok.size else ln
        out.append(round(new, 3))
        start += new
    return out
