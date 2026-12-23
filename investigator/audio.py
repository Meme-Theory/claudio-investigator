"""Audio check: does a recording carry the fingerprint of a known neural music generator?

A generator turns a compact code into sound through a stack of upsampling layers. Each layer leaves
faint, steady tones at exact multiples of (sample rate / upsampling factor): every 200 Hz in Suno,
every 689 Hz in MiniMax Music 3. The last layers also leave a fixed ripple across the spectrum. Both
stay put whatever the music does, so they survive averaging over a whole song while the music
averages out.

The check looks at the average spectrum of up to four minutes of audio and measures:

  lines    narrow lines at the frequencies where an upsampling layer can leave one
  combs    how strongly such lines repeat at one regular spacing
  ripple   slow bumps and dips across the band

A linear model with one class per generator, plus "human", turns these into a score. Playing a track
faster or slower moves the whole fingerprint, so the check also looks for a comb at any spacing,
undoes the speed change it implies, and scores again against a stricter bar.

A score above the bar means the recording looks like generator output. A score below it means no
known fingerprint was found, which is not proof that a person made it.
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass
from functools import cache
from hashlib import sha256
from itertools import product
from pathlib import Path
from typing import NamedTuple

import av
import numpy as np
import scipy.fft
from scipy.ndimage import maximum_filter1d, median_filter, uniform_filter1d
from scipy.special import logsumexp

RATE = 44_100
MAX_SECONDS = 240
MIN_SECONDS = 15
WINDOW = 32_768  # 1.35 Hz per bin: fine enough to tell a steady tone from a codec's structure
HOP = WINDOW // 2
BIN = RATE / WINDOW
FIRST, LAST = int(4_000 / BIN), int(16_500 / BIN)
FREQ = np.arange(FIRST, LAST) * BIN
LOW, HIGH = 5_000, 15_000  # above most musical partials, below the cut-offs of common codecs
NOISE_FLOOR = -60  # dB per bin, about the rounding noise of a 16-bit file

MODEL_PATH = Path(__file__).with_name("audio_model.npz")


class AudioError(Exception):
    """The recording cannot be scored: unreadable, too short, silent, or without treble."""


def _band(low: float, high: float) -> slice:
    return slice(*np.searchsorted(FREQ, (low, high)))


# ---------- file -> average spectrum ----------


def load(path: str | Path) -> tuple[np.ndarray, float]:
    """Mono samples at 44.1 kHz from the middle of a file (at most MAX_SECONDS), and its full length."""
    blocks: list[np.ndarray] = []
    try:
        with av.open(str(path)) as container:
            stream = next((s for s in container.streams if s.type == "audio"), None)
            if stream is None:
                raise AudioError("no audio in this file")
            if stream.duration:
                seconds = float(stream.duration * stream.time_base)
            else:
                seconds = (container.duration or 0) / av.time_base
            skip = max(0.0, (seconds - MAX_SECONDS) / 2)
            if skip:
                with contextlib.suppress(av.FFmpegError):  # not seekable: decode from the start
                    container.seek(int(skip * av.time_base))
            resampler = av.AudioResampler(format="fltp", layout="stereo", rate=RATE)
            total = 0
            for packet in container.demux(stream):
                try:
                    frames = packet.decode()
                except av.InvalidDataError:  # a damaged packet: skip it, as players do
                    continue
                for frame in frames:
                    if frame.time is not None and frame.time + frame.samples / frame.sample_rate < skip:
                        continue
                    for part in resampler.resample(frame):
                        blocks.append(part.to_ndarray().mean(0))
                        total += len(blocks[-1])
                if total >= MAX_SECONDS * RATE:
                    break
            blocks += [part.to_ndarray().mean(0) for part in resampler.resample(None)]
    except (av.FFmpegError, OSError, ValueError) as e:
        raise AudioError(f"cannot read this file: {getattr(e, 'strerror', None) or e}") from e
    if not blocks:
        raise AudioError("no readable audio in this file")
    samples = np.concatenate(blocks)[: MAX_SECONDS * RATE].astype(np.float32)
    return samples, seconds or len(samples) / RATE


def spectrum(samples: np.ndarray) -> np.ndarray:
    """Average level in dB at each frequency in FREQ, over the parts of the recording that are not silent."""
    if len(samples) < MIN_SECONDS * RATE:
        raise AudioError(f"shorter than {MIN_SECONDS} seconds")
    window = np.hanning(WINDOW).astype(np.float32)
    frames = np.lib.stride_tricks.sliding_window_view(samples, WINDOW)[::HOP]
    total, count = np.zeros(LAST - FIRST), 0
    for i in range(0, len(frames), 64):
        bins = scipy.fft.rfft(frames[i : i + 64] * window, axis=1)[:, FIRST:LAST]
        level = 10 * np.log10(np.abs(bins) ** 2 + 1e-12)
        level = level[level.mean(1) > -90]
        total += level.sum(0)
        count += len(level)
    if count * HOP < MIN_SECONDS * RATE / 2:
        raise AudioError("almost silent")
    average = (total / count).astype(np.float32)
    if np.median(average[_band(11_500, HIGH)]) < NOISE_FLOOR:
        raise AudioError("no treble to examine, probably a low-quality copy")
    return average


# ---------- average spectrum -> features ----------


def _bins(spacing: float, low: float = LOW, high: float = HIGH) -> np.ndarray:
    """Bins of the multiples of `spacing` between `low` and `high`."""
    multiples = np.arange(np.ceil(low / spacing), np.floor(high / spacing) + 1) * spacing
    return np.round((multiples - FREQ[0]) / BIN).astype(int)


# Spacings to look for: common sample rates divided by the block sizes that layers, codecs and
# plugins work in. The model needs the codecs' and plugins' spacings too, to tell them apart from a
# generator's.
SPACINGS = sorted(
    {
        rate / (2**a * 3**b * 5**c)
        for rate in (32_000, 44_100, 48_000)
        for a, b, c in product(range(5, 13), range(3), range(3))
        if 10 <= rate / (2**a * 3**b * 5**c) <= 1_600
    }
)
LINE_BINS = np.union1d(_bins(44_100 / 2_048), _bins(48_000 / 1_920))
RIPPLE_BINS = np.arange(len(FREQ))[_band(4_100, HIGH)][::24]

# Features are small integers: lines and ripple in steps of 0.2 dB, combs in steps of 0.5.
STEP_DB, STEP_COMB = 0.2, 0.5
WIDTH = len(LINE_BINS) + len(SPACINGS) + len(RIPPLE_BINS)


def _heights(level: np.ndarray) -> np.ndarray:
    """How far each bin, or a direct neighbour, rises above the local median, in dB."""
    return maximum_filter1d(level - median_filter(level, 61, mode="nearest"), 3, mode="nearest")


def _comb(heights: np.ndarray, bins: np.ndarray) -> float:
    """Average height at `bins` in standard errors above the whole band."""
    band = heights[_band(LOW, HIGH)]
    return (heights[bins].mean() - band.mean()) / (band.std() + 1e-6) * np.sqrt(len(bins))


def features(level: np.ndarray) -> np.ndarray:
    """Line heights, comb scores and ripple of one average spectrum, as int8."""
    heights = _heights(level)
    lines = np.clip(heights[LINE_BINS], 0, 3)
    capped = np.clip(heights, 0, 4)  # so that one loud tone cannot pass for a comb
    combs = np.clip([_comb(capped, _bins(s)) for s in SPACINGS], -5, 30)
    smooth = uniform_filter1d(level, 24, mode="nearest") - uniform_filter1d(level, 301, mode="nearest")
    ripple = np.clip(smooth[RIPPLE_BINS], -3, 3)
    values = np.concatenate([lines / STEP_DB, combs / STEP_COMB, ripple / STEP_DB])
    return np.round(values).astype(np.int8)


# ---------- features -> score ----------


# For each spacing, the finer ones whose combs contain all its lines: 100, 50, 25, ... for 200
FINER = {
    i: finer
    for i, spacing in enumerate(SPACINGS)
    if (finer := [j for j, s in enumerate(SPACINGS) if spacing / s > 1.5 and abs(spacing / s - round(spacing / s)) < 1e-6])
}


def _pattern(steps: np.ndarray) -> np.ndarray:
    """Each row relative to its own average and spread.

    How strong lines and ripple are overall depends on the music, whoever made it: a drone has a
    smoother spectrum than a drum loop. Only their pattern says something about a generator.
    """
    db = steps * STEP_DB
    return (db - db.mean(1, keepdims=True)) / (db.std(1, keepdims=True) + 0.1)


def _above_finer(combs: np.ndarray) -> np.ndarray:
    """How far each comb stands above the strongest finer one that contains it.

    A generator's comb is weaker at a finer spacing, where gaps thin it out. A device whose lines
    only include the generator's is stronger there.
    """
    out = np.zeros_like(combs)
    for i, finer in FINER.items():
        out[:, i] = combs[:, i] - np.maximum(combs[:, finer].max(1), 0)
    return out


def inputs(rows: np.ndarray) -> np.ndarray:
    """Rows of features as model inputs of similar size."""
    lines, combs, ripple = np.split(rows.astype(np.float32), [len(LINE_BINS), len(LINE_BINS) + len(SPACINGS)], axis=1)
    combs = combs * STEP_COMB
    return np.concatenate([_pattern(lines), combs, 3 * _above_finer(combs), _pattern(ripple)], axis=1) / 10


@cache
def model() -> dict[str, np.ndarray]:
    """classes, coef, intercept, and the two bars. Written by scripts/audio_set.py."""
    with np.load(MODEL_PATH, allow_pickle=False) as f:
        return {name: f[name] for name in f.files}


@cache
def model_version() -> str:
    """Names the weights behind a score."""
    return sha256(MODEL_PATH.read_bytes()).hexdigest()[:12]


def score(rows: np.ndarray, weights: dict[str, np.ndarray] | None = None) -> tuple[np.ndarray, np.ndarray]:
    """For each row of features: log-odds of "some generator" against "human", and the closest generator."""
    weights = weights or model()
    logits = inputs(rows) @ weights["coef"].T + weights["intercept"]
    human = weights["classes"] == "human"
    odds = logsumexp(logits[:, ~human], axis=1) - logits[:, human][:, 0]
    return odds, weights["classes"][~human][logits[:, ~human].argmax(1)]


# ---------- changed playback speed ----------

ANCHORS = np.array([44_100 / 512, 44_100 / 256, 44_100 / 64, 100, 200, 250])  # combs generators leave
SPEED_RANGE = (0.75, 1.35)
SCAN = np.exp(np.arange(np.log(64), np.log(900), 1.5e-4))  # spacings to try, in Hz
HALVES = ((LOW, 10_000), (10_000, HIGH))
SIMPLE_RATIOS = np.array([3 / 4, 4 / 3, 2 / 3, 3 / 2, 5 / 4, 4 / 5, 5 / 3, 3 / 5])


@cache
def _scan_bins(half: tuple[float, float]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """For every spacing in SCAN: its bins (one after the other), where they start, how many they are."""
    bins = [_bins(s, *half) for s in SCAN]
    count = np.array([len(b) for b in bins])
    return np.concatenate(bins), np.concatenate([[0], np.cumsum(count)[:-1]]), count


def _scan(heights: np.ndarray) -> np.ndarray:
    """Comb strength at every spacing in SCAN, in the half of the band where it is weaker.

    Codecs leave lines halfway between multiples of their block rate. Those look like a comb at a
    slightly different spacing in each half, so they come out weak here.
    """
    strength = []
    for half in HALVES:
        band = heights[_band(*half)]
        bins, start, count = _scan_bins(half)
        mean = np.add.reduceat(heights[bins], start) / count
        strength.append((mean - band.mean()) / (band.std() + 1e-6) * np.sqrt(count))
    return np.sqrt(2) * np.min(strength, axis=0)


def speeds(level: np.ndarray) -> list[float]:
    """Playback speeds that would turn a generator's comb into the strongest regular spacings found here."""
    strength = _scan(np.clip(_heights(level), 0, 4))
    peaks = []
    for _ in range(3):
        i = strength.argmax()
        peaks.append((SCAN[i], strength[i]))
        strength[np.abs(SCAN / SCAN[i] - 1) < 0.004] = -np.inf
    found: list[float] = []
    for spacing, height in peaks[:2]:
        # A standard block size needs no speed change to explain it. Two combs in a simple ratio are
        # both multiples of a finer one, such as a drum roll repeating exactly.
        standard = np.abs(spacing / np.array(SPACINGS) - 1).min() < 3e-4
        others = [s for s, h in peaks if s != spacing and h > 0.55 * height]
        finer = any(np.abs(s / spacing / SIMPLE_RATIOS - 1).min() < 6e-4 for s in others)
        if height > 5 and not standard and not finer:
            found += [s for s in spacing / ANCHORS if SPEED_RANGE[0] <= s <= SPEED_RANGE[1]]
    return found


def at_speed(level: np.ndarray, speed: float) -> np.ndarray:
    """The average spectrum as it was before the recording was played `speed` times as fast."""
    return np.interp(FREQ * speed, FREQ, level).astype(np.float32)


# ---------- the check ----------


@dataclass(frozen=True)
class Result:
    found: bool  # a known fingerprint is there
    score: float  # log-odds of "some generator" against "human"
    bar: float  # what `score` had to exceed
    generator: str | None  # the closest one, if a fingerprint was found
    speed: float | None  # playback speed it was found at, 1.0 = unchanged
    seconds: float  # length of the recording

    def summary(self) -> str:
        scores = f"score {self.score:.1f}, bar {self.bar:.1f}"
        if not self.found:
            return f"no known fingerprint ({scores})"
        changed = "" if self.speed == 1.0 else f", played at {self.speed:.3f} times its speed"
        return f"generator fingerprint found, closest to {self.generator}{changed} ({scores})"


class Measurement(NamedTuple):
    """What the check keeps of a recording: enough to judge it again after the model is retrained."""

    rows: np.ndarray  # features at each of `speeds`
    speeds: list[float]  # 1.0, then every speed the recording may have been changed from
    seconds: float


def measure(level: np.ndarray, seconds: float = 0.0) -> Measurement:
    tried = [1.0, *speeds(level)]
    return Measurement(np.stack([features(at_speed(level, s)) for s in tried]), tried, seconds)


def judge(measured: Measurement) -> Result:
    """Score a recording as it is, then at every speed it may have been changed from."""
    bar, speed_bar = float(model()["bar"]), float(model()["speed_bar"])
    odds, closest = score(measured.rows)
    if odds[0] > bar:
        return Result(True, float(odds[0]), bar, str(closest[0]), 1.0, measured.seconds)
    best = int(odds.argmax())
    if best and odds[best] > speed_bar:
        return Result(True, float(odds[best]), speed_bar, str(closest[best]), float(measured.speeds[best]), measured.seconds)
    return Result(False, float(odds[0]), bar, None, None, measured.seconds)


def listen(path: str | Path) -> Measurement:
    """Measure an audio file. Raises AudioError if it cannot be scored."""
    samples, seconds = load(path)
    return measure(spectrum(samples), seconds)


def check(path: str | Path) -> Result:
    """Look for a generator's fingerprint in one audio file. Raises AudioError if it cannot be scored."""
    return judge(listen(path))
