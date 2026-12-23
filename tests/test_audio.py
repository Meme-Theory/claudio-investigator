"""The audio check: reading files, where tones land, synthetic fingerprints, the command."""

from __future__ import annotations

import json
import wave
from pathlib import Path

import pytest
from click.testing import CliRunner

np = pytest.importorskip("numpy")
av = pytest.importorskip("av")
pytest.importorskip("scipy")

from investigator import audio  # noqa: E402
from investigator.main import cli  # noqa: E402

RNG = np.random.default_rng(7)


@pytest.fixture(autouse=True)
def _same_random_numbers_for_every_test():
    global RNG
    RNG = np.random.default_rng(7)


def write_wav(path: Path, samples: np.ndarray, rate: int = audio.RATE) -> Path:
    """`samples` is (frames,) or (frames, channels), between -1 and 1."""
    samples = samples.reshape(len(samples), -1)
    with wave.open(str(path), "wb") as f:
        f.setnchannels(samples.shape[1])
        f.setsampwidth(2)
        f.setframerate(rate)
        f.writeframes((np.clip(samples, -1, 1) * 32_767).astype("<i2").tobytes())
    return path


def tone(hz: float, seconds: float, rate: int = audio.RATE) -> np.ndarray:
    return np.sin(2 * np.pi * hz * np.arange(int(seconds * rate)) / rate)


def noise(seconds: float) -> np.ndarray:
    return RNG.normal(0, 0.05, int(seconds * audio.RATE))


def with_comb(spacing: float, seconds: float = 40) -> np.ndarray:
    """Noise with faint steady tones at every multiple of `spacing` from 4 to 16 kHz."""
    samples = noise(seconds)
    lines = np.arange(np.ceil(4_000 / spacing), 16_000 // spacing + 1) * spacing
    tones = np.zeros(len(samples) // 2 + 1, complex)
    tones[np.round(lines * seconds).astype(int)] = 0.0008 * len(samples) / 2 * np.exp(2j * np.pi * RNG.random(len(lines)))
    return samples + np.fft.irfft(tones, len(samples))


# ---------- reading files ----------


@pytest.mark.parametrize("rate", [44_100, 48_000, 96_000])
def test_tones_land_at_their_own_frequency(tmp_path, rate):
    both = np.stack([tone(7_000, 20, rate), tone(12_000, 20, rate)], axis=1)
    path = write_wav(tmp_path / "a.wav", 0.3 * both + RNG.normal(0, 1e-4, both.shape), rate)

    samples, seconds = audio.load(path)
    assert seconds == pytest.approx(20)
    assert len(samples) == pytest.approx(20 * audio.RATE, rel=1e-3)

    level = audio.spectrum(samples)
    loud = audio.FREQ[level > level.max() - 40]
    assert all(min(abs(hz - 7_000), abs(hz - 12_000)) < 10 for hz in loud)
    assert any(abs(loud - 7_000) < 2) and any(abs(loud - 12_000) < 2)


def test_long_files_are_read_from_the_middle(tmp_path):
    middle = noise(audio.MAX_SECONDS + 10)
    path = write_wav(tmp_path / "a.wav", np.concatenate([np.zeros(30 * audio.RATE), middle, np.zeros(30 * audio.RATE)]))
    samples, seconds = audio.load(path)
    assert seconds == pytest.approx(audio.MAX_SECONDS + 70)
    assert len(samples) == audio.MAX_SECONDS * audio.RATE
    assert np.abs(samples[: audio.RATE]).mean() > 0.01 < np.abs(samples[-audio.RATE :]).mean()


def test_damaged_packets_are_skipped(tmp_path):
    path = tmp_path / "a.mp3"
    with av.open(str(path), "w") as out:
        stream = out.add_stream("libmp3lame", rate=audio.RATE, layout="mono")
        frame = av.AudioFrame.from_ndarray(noise(40).astype(np.float32)[None], format="fltp", layout="mono")
        frame.sample_rate = audio.RATE
        out.mux(stream.encode(frame))
        out.mux(stream.encode(None))
    data = bytearray(path.read_bytes())
    for start in range(len(data) // 4, len(data) - 3_000, len(data) // 4):
        data[start : start + 2_000] = RNG.bytes(2_000)
    path.write_bytes(data)
    samples, _ = audio.load(path)
    assert len(samples) > 35 * audio.RATE


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        (noise(audio.MIN_SECONDS - 1), "shorter than"),
        (np.zeros(30 * audio.RATE), "silent"),
        (b"this is not audio", "cannot read"),
        (None, "cannot read"),
    ],
    ids=["short", "silent", "text", "missing"],
)
def test_unusable_files_are_refused(tmp_path, content, reason):
    path = tmp_path / "a.wav"
    if isinstance(content, bytes):
        path.write_bytes(content)
    elif content is not None:
        write_wav(path, content)
    with pytest.raises(audio.AudioError, match=reason):
        audio.check(path)


def test_recordings_without_treble_are_refused():
    muffled = np.convolve(noise(20), np.sinc(np.arange(-200, 201) * 0.4) * np.hanning(401), "same")  # ends at 8.8 kHz
    with pytest.raises(audio.AudioError, match="no treble"):
        audio.spectrum(muffled.astype(np.float32))


# ---------- synthetic fingerprints ----------


def judged(samples: np.ndarray) -> audio.Result:
    return audio.judge(audio.measure(audio.spectrum(samples.astype(np.float32))))


def test_a_generators_comb_is_found():
    result = judged(with_comb(200))
    assert result.found and result.generator == "suno" and result.speed == 1.0
    assert result.score > result.bar


def test_a_generators_comb_is_found_after_a_speed_change():
    result = judged(with_comb(200 * 1.06))
    assert result.found and result.generator == "suno"
    assert result.speed == pytest.approx(1.06, rel=1e-3)


@pytest.mark.parametrize("seconds", [40, 200])  # the longer the recording, the clearer its lines
@pytest.mark.parametrize("spacing", [None, 44_100 / 576, 44_100 / 320, 100 / 3], ids=["noise", "mp3 block", "device", "finer"])
def test_other_combs_are_not(spacing, seconds):
    result = judged(with_comb(spacing, seconds) if spacing else noise(seconds))
    assert not result.found and result.generator is None and result.speed is None


# ---------- the command ----------


def test_check_command(tmp_path):
    generated, plain = write_wav(tmp_path / "a.wav", with_comb(200)), write_wav(tmp_path / "b.wav", noise(20))

    run = CliRunner().invoke(cli, ["check", str(generated), str(plain)])
    assert run.exit_code == 0
    first, second = run.output.splitlines()
    assert first.startswith(f"{generated}: generator fingerprint found, closest to suno (score")
    assert second.startswith(f"{plain}: no known fingerprint (score")

    run = CliRunner().invoke(cli, ["check", "--json", str(generated), str(tmp_path / "missing.wav")])
    assert run.exit_code == 1  # one of the files could not be checked
    first, second = (json.loads(line) for line in run.output.splitlines())
    assert first["file"] == str(generated) and first["found"] is True and first["seconds"] == pytest.approx(40)
    assert "cannot read" in second["error"]
