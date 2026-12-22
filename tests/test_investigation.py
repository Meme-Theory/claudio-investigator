"""`claudio artist` and `claudio check` from end to end. Only the web is faked, and the music."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

np = pytest.importorskip("numpy")
pytest.importorskip("av")
pytest.importorskip("scipy")
pytest.importorskip("c2pa")

from investigator import audio, credentials, record  # noqa: E402
from investigator.main import cli  # noqa: E402

from . import test_audio  # noqa: E402

SPOTIFY = "https://open.spotify.com/artist/0TestArtist00000000001"
APPLE = "https://music.apple.com/us/artist/111"
MB = "11111111-1111-4111-8111-111111111111"
SECONDS = 20


@pytest.fixture(scope="module")
def music(tmp_path_factory) -> Path:
    """Six short files, three with a synthetic fingerprint: "New 0" to "New 2"."""
    folder = tmp_path_factory.mktemp("music")
    test_audio.RNG = np.random.default_rng(7)
    for i in range(6):
        samples = test_audio.with_comb(200, SECONDS) if i < 3 else test_audio.noise(SECONDS)
        test_audio.write_wav(folder / f"New {i}.wav", samples)
    return folder


@pytest.fixture
def act(internet):
    """A new act with six songs, on Spotify and Apple, known to MusicBrainz."""
    internet.artist(MB, "Some Name", (SPOTIFY, APPLE))
    internet.album("111", "Some Name", [f"New {i}" for i in range(6)], seconds=SECONDS)
    return internet


def claudio(*args: object) -> tuple[int, str]:
    result = CliRunner().invoke(cli, [str(a) for a in args])
    assert result.exception is None or isinstance(result.exception, SystemExit), result.exception
    return result.exit_code, result.output


def files(music: Path, *numbers: int) -> list[Path]:
    return [music / f"New {i}.wav" for i in numbers]


# ---------- answers ----------


def test_generated_files(act, music):
    status, text = claudio("artist", SPOTIFY, *files(music, 0, 1, 2))
    assert status == 0
    assert "ai: most releases are generated" in text
    assert "a generator's mark in 3 of 3 recordings checked" in text
    assert "New 0: generator fingerprint found" in text
    assert "Recordings to check" not in text, "enough were checked"


def test_without_files_it_names_the_recordings_to_check(act):
    status, text = claudio("artist", SPOTIFY)
    assert status == 0
    assert "unclear: nothing settles it" in text
    listed = text.split("Recordings to check")[1]
    assert all(f"New {i}  https://music.apple.com/us/song/{i + 1}" in listed for i in range(6))


def test_files_of_something_else_are_not_counted(act, music, tmp_path):
    other = tmp_path / "Unrelated.wav"
    other.write_bytes((music / "New 0.wav").read_bytes())
    status, text = claudio("artist", SPOTIFY, other)
    assert status == 0
    assert "Not counted" in text and "Unrelated: generator fingerprint found" in text
    assert "not enough audio (0 of the 3 recordings needed)" in text


def test_two_copies_of_a_recording_count_once(act, music, tmp_path):
    copy = tmp_path / "New 0.wav"
    copy.write_bytes((music / "New 1.wav").read_bytes())  # other content under the same title
    _, text = claudio("artist", SPOTIFY, music / "New 0.wav", copy)
    assert "a generator's mark in 1 of 1 recordings checked" in text


def test_an_artist_without_a_list_of_recordings(internet, music):
    _, text = claudio("artist", "https://www.youtube.com/@some.name", *files(music, 0, 1))
    assert "unclear: a generator's mark in 2 of 2 recordings checked, but only the submitter says that they are by this artist" in text
    assert "A link to the artist on Apple Music would give one" in text
    assert "loved.music lists artists by their Spotify page" in text


def test_the_generators_own_label_is_enough_for_a_recording(act, music, monkeypatch):
    """Also when the fingerprint is one the check does not know."""
    label = credentials.Label("generated", "Some Program", "Google LLC", genuine=True)
    monkeypatch.setattr(credentials, "label", lambda path: label)
    _, text = claudio("artist", SPOTIFY, *files(music, 3, 4, 5))
    assert "ai: most releases are generated" in text
    assert "no known fingerprint" in text and "signed label by Google LLC (Some Program) says generated" in text


def test_a_name_gets_candidates_and_no_verdict(act):
    status, text = claudio("artist", "some", "name")
    assert status == 0
    assert "Which one?" in text and "https://music.apple.com/us/artist/111" in text
    assert "nobody called" in claudio("artist", "somebody", "else")[1]
    act.down = {"itunes.apple.com"}
    status, text = claudio("artist", "some", "name")
    assert status == 1 and "Apple Music cannot be read" in text


def test_what_cannot_be_read_is_an_error(act, tmp_path):
    broken = tmp_path / "New 0.wav"
    broken.write_text("not audio")
    status, text = claudio("artist", SPOTIFY, broken)
    assert status == 1 and "New 0: could not be checked" in text

    act.down = {"itunes.apple.com"}
    status, text = claudio("artist", SPOTIFY, "--record", tmp_path / "records")
    assert status == 1
    assert "unclear: Apple could not be read" in text and "Not saved" in text
    assert not (tmp_path / "records").exists()


def test_a_tag_sends_a_file_to_a_person(act, music, monkeypatch):
    monkeypatch.setattr(credentials, "tags", lambda path: credentials.Tags(generator="Udio as its artist", seconds=SECONDS))
    _, text = claudio("artist", SPOTIFY, *files(music, 3, 4, 5))
    assert "unclear: no known fingerprint" in text, "anyone can write a tag"
    todo = text.split("For a person")[1]
    assert "New 3: no known fingerprint" in todo and "carries Udio as its artist" in todo


@pytest.mark.parametrize(
    ("args", "reason"),
    [
        (["https://example.com/artist/1"], "links are supported"),
        ([SPOTIFY, "missing.mp3"], "no such file"),
        ([__file__], "add a link"),
    ],
)
def test_wrong_use(internet, args, reason):
    status, text = claudio("artist", *args)
    assert status == 2 and reason in text


# ---------- the record ----------


def test_the_record_keeps_the_evidence(act, music, tmp_path):
    (tmp_path / "other.json").write_text('{"name": "of another format"}')
    claudio("artist", f"{SPOTIFY}?si=who-shared-it", *files(music, 0, 1, 3), "--record", tmp_path)
    (path,) = tmp_path.glob("spotify-*")
    assert path.name == "spotify-0TestArtist00000000001.json"
    kept = record.read(path)
    assert (kept["artist"], kept["verdict"], kept["because"]) == ("Some Name", "ai", "most releases are generated")
    assert kept["links"] == [SPOTIFY]
    assert kept["answers"]["generated"]["value"] == "most releases"
    assert kept["releases"] == {"known": 6, "before_generators": 0, "first": "2024-05-17"}
    assert len(kept["sample"]) == 6
    assert kept["audio_model"] == audio.model_version()
    rows = {row["title"]: row for row in kept["recordings"]}
    assert [rows[f"New {i}"]["generated"] for i in (0, 1, 3)] == [True, True, False]
    assert rows["New 0"]["score"] > rows["New 0"]["bar"] and rows["New 0"]["released"] == "2024-05-17"
    assert "who-shared-it" not in path.read_text() and str(music) not in path.read_text()


def test_the_record_repeats_nothing_that_a_stranger_wrote(act, music, tmp_path, monkeypatch):
    label = credentials.Label("generated", "Free text", "Somebody is a fraud", genuine=False, problem="nothing shows that the certificate is genuine")
    monkeypatch.setattr(credentials, "label", lambda path: label)
    _, text = claudio("artist", SPOTIFY, *files(music, 3), "--record", tmp_path)
    assert "signed label by Somebody is a fraud" in text, "who runs the command may see it"
    (path,) = tmp_path.iterdir()
    assert "an unverified signer" in path.read_text()
    assert "fraud" not in path.read_text() and "Free text" not in path.read_text()


def test_the_record_is_built_on_and_judged_again_without_audio(act, music, tmp_path):
    claudio("artist", SPOTIFY, *files(music, 0), "--record", tmp_path)
    _, text = claudio("artist", APPLE, *files(music, 1, 2), "--record", tmp_path)
    assert "a generator's mark in 3 of 3 recordings checked" in text
    (path,) = tmp_path.iterdir()
    before = record.read(path)
    assert before["links"] == [SPOTIFY, APPLE]

    act.songs["111"][1].clear()  # the artist takes everything down
    act.album("111", "Some Name", ["Something New"], released="2026-01-01")
    _, text = claudio("artist", SPOTIFY, "--record", tmp_path)
    assert "ai: most releases are generated" in text
    after = record.read(path)
    assert [r["score"] for r in after["recordings"]] == [r["score"] for r in before["recordings"]]


def test_a_measurement_survives_the_record(music):
    evidence = record.examine(music / "New 0.wav", "2026-12-22")
    finding = evidence.finding(record.Recording("New 0", seconds=SECONDS), sampled=True)
    row = json.loads(json.dumps(record._row(evidence, finding)))
    (again,) = record.evidence({"recordings": [row]})
    assert np.array_equal(again.measured.rows, evidence.measured.rows)
    assert again.result.score == evidence.result.score
    assert again.sampled


# ---------- claudio check ----------


def test_check_shows_label_and_tag(music, monkeypatch):
    monkeypatch.setattr(credentials, "label", lambda path: credentials.Label("generated", "Some Program", "Google LLC", genuine=True))
    monkeypatch.setattr(credentials, "tags", lambda path: credentials.Tags(generator="Udio as its artist"))
    status, text = claudio("check", music / "New 3.wav")
    assert status == 0
    assert "no known fingerprint" in text and "signed label by Google LLC" in text and "carries Udio as its artist" in text
    status, text = claudio("check", "--json", music / "New 3.wav")
    row = json.loads(text)
    assert (row["found"], row["label"]["signer"], row["tag"]) == (False, "Google LLC", "Udio as its artist")
