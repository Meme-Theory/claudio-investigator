"""`claudio artist` and `claudio check` from end to end. Only the web is faked, and the music."""

from __future__ import annotations

import json
import os
from dataclasses import replace
from pathlib import Path

import pytest
from click.testing import CliRunner

np = pytest.importorskip("numpy")
pytest.importorskip("av")
pytest.importorskip("scipy")
pytest.importorskip("c2pa")

from investigator import audio, credentials, investigation, record, resolve  # noqa: E402
from investigator.main import cli  # noqa: E402

from . import test_audio  # noqa: E402

SPOTIFY = "https://open.spotify.com/artist/0TestArtist00000000001"
APPLE, OTHER_APPLE = "https://music.apple.com/us/artist/111", "https://music.apple.com/us/artist/222"
YOUTUBE = "https://www.youtube.com/@some.name"
MB = "11111111-1111-4111-8111-111111111111"
SECONDS = 20
BY_GENERATOR = credentials.Label("generated", "Some Program", "Google LLC", genuine=True)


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


def copy(source: Path, target: Path) -> Path:
    target.write_bytes(source.read_bytes())
    return target


# ---------- answers ----------


def test_generated_files(act, music):
    status, text = claudio("artist", SPOTIFY, *files(music, 0, 1, 2))
    assert status == 0
    assert "ai: most releases are generated" in text
    assert "a generator's mark in 3 of 3 songs checked" in text
    assert "New 0: generator fingerprint found" in text
    assert "Recordings to check" not in text, "enough were checked"


def test_without_files_it_names_the_recordings_to_check(act):
    status, text = claudio("artist", SPOTIFY)
    assert status == 0
    assert "unclear: nothing settles it" in text
    listed = text.split("Recordings to check")[1]
    assert all(f"New {i}  https://music.apple.com/us/song/{i + 1}" in listed for i in range(6))


def test_files_of_something_else_are_not_counted(act, music, tmp_path):
    unrelated = copy(music / "New 0.wav", tmp_path / "Unrelated.wav")
    status, text = claudio("artist", SPOTIFY, unrelated)
    assert status == 0
    assert "Not counted" in text and "Unrelated: generator fingerprint found" in text
    assert "not enough audio (0 of the 3 songs needed)" in text
    shown, _, left_out = claudio("artist", SPOTIFY, unrelated, "--json")[1].partition("Not counted")
    assert "Unrelated" in left_out and json.loads(shown) and "Unrelated" not in shown


def test_recordings_of_somebody_else_are_not_counted(internet, music):
    """A performer on Spotify, together with the Apple page of a generated act that has the same name."""
    internet.artist(MB, "Some Name", (SPOTIFY,), shows=3)
    internet.recordings[MB] = [{"title": f"Old {i}", "first-release-date": "2004", "length": 200_000} for i in range(6)]
    internet.album("222", "Some Name", [f"New {i}" for i in range(6)], seconds=SECONDS)
    _, text = claudio("artist", SPOTIFY, OTHER_APPLE, *files(music, 0, 1, 2))
    assert "human: a documented performer with a body of work from before 2023" in text
    assert "Not counted" in text and f"No source shows that {OTHER_APPLE} belongs to this artist" in text
    _, text = claudio("artist", OTHER_APPLE, *files(music, 0, 1, 2))
    assert "ai: most releases are generated" in text and "apple 222" in text, "the generated act on its own"


def test_two_copies_of_a_recording_count_once(act, music, tmp_path):
    other = copy(music / "New 1.wav", tmp_path / "New 0.wav")
    _, text = claudio("artist", SPOTIFY, music / "New 0.wav", other)
    assert "a generator's mark in 1 of 1 song checked" in text
    listed = text.split("Recordings to check, chosen at random")[1]
    assert "New 0" not in listed and "New 5" in listed, "more of them would settle it"


def test_copies_that_disagree_go_to_a_person(act, music, tmp_path):
    """Whoever sends a clean copy of a generated recording cannot make the mark disappear, nor the other way round."""
    clean = copy(music / "New 4.wav", tmp_path / "New 0.wav")
    for order in ([music / "New 0.wav", clean], [clean, music / "New 0.wav"]):
        _, text = claudio("artist", SPOTIFY, *order)
        assert "a generator's mark in 1 of 1 song checked" in text
        assert "New 0: one copy has a generator's mark and another has none" in text.split("For a person")[1]


def test_a_mark_on_an_older_song_goes_to_a_person(internet, music):
    internet.album("111", "Some Name", ["New 0"], released="2015-01-01", seconds=SECONDS)
    _, text = claudio("artist", APPLE, *files(music, 0))
    assert "New 0: a generator's mark, though dated 2015-01-01" in text.split("For a person")[1]


def test_an_artist_without_a_list_of_recordings(internet, music, tmp_path):
    _, text = claudio("artist", YOUTUBE, *files(music, 0, 1), "--record", tmp_path)
    assert "unclear: nothing settles it" in text
    assert "No list of recordings. Apple Music has one" in text
    assert "loved.music lists artists by their Spotify page" in text
    assert "Not counted" in text and "New 0: generator fingerprint found" in text
    assert "New 0" not in (tmp_path / "youtube-@some.name.json").read_text(), "only the submitter says that this is by the artist"


def test_the_generators_own_label_is_enough_for_a_recording(act, music, monkeypatch):
    """Also when the fingerprint is one the check does not know."""
    monkeypatch.setattr(credentials, "label", lambda path: BY_GENERATOR)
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

    test_audio.write_wav(broken, np.zeros(SECONDS * audio.RATE))
    status, text = claudio("artist", SPOTIFY, broken, "--record", tmp_path / "silent")
    assert status == 1 and "New 0: could not be checked: almost silent" in text
    assert "New 0" in text.split("Recordings to check, chosen at random")[1], "another copy is still needed"
    assert rows(tmp_path / "silent")["New 0"]["copies"] == []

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


def kept(folder: Path) -> dict:
    (path,) = folder.glob("*-*.json")
    return json.loads(path.read_text(encoding="utf-8"))


def rows(folder: Path) -> dict[str, dict]:
    return {row["title"]: row for row in kept(folder)["recordings"]}


def test_the_record_keeps_the_evidence(act, music, tmp_path):
    (tmp_path / "something-else.json").write_text('{"name": "of another format"}')
    _, shown = claudio("artist", f"{SPOTIFY}?si=who-shared-it", *files(music, 0, 1, 3), "--record", tmp_path, "--json")
    path = tmp_path / "spotify-0TestArtist00000000001.json"
    (tmp_path / "something-else.json").unlink()
    found = kept(tmp_path)
    assert json.loads(shown) == found
    assert (found["artist"], found["verdict"], found["because"]) == ("Some Name", "ai", "most releases are generated")
    assert found["links"] == [SPOTIFY]
    assert found["answers"]["generated"] == {"value": "most releases", "because": "a generator's mark in 2 of 3 songs checked"}
    assert found["releases"] == {"songs": 6, "before_generators": 0, "recordings": 6, "first": "2024-05-17", "missing": []}
    assert found["audio_model"] == audio.model_version()
    row, unchecked = rows(tmp_path)["New 0"], rows(tmp_path)["New 5"]
    assert (row["released"], row["pages"], row["sampled"]) == ("2024-05-17", ["apple 111"], True)
    assert row["copies"][0]["generated"] and row["copies"][0]["score"] > row["copies"][0]["bar"]
    assert unchecked["copies"] == []
    assert sum(line.startswith('    {"title"') for line in path.read_text().splitlines()) == 6, "a line for each"
    assert "who-shared-it" not in path.read_text() and str(music) not in path.read_text()


def test_the_record_repeats_nothing_that_a_stranger_wrote(act, music, tmp_path, monkeypatch):
    label = credentials.Label("generated", "Free text", "Somebody is a fraud", genuine=False, problem="nothing shows that the certificate is genuine")
    monkeypatch.setattr(credentials, "label", lambda path: label)
    named, unmatched = (copy(music / "New 3.wav", tmp_path / name) for name in ("Fraud - New 3.wav", "This is a fraud.wav"))
    _, text = claudio("artist", SPOTIFY, named, unmatched, "--record", tmp_path / "records")
    assert "signed label by Somebody is a fraud" in text, "who runs the command may see it"
    (path,) = (tmp_path / "records").iterdir()
    assert "an unverified signer" in path.read_text()
    assert "fraud" not in path.read_text().lower() and "Free text" not in path.read_text()


def test_the_record_is_built_on_and_judged_again_without_audio(act, music, tmp_path):
    claudio("artist", SPOTIFY, *files(music, 0), "--record", tmp_path)
    _, text = claudio("artist", APPLE, *files(music, 1, 2), "--record", tmp_path)
    assert "a generator's mark in 3 of 3 songs checked" in text
    before = kept(tmp_path)
    assert before["links"] == [SPOTIFY, APPLE]

    act.songs["111"][1].clear()  # the artist takes everything down
    act.album("111", "Some Name", ["Something New"], released="2026-01-01")
    _, text = claudio("artist", SPOTIFY, "--record", tmp_path)
    assert "ai: most releases are generated" in text
    after = kept(tmp_path)
    assert after["recordings"][:-1] == before["recordings"] and after["recordings"][-1]["title"] == "Something New"


def test_older_work_is_remembered_as_well(act, music, tmp_path):
    """Or the marks would stay on record, and what protects a performer would not."""
    act.album("111", "Some Name", [f"Old {i}" for i in range(6)], released="2010-01-01")
    claudio("artist", SPOTIFY, *files(music, 0, 1, 2), "--record", tmp_path)
    assert kept(tmp_path)["verdict"] == "unclear"
    act.songs["111"] = ("Some Name", [song for song in act.songs["111"][1] if song["trackName"].startswith("New")])
    claudio("artist", SPOTIFY, "--record", tmp_path)
    assert (kept(tmp_path)["verdict"], kept(tmp_path)["releases"]["before_generators"]) == ("unclear", 6)


def test_the_sample_follows_the_catalogue(act, music, tmp_path):
    """Three songs from when there were six say little about an artist who has sixty now."""
    claudio("artist", SPOTIFY, *files(music, 3, 4, 5), "--record", tmp_path)
    assert kept(tmp_path)["answers"]["generated"]["value"] == "none found"
    act.album("111", "Some Name", [f"Later {i}" for i in range(60)], released="2025-05-17")
    claudio("artist", SPOTIFY, "--record", tmp_path)
    sampled = [title for title, row in rows(tmp_path).items() if row["sampled"]]
    assert len(sampled) == resolve.SAMPLE and not {"New 3", "New 4", "New 5"} & set(sampled)
    assert kept(tmp_path)["answers"]["generated"] == {"value": "not enough audio", "because": "0 of the 3 songs needed"}


def test_a_file_that_was_checked_before_stays_with_its_recording(act, music, tmp_path):
    folder = tmp_path / "records"
    claudio("artist", SPOTIFY, *files(music, 0, 1, 2), "--record", folder)
    status, text = claudio("artist", SPOTIFY, copy(music / "New 0.wav", tmp_path / "Another Name.wav"), "--record", folder)
    assert status == 0 and "Not counted" not in text
    assert "a generator's mark in 3 of 3 songs checked" in text
    assert len(rows(folder)["New 0"]["copies"]) == 1


def test_what_a_file_showed_once_still_counts(act, music, tmp_path, monkeypatch):
    """The certificates behind some labels expire within a year."""
    monkeypatch.setattr(credentials, "label", lambda path: BY_GENERATOR)
    claudio("artist", SPOTIFY, *files(music, 3, 4, 5), "--record", tmp_path)
    monkeypatch.setattr(credentials, "label", lambda path: replace(BY_GENERATOR, genuine=False, problem="its certificate has expired"))
    claudio("artist", SPOTIFY, *files(music, 3, 4, 5), "--record", tmp_path)
    assert kept(tmp_path)["verdict"] == "ai"
    assert rows(tmp_path)["New 3"]["copies"][0]["label"]["problem"] is None


def test_recordings_without_a_length(internet, music, tmp_path):
    """MusicBrainz does not know every length. The exact title has to do then."""
    internet.artist(MB, "Some Name", (SPOTIFY,))
    internet.recordings[MB] = [{"title": f"New {i}", "first-release-date": "2024-05-17", "length": None} for i in range(3)]
    claudio("artist", SPOTIFY, *files(music, 0, 1, 2), "--record", tmp_path)
    _, text = claudio("artist", SPOTIFY, "--record", tmp_path)
    assert "a generator's mark in 3 of 3 songs checked" in text


def test_names_in_another_encoding(act, music, tmp_path):
    act.album("111", "Some Name", ["Caf\u00e9"], seconds=SECONDS)
    odd = copy(music / "New 0.wav", Path(os.fsdecode(os.fsencode(tmp_path) + b"/Caf\xe9.wav")))
    status, text = claudio("artist", SPOTIFY, odd, "--record", tmp_path / "records")
    assert status == 0 and "Caf\u00e9: generator fingerprint found" in text and text.encode()
    assert rows(tmp_path / "records")["Caf\u00e9"]["copies"]
    status, text = claudio("check", odd)
    assert status == 0 and "Caf\ufffd.wav: generator fingerprint found" in text and text.encode()


def test_a_failure_leaves_the_earlier_record(act, music, tmp_path, monkeypatch):
    claudio("artist", SPOTIFY, *files(music, 0, 1, 2), "--record", tmp_path)
    before = kept(tmp_path)

    def disk_full(self, text, encoding):
        with self.open("w", encoding=encoding) as f:
            f.write(text[: len(text) // 2])
        raise OSError("No space left on device")

    monkeypatch.setattr(Path, "write_text", disk_full)
    with pytest.raises(OSError, match="No space left"):
        investigation.run([SPOTIFY], files(music, 3), tmp_path)
    assert kept(tmp_path) == before


def test_a_person_can_tie_a_page_to_the_artist(act, tmp_path):
    """By adding its link to the record."""
    deezer = "https://www.deezer.com/artist/5"
    claudio("artist", SPOTIFY, deezer, "--record", tmp_path)
    found = kept(tmp_path)
    assert found["links"] == [SPOTIFY] and deezer in found["for_a_person"][0]
    (path,) = tmp_path.iterdir()
    path.write_text(json.dumps({**found, "links": [SPOTIFY, deezer]}))
    claudio("artist", SPOTIFY, "--record", tmp_path)
    found = kept(tmp_path)
    assert (found["links"], found["ids"]["deezer"], found["for_a_person"]) == ([SPOTIFY, deezer], "5", [])


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        ('{"artist": ', "is damaged"),
        ('["a list"]', "is not a record"),
        ('{"artist": "Some Name"}', "is not a record"),
        ('{"ids": null, "links": [], "recordings": []}', "is not a record"),
        ('{"ids": {"apple": "111"}, "links": [], "recordings": [{"title": "New 0"}]}', "is damaged"),
    ],
)
def test_a_damaged_record_is_named(act, tmp_path, content, reason):
    path = tmp_path / "apple-111.json"
    path.write_text(content)
    status, text = claudio("artist", SPOTIFY, "--record", tmp_path)
    assert status == 1 and f"{path} {reason}" in text
    assert path.read_text() == content


def test_two_records_for_one_artist_need_a_choice(act, tmp_path):
    for name, ids in {"apple-111": {"apple": "111"}, f"musicbrainz-{MB}": {"musicbrainz": MB}, "apple-222": {"apple": "222"}}.items():
        (tmp_path / f"{name}.json").write_text(json.dumps({"ids": ids, "links": [], "recordings": []}))
    status, text = claudio("artist", SPOTIFY, "--record", tmp_path)
    assert status == 2 and f"apple-111.json and musicbrainz-{MB}.json have a page in common" in text and "222" not in text


def test_a_measurement_survives_the_record(music):
    evidence = record.examine(music / "New 0.wav", "2026-12-22")
    row = json.loads(json.dumps(record._row(resolve.Recording("New 0", seconds=SECONDS, copies=[evidence]), True)))
    (again,) = record._recording(row).copies
    assert np.array_equal(again.measured.rows, evidence.measured.rows)
    assert again.result.score == evidence.result.score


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
