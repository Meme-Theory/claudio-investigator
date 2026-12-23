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

from investigator import audio, credentials, record, resolve  # noqa: E402
from investigator.main import cli  # noqa: E402
from investigator.recordings import Recording  # noqa: E402

from . import test_audio  # noqa: E402
from .conftest import use_soul_over_ai  # noqa: E402

SPOTIFY, OTHER_SPOTIFY = (f"https://open.spotify.com/artist/0TestArtist0000000000{i}" for i in (1, 2))
APPLE, OTHER_APPLE = "https://music.apple.com/us/artist/111", "https://music.apple.com/us/artist/222"
YOUTUBE, DEEZER = "https://www.youtube.com/@some.name", "https://www.deezer.com/artist/5"
MB = "11111111-1111-4111-8111-111111111111"
ENTRY = f"https://musicbrainz.org/artist/{MB}"
SECONDS = 20
BY_GENERATOR = credentials.Label("generated", "Some Program", "Google LLC", genuine=True)
SAMPLE = [f"New {i}" for i in (4, 0, 1, 5, 2, 3)]  # the songs of `act` in the order of the sample


@pytest.fixture
def act(internet):
    """A new act with six songs, on Spotify and Apple, known to MusicBrainz."""
    internet.artist(MB, "Some Name", (SPOTIFY, APPLE))
    internet.album("111", "Some Name", [f"New {i}" for i in range(6)], seconds=SECONDS)
    return internet


@pytest.fixture(scope="module")
def sounds() -> dict[bool, bytes]:
    test_audio.RNG = np.random.default_rng(7)
    return {True: test_audio.with_comb(200, SECONDS), False: test_audio.noise(SECONDS)}


@pytest.fixture
def files(sounds, tmp_path_factory):
    """Makes files with these names, with a synthetic fingerprint or without one. No two are the same."""
    folder = tmp_path_factory.mktemp("files")
    made = []

    def make(*names: str, marked: bool = False, seconds: float = SECONDS) -> list[Path]:
        paths = [folder / f"{name}.wav" for name in names]
        for path in paths:
            made.append(path)
            test_audio.write_wav(path, sounds[marked] if seconds == SECONDS else test_audio.noise(seconds))
            path.write_bytes(path.read_bytes() + b"junk\x04\0\0\0" + len(made).to_bytes(4))
        return paths

    return make


def claudio(*args: object) -> tuple[int, str]:
    result = CliRunner().invoke(cli, [str(a) for a in args])
    assert result.exception is None or isinstance(result.exception, SystemExit), result.exception
    return result.exit_code, result.output


def section(text: str, title: str) -> str:
    """The lines under a heading of the summary."""
    return text.partition(f"\n{title}\n")[2].partition("\n\n")[0]


# ---------- answers ----------


def test_generated_files(act, files):
    status, text = claudio("artist", SPOTIFY, *files(*SAMPLE[:3], marked=True))
    assert status == 0
    assert text.startswith(f"Artist: Some Name\n  - {SPOTIFY} (given)\n  - {APPLE} (MusicBrainz)\n  - {ENTRY} (MusicBrainz)\n  - 6 songs from 2024\n")
    assert "\nai: most releases are generated\n" in text
    assert "a generator's mark in 3 of 3 songs checked" in text
    assert "2024-05-17   0:20  New 0: generator fingerprint found" in section(text, "Recordings checked")
    assert "Songs to check" not in text, "enough were checked"


def test_it_names_the_songs_to_check(act, files):
    act.album("111", "Some Name", ["New 0 (Slowed)"], seconds=SECONDS + 9)
    status, text = claudio("artist", SPOTIFY)
    assert status == 0
    assert "6 songs in 7 versions from 2024\n" in text and "unclear: nothing settles it" in text
    listed = section(text, "Songs to check, in this order").splitlines()
    assert [line.split("0:20  ")[1] for line in listed] == [f"{title}  https://music.apple.com/us/song/{int(title[-1]) + 1}" for title in SAMPLE]

    act.album("111", "Some Name", ["Old", "Old (Live)"], released="2015-05-17")
    _, text = claudio("artist", SPOTIFY, *files("New 0 (Slowed)", seconds=SECONDS + 9))
    assert "7 songs in 9 versions from 2015 to 2024, 1 of them from before 2023\n" in text
    listed = section(text, "Songs to check, in this order")
    assert "New 0" not in listed and "New 1" in listed, "one version of a song is enough"


def test_files_of_something_else_are_not_counted(act, files):
    unrelated = files("Unrelated", marked=True)
    status, text = claudio("artist", SPOTIFY, *unrelated)
    assert status == 0
    assert "Unrelated: generator fingerprint found" in section(text, "Not counted, because no recording found for this artist has this title and length")
    assert "not enough audio (0 of the first 3 songs of the sample checked)" in text
    shown, _, left_out = claudio("artist", SPOTIFY, *unrelated, "--json")[1].partition("Not counted")
    assert "Unrelated" in left_out and json.loads(shown) and "Unrelated" not in shown


def test_a_performer_is_not_judged_by_somebody_elses_songs(internet, files):
    """A performer on Spotify, and the Apple page of a generated act that has the same name."""
    internet.artist(MB, "Some Name", (SPOTIFY,), shows=3)
    internet.recordings[MB] = [{"title": f"Old {i}", "first-release-date": "2004", "length": 200_000} for i in range(6)]
    internet.album("222", "Some Name", [f"New {i}" for i in range(6)], seconds=SECONDS)
    sent = files(*SAMPLE[:3], marked=True)
    status, text = claudio("artist", SPOTIFY, OTHER_APPLE, *sent)
    assert status == 2 and f"nothing shows that {SPOTIFY} and {OTHER_APPLE} belong to the same artist" in text
    assert "likely_human: a body of work from before 2023" in claudio("artist", SPOTIFY, *sent)[1]
    assert "ai: most releases are generated" in claudio("artist", OTHER_APPLE, *sent)[1]


def test_generated_songs_under_the_name_of_a_band_that_stopped(act, files, tmp_path):
    """The platforms put both on one page, and MusicBrainz follows them. The verdict is about the songs that are new."""
    act.artist(MB, "Some Name", (SPOTIFY, APPLE, DEEZER), shows=3, in_year="2004")
    act.album("111", "Some Name", [f"Old {i}" for i in range(5)], released="2004-05-17", seconds=SECONDS)
    _, text = claudio("artist", SPOTIFY, *files(*SAMPLE[:3], marked=True), "--record", tmp_path)
    assert "\nai: most releases are generated. This is about the songs since 2024-05-17. The rest can be another artist's: 5 songs from before 2023 and live shows in MusicBrainz (3)\n" in text
    assert "11 songs from 2004 to 2024, 5 of them from before 2023\n" in text
    assert "Nothing is known of this artist between 2004 and 2024-05-17" in section(text, "For a person"), "one of the shows can have been in December"
    assert (kept(tmp_path)["verdict"], kept(tmp_path)["since"]) == ("ai", "2024-05-17")
    assert kept(tmp_path)["ids"] == {"apple": "111"}, "what else MusicBrainz has can be the band's"
    assert ENTRY in kept(tmp_path)["pages"] and DEEZER in kept(tmp_path)["pages"]

    act.artist(MB, "Some Name", (SPOTIFY, APPLE, DEEZER), shows=3, in_year="2022")
    _, text = claudio("artist", SPOTIFY, "--record", tmp_path)
    assert "unclear: a body of work from before 2023, and signs of generated releases\n" in text, "MusicBrainz has learnt of shows since then"
    assert kept(tmp_path)["since"] is None and kept(tmp_path)["ids"] == {"spotify": SPOTIFY[-22:], "apple": "111", "deezer": "5", "musicbrainz": MB}


def test_a_person_who_compared_the_pages_can_say_so(act, tmp_path):
    act.artist(MB, "Some Name", (SPOTIFY,))
    status, text = claudio("artist", SPOTIFY, APPLE, "--same-artist", "--record", tmp_path)
    assert status == 0 and "6 songs from 2024" in text
    assert kept(tmp_path)["ties"] == [{"because": "a person compared the pages", "pages": [SPOTIFY, APPLE]}]
    assert f"  - {APPLE} (a person compared the pages)" in claudio("artist", SPOTIFY, "--record", tmp_path)[1], "next time as well"


def test_two_copies_of_a_recording_count_once(act, files):
    _, text = claudio("artist", SPOTIFY, *files("New 0", "Some Name - New 0", marked=True))
    assert "a generator's mark in 1 of 1 song checked" in text
    listed = section(text, "Songs to check, in this order")
    assert "New 0" not in listed and "New 5" in listed, "more of them would settle it"


def test_copies_that_disagree_go_to_a_person(act, files):
    """Whoever sends a clean copy of a generated recording cannot make the mark disappear, nor the other way round."""
    copies = files("New 0", marked=True) + files("01 New 0")
    for order in (copies, copies[::-1]):
        _, text = claudio("artist", SPOTIFY, *order)
        assert "a generator's mark in 1 of 1 song checked" in text
        assert "New 0: one copy has a generator's mark and another has none" in section(text, "For a person")


def test_a_mark_on_an_older_song_goes_to_a_person(internet, files):
    internet.album("111", "Some Name", ["Old"], released="2015-01-01", seconds=SECONDS)
    _, text = claudio("artist", APPLE, *files("Old", marked=True))
    assert "A generator's mark in songs that first came out before 2023. Find out" in section(text, "For a person")


def test_an_artist_without_a_list_of_recordings(internet, files, tmp_path):
    _, text = claudio("artist", YOUTUBE, *files("New 0", "New 1", marked=True), "--record", tmp_path)
    assert "unclear: nothing settles it" in text
    assert "no list of recordings. There can be more: no page on Apple Music is known to be this artist's" in text
    assert "loved.music lists artists by their Spotify page" in text
    assert "New 0: generator fingerprint found" in text
    assert "New 0" not in (tmp_path / "youtube-@some.name.json").read_text(), "only the submitter says that this is by the artist"


def test_the_generators_own_label_is_enough_for_a_recording(act, files, monkeypatch):
    """Also when the fingerprint is one the check does not know."""
    monkeypatch.setattr(credentials, "label", lambda path: BY_GENERATOR)
    _, text = claudio("artist", SPOTIFY, *files(*SAMPLE[:3]))
    assert "ai: most releases are generated" in text
    assert "no known fingerprint" in text and "signed label by Google LLC (Some Program) says generated" in text


def test_a_tag_sends_a_file_to_a_person(act, files, monkeypatch):
    monkeypatch.setattr(credentials, "tags", lambda path: credentials.Tags(generator="Udio as its artist", seconds=SECONDS))
    _, text = claudio("artist", SPOTIFY, *files(*SAMPLE[:3]))
    assert "unclear: no known fingerprint" in text, "anyone can write a tag"
    assert "New 4: no known fingerprint" in section(text, "For a person") and "carries Udio as its artist" in section(text, "For a person")


def test_a_name_gets_candidates_and_no_verdict(act):
    status, text = claudio("artist", "some", "name")
    assert status == 0
    assert "Which one?" in text and f" Pop {APPLE}" in " ".join(text.split())
    assert "nobody called" in claudio("artist", "somebody", "else")[1]
    act.down = {"itunes.apple.com"}
    status, text = claudio("artist", "some", "name")
    assert status == 1 and "Apple Music cannot be read" in text


def test_a_tag_is_remembered(act, files, monkeypatch, tmp_path):
    monkeypatch.setattr(credentials, "tags", lambda path: credentials.Tags(generator="Udio as its artist", seconds=SECONDS))
    claudio("artist", SPOTIFY, *files("New 4"), "--record", tmp_path)
    assert "carries Udio as its artist" in section(claudio("artist", SPOTIFY, "--record", tmp_path)[1], "For a person")


def test_what_cannot_be_read_is_an_error(act, files, tmp_path):
    (broken,) = files("New 0")
    broken.write_text("not audio")
    status, text = claudio("artist", SPOTIFY, broken)
    assert status == 1 and "New 0: could not be checked" in section(text, "Files that cannot be read")

    test_audio.write_wav(broken, np.zeros(SECONDS * audio.RATE))
    status, text = claudio("artist", SPOTIFY, broken, "--record", tmp_path / "silent")
    assert status == 1 and "New 0: could not be checked: almost silent" in text
    assert "New 0" in section(text, "Songs to check, in this order"), "another copy is still needed"
    assert rows(tmp_path / "silent")["New 0"]["copies"] == []

    act.down = {"itunes.apple.com"}
    assert claudio("artist", SPOTIFY)[0] == 1
    status, text = claudio("artist", SPOTIFY, "--record", tmp_path / "records")
    assert status == 1
    assert "unclear: Apple Music could not be read" in text and "Not saved: a source could not be read" in text
    assert not list((tmp_path / "records").iterdir())


def test_names_with_a_colon_are_files(act, files, monkeypatch):
    (named,) = files("2:27", marked=True)
    act.album("111", "Some Name", ["2:27"], seconds=SECONDS)
    monkeypatch.chdir(named.parent)
    for path in (named, named.name):
        assert "2:27: generator fingerprint found" in section(claudio("artist", SPOTIFY, path)[1], "Recordings checked")
        assert "generator fingerprint found" in claudio("check", path)[1]


def test_names_in_another_encoding(act, files, tmp_path):
    act.album("111", "Some Name", ["Caf\u00e9"], seconds=SECONDS)
    odd = files("New 0", marked=True)[0].rename(os.fsdecode(os.fsencode(tmp_path) + b"/Caf\xe9.wav"))
    status, text = claudio("artist", SPOTIFY, odd, "--record", tmp_path / "records")
    assert status == 0 and "Caf\u00e9: generator fingerprint found" in text and text.encode()
    assert rows(tmp_path / "records")["Caf\u00e9"]["copies"]
    status, text = claudio("check", odd)
    assert status == 0 and "Caf\ufffd.wav: generator fingerprint found" in text and text.encode()


def test_text_from_elsewhere_never_starts_a_line(act, files, monkeypatch, tmp_path):
    """GitHub Actions obeys lines such as "::add-mask::"."""
    entry = {
        "id": "x", "name": "::x::", "spotify": SPOTIFY[-22:], "apple": None, "youtube": None, "removed": False, "disclosure": "none",
        "notes": "One\n::x::Two", "markers": [], "issue": None, "dateAdded": "2025-11-25",
    }  # fmt: skip
    use_soul_over_ai(monkeypatch, tmp_path, [entry])
    act.entries[MB] |= {"name": "::x::", "disambiguation": "an AI\n::x::"}
    act.album("111", "::x::", ["::x::Song"], seconds=SECONDS)
    _, text = claudio("artist", SPOTIFY, *files("::x::", "::x::Song", marked=True))
    assert text.count("::x::") >= 6 and not [line for line in text.splitlines() if line.strip().startswith("::")]


def test_a_date_that_the_isrc_contradicts_is_shown(internet, files):
    internet.artist(MB, "Some Name", (SPOTIFY,))
    internet.recordings[MB] = [{"title": "New 0", "first-release-date": "2015", "length": SECONDS * 1000, "isrcs": ["USS1Z2400001"]}]
    _, text = claudio("artist", SPOTIFY, *files("New 0"))
    assert "2015         0:20  New 0 (date disputed): no known fingerprint" in text
    assert "Dated before 2023, but with ISRCs from later or not on Apple Music until then, so they count as new: New 0" in section(text, "For a person")


@pytest.mark.parametrize(
    ("args", "reason"),
    [
        (["https://example.com/artist/1?si=ShareCode123"], "example.com is not supported"),
        (["https://open.spotify.com/track/0TestTrack000000000001?si=ShareCode123"], "is not an artist page"),
        ([SPOTIFY, "missing.mp3"], "no such file"),
        ([__file__], "add a link"),
    ],
)
def test_wrong_use(internet, args, reason):
    status, text = claudio("artist", *args)
    assert status == 2 and reason in text and "ShareCode123" not in text


# ---------- what the artist says ----------

READ = "To read. If the artist speaks of using AI there, add it with --says"


def test_words_that_a_person_has_read_count(act, tmp_path):
    status, text = claudio("artist", SPOTIFY, "--says", "yes", " All songs\nmade with AI ", "https://www.instagram.com/some.name/?igsh=ShareCode123", "--record", tmp_path)
    assert status == 0 and "\nai: the artist says so\n" in text and "ShareCode123" not in text
    assert 'yes ("All songs made with AI" on https://www.instagram.com/some.name/)' in text and READ not in text
    (statement,) = kept(tmp_path)["statements"]
    assert {key: statement[key] for key in ("says", "quote", "link")} == {"says": "yes", "quote": "All songs made with AI", "link": "https://www.instagram.com/some.name/"}

    assert "\nai: the artist says so\n" in claudio("artist", SPOTIFY, "--record", tmp_path)[1], "the record keeps it"
    _, text = claudio("artist", SPOTIFY, "--says", "partly", "All songs made with AI", "https://www.instagram.com/some.name/", "--record", tmp_path)
    assert "likely_ai: the artist says that AI was used\n" in text, "somebody read it again"
    assert [s["says"] for s in kept(tmp_path)["statements"]] == ["partly"]

    claudio("artist", SPOTIFY, "--says", "yes", "ALL songs: made with AI!", "https://instagram.com/some.name", "--record", tmp_path)
    (statement,) = kept(tmp_path)["statements"]
    assert (statement["says"], statement["link"]) == ("yes", "https://instagram.com/some.name"), "also if the address or the signs are written in another way"
    claudio("artist", SPOTIFY, "--says", "partly", "Some songs are made with AI", "https://instagram.com/some.name", "--record", tmp_path)
    assert [s["says"] for s in kept(tmp_path)["statements"]] == ["yes", "partly"], "these are other words"


def test_words_on_somebody_elses_page_do_not_count(act, tmp_path):
    _, text = claudio("artist", SPOTIFY, "--says", "yes", "Made with AI", YOUTUBE, "--record", tmp_path)
    assert "unclear: nothing settles it\n" in text and not kept(tmp_path)["statements"]
    assert f'Neither counted nor kept: "Made with AI" on {YOUTUBE}, because nothing ties that page to this artist' in section(text, "For a person")
    _, text = claudio("artist", SPOTIFY, YOUTUBE, "--same-artist", "--says", "yes", "Made with AI", YOUTUBE, "--record", tmp_path)
    assert "\nai: the artist says so\n" in text and len(kept(tmp_path)["statements"]) == 1

    act.down = {"musicbrainz.org"}
    assert "nothing ties" not in claudio("artist", SPOTIFY, "--says", "yes", "Made with AI", YOUTUBE)[1], "MusicBrainz might"


def test_there_is_something_to_read_as_long_as_it_matters(act, files, monkeypatch, tmp_path):
    act.artist(MB, "Some Name", (SPOTIFY, APPLE, YOUTUBE))
    assert section(claudio("artist", SPOTIFY)[1], READ).splitlines() == [f"  - read the bio on {SPOTIFY}", f"  - read the description on {YOUTUBE}"]

    monkeypatch.setenv("YOUTUBE_API_KEY", "SecretKey123")
    act.channels["@some.name"] = "\n::x::Songs made with AI"
    status, text = claudio("artist", SPOTIFY, "--record", tmp_path)
    assert status == 0 and f'  - "::x::Songs made with AI" on {YOUTUBE}' in section(text, READ)
    assert "unclear: nothing settles it\n" in text, "a program must not conclude anything from it"
    assert "made with AI" not in json.dumps(kept(tmp_path)), "or keep it"
    assert "made with AI" not in claudio("artist", SPOTIFY, "--json")[1]

    assert READ not in claudio("artist", SPOTIFY, "--says", "partly", "Made with AI", YOUTUBE)[1]
    act.artist(MB, "Some Name", (SPOTIFY, APPLE, YOUTUBE), shows=3)
    act.asked.clear()
    assert READ not in claudio("artist", SPOTIFY)[1], "a documented performer"
    assert not any("googleapis" in address for address in act.asked)


def test_a_channel_that_cannot_be_read_is_an_error(act, monkeypatch, tmp_path):
    act.artist(MB, "Some Name", (SPOTIFY, APPLE, YOUTUBE))
    monkeypatch.setenv("YOUTUBE_API_KEY", "SecretKey123")
    act.down = {"www.googleapis.com"}
    for how in ([], ["--json"]):
        status, text = claudio("artist", SPOTIFY, "--record", tmp_path, *how)
        assert status == 1 and text.count(f"{YOUTUBE} could not be read: www.googleapis.com does not answer") == 1 and "SecretKey123" not in text
    assert kept(tmp_path)["verdict"] == "unclear", "the verdict does not rest on it"


@pytest.mark.parametrize(
    ("says", "reason"),
    [
        (("yes", " ", "https://band.example"), "--says needs the artist's own words"),
        (("yes", "Made with AI", "their website"), "their website is not the address of a page"),
        (("no", "Made without AI", "https://band.example"), "'no' is not one of 'yes', 'partly'"),
    ],
)
def test_wrong_use_of_says(internet, says, reason):
    status, text = claudio("artist", SPOTIFY, "--says", *says)
    assert status == 2 and reason in text


# ---------- the record ----------


def kept(folder: Path) -> dict:
    (path,) = folder.glob("*-*.json")
    return json.loads(path.read_text(encoding="utf-8"))


def rows(folder: Path) -> dict[str, dict]:
    return {row["title"]: row for row in kept(folder)["recordings"]}


def test_the_record_keeps_the_evidence(act, files, tmp_path):
    (tmp_path / "something-else.json").write_text('{"name": "of another format"}')
    sent = files("New 4", "New 0", marked=True) + files("New 1")
    _, shown = claudio("artist", f"{SPOTIFY}?si=who-shared-it", *sent, "--record", tmp_path, "--json")
    path = tmp_path / "spotify-0TestArtist00000000001.json"
    (tmp_path / "something-else.json").unlink()
    found = kept(tmp_path)
    assert json.loads(shown) == found
    assert (found["artist"], found["verdict"], found["because"], found["since"]) == ("Some Name", "ai", "most releases are generated", None)
    assert found["ids"] == {"spotify": SPOTIFY[-22:], "musicbrainz": MB, "apple": "111"}
    assert (found["pages"], found["ties"]) == ({SPOTIFY: "given", ENTRY: "MusicBrainz", APPLE: "MusicBrainz"}, [])
    assert found["answers"]["generated"] == {"value": "most releases", "because": "a generator's mark in 2 of 3 songs checked"}
    assert found["releases"] == {"songs": 6, "before_generators": 0, "recordings": 6, "first": "2024-05-17", "missing": []}
    assert found["audio_model"] == audio.model_version()
    row, unchecked = rows(tmp_path)["New 0"], rows(tmp_path)["New 5"]
    assert (row["released"], row["pages"], row["sample"], row["absent"]) == ("2024-05-17", [APPLE], 2, False)
    assert row["copies"][0]["generated"] and row["copies"][0]["score"] > row["copies"][0]["bar"]
    assert unchecked["copies"] == []
    assert sum(line.startswith('    {"title"') for line in path.read_text().splitlines()) == 6, "a line for each"
    assert "who-shared-it" not in path.read_text() and str(sent[0].parent) not in path.read_text()


@pytest.mark.parametrize("genuine", [True, False])
def test_the_record_repeats_nothing_that_a_stranger_wrote(act, files, tmp_path, monkeypatch, genuine):
    label = credentials.Label("generated", "Free text", "Somebody is a fraud", genuine, problem="the signer may only be passing on what a user said")
    monkeypatch.setattr(credentials, "label", lambda path: label)
    _, text = claudio("artist", SPOTIFY, *files("Fraud - New 3", "This is a fraud"), "--record", tmp_path)
    assert "signed label by Somebody is a fraud" in text, "who runs the command may see it"
    (path,) = tmp_path.iterdir()
    assert "somebody other than the known generators" in path.read_text()
    assert "fraud" not in path.read_text().lower() and "Free text" not in path.read_text()


def test_the_record_is_built_on_and_judged_again_without_audio(act, files, tmp_path):
    claudio("artist", SPOTIFY, *files("New 4", marked=True), "--record", tmp_path)
    _, text = claudio("artist", APPLE, *files("New 0", "New 1", marked=True), "--record", tmp_path)
    assert "a generator's mark in 3 of 3 songs checked" in text
    before = kept(tmp_path)

    act.songs["111"][1].clear()  # the artist takes everything down
    act.album("111", "Some Name", ["Something New"], released="2026-01-01")
    _, text = claudio("artist", SPOTIFY, "--record", tmp_path)
    assert "ai: most releases are generated" in text and "New 0 (not in the lists now): generator fingerprint" in text
    assert " it was " not in text, "the verdict is the same"
    after = kept(tmp_path)["recordings"]
    assert [row["title"] for row in after] == [*(row["title"] for row in before["recordings"]), "Something New"]
    assert [row["copies"] for row in after[:-1]] == [row["copies"] for row in before["recordings"]]
    assert [row["absent"] for row in after] == [True] * 6 + [False]


def test_a_second_run_changes_nothing(act, files, tmp_path):
    act.recordings[MB] = [{"title": "Not on Apple", "first-release-date": "2024", "length": SECONDS * 1000, "isrcs": ["USS1Z2400002", "USS1Z2400001"]}]
    claudio("artist", SPOTIFY, *files("New 4", marked=True), "--says", "partly", "Made with AI", "https://example.com/interview", "--record", tmp_path)
    before = kept(tmp_path)
    claudio("artist", SPOTIFY, "--record", tmp_path)
    assert {**kept(tmp_path), "investigated": before["investigated"]} == before


def test_nothing_is_missed_while_a_source_is_down(act, files, tmp_path):
    claudio("artist", SPOTIFY, *files(*SAMPLE[:3], marked=True), "--record", tmp_path)
    before = kept(tmp_path)
    act.down = {"musicbrainz.org"}
    status, text = claudio("artist", SPOTIFY, "--record", tmp_path)
    assert status == 1 and "Artist: Some Name\n" in text and "unclear: MusicBrainz could not be read" in text
    assert "a generator's mark in 3 of 3 songs checked" in text and "not in the lists" not in text and "Taken out" not in text
    assert kept(tmp_path) == before


def test_the_name_on_the_pages_comes_before_the_one_in_the_record(act, tmp_path):
    (tmp_path / "apple-111.json").write_text(a_record(APPLE, artist="Old Name"))
    assert "Artist: Some Name\n" in claudio("artist", SPOTIFY, "--record", tmp_path)[1]
    assert kept(tmp_path)["artist"] == "Some Name"


def test_a_change_of_the_verdict_is_shown(act, files, tmp_path):
    """The songs that protect a performer come out again with a new date."""
    act.album("111", "Some Name", [f"Old {i}" for i in range(6)], released="2021-01-01", seconds=SECONDS)
    _, text = claudio("artist", SPOTIFY, "--record", tmp_path)
    assert "likely_human: a body of work from before 2023" in text and " it was " not in text
    assert "12 songs from 2021 to 2024, 6 of them from before 2023\n" in text
    act.songs["111"][1].clear()
    act.album("111", "Some Name", [f"{age} {i}" for i in range(6) for age in ("Old", "New")], seconds=SECONDS)
    _, text = claudio("artist", SPOTIFY, *files(*SAMPLE[:3], marked=True), "--record", tmp_path)
    assert "unclear: a body of work from before 2023, and signs of generated releases\nOn 20" in text
    assert "it was likely_human: a body of work from before 2023\n" in text
    assert "Dated before 2023 in the record, but not on the pages now: Old 0, Old 1" in section(text, "For a person")
    assert kept(tmp_path)["releases"]["before_generators"] == 6


def test_a_false_date_stays_disputed_when_the_song_is_gone(internet, tmp_path):
    page = "https://music.apple.com/us/artist/1900000000"
    internet.album("1900000000", "Some Name", [f"Old {i}" for i in range(9)], released="2015-05-17", number=1_900_000_001)
    assert "9 songs from 2015\n" in claudio("artist", page, "--record", tmp_path)[1]
    internet.songs["1900000000"][1].clear()
    internet.album("1900000000", "Some Name", ["New"], number=1_900_000_002)
    _, text = claudio("artist", page, "--record", tmp_path)
    assert "10 songs from 2015 to 2024\n" in text and "no live shows, band memberships or body of older work found" in text
    assert "Dated before 2023, but with ISRCs from later or not on Apple Music until then, so they count as new: 9, such as Old 0" in section(text, "For a person")


def test_the_sample_follows_the_catalogue(act, files, tmp_path):
    """Three songs from when there were six say little about an artist who has sixty now."""
    claudio("artist", SPOTIFY, *files(*SAMPLE[:3]), "--record", tmp_path)
    assert kept(tmp_path)["answers"]["generated"]["value"] == "none found"
    act.album("111", "Some Name", [f"Later {i}" for i in range(60)], released="2025-05-17")
    claudio("artist", SPOTIFY, "--record", tmp_path)
    sample = [row["title"] for row in sorted(rows(tmp_path).values(), key=lambda row: row["sample"] or 99) if row["sample"]]
    assert len(sample) == resolve.SAMPLE and not set(SAMPLE[:3]) & set(sample[:3])
    assert kept(tmp_path)["answers"]["generated"]["value"] == "not enough audio"


def test_a_file_that_was_checked_before_stays_with_its_recording(act, files, tmp_path):
    sent = files(*SAMPLE[:3], marked=True)
    claudio("artist", SPOTIFY, *sent, "--record", tmp_path)
    renamed = sent[1].rename(sent[1].with_stem("Another Name"))
    status, text = claudio("artist", SPOTIFY, renamed, "--record", tmp_path)
    assert status == 0 and "Not counted" not in text
    assert "a generator's mark in 3 of 3 songs checked" in text
    assert len(rows(tmp_path)["New 0"]["copies"]) == 1


def test_a_file_moves_to_the_song_it_is_of(act, files, tmp_path):
    """The right song was not in the list yet."""
    act.album("111", "Some Name", ["Night Drive (Slowed)"], seconds=SECONDS)
    sent = files("Night Drive", marked=True)
    claudio("artist", SPOTIFY, *sent, "--record", tmp_path)
    assert rows(tmp_path)["Night Drive (Slowed)"]["copies"]
    act.album("111", "Some Name", ["Night Drive"], seconds=SECONDS)
    act.songs["111"][1][-2]["trackTimeMillis"] = 60_000
    claudio("artist", SPOTIFY, *sent, "--record", tmp_path)
    assert (len(rows(tmp_path)["Night Drive"]["copies"]), rows(tmp_path)["Night Drive (Slowed)"]["copies"]) == (1, [])


@pytest.mark.parametrize("marked", [True, False])
def test_what_a_file_showed_once_still_counts(act, files, tmp_path, monkeypatch, marked):
    """The certificates behind some labels expire within a year."""
    sent = files(*SAMPLE[:3], marked=marked)
    monkeypatch.setattr(credentials, "label", lambda path: BY_GENERATOR)
    claudio("artist", SPOTIFY, *sent, "--record", tmp_path)
    monkeypatch.setattr(credentials, "label", lambda path: replace(BY_GENERATOR, genuine=False, problem="its certificate has expired"))
    claudio("artist", SPOTIFY, *sent, "--record", tmp_path)
    assert kept(tmp_path)["verdict"] == "ai"
    assert rows(tmp_path)["New 0"]["copies"][0]["label"] == {"says": "generated", "software": "Some Program", "signer": "Google LLC", "genuine": True, "problem": None}


def test_what_a_file_shows_only_now_counts_as_well(act, files, tmp_path, monkeypatch):
    """The certificate of another generator has been added."""
    sent = files(*SAMPLE[:3])
    claudio("artist", SPOTIFY, *sent, "--record", tmp_path)
    monkeypatch.setattr(credentials, "label", lambda path: BY_GENERATOR)
    assert "ai: most releases are generated" in claudio("artist", SPOTIFY, *sent, "--record", tmp_path)[1]
    assert [len(row["copies"]) for row in rows(tmp_path).values() if row["copies"]] == [1, 1, 1]


def test_recordings_without_a_length(internet, files, tmp_path):
    """MusicBrainz does not know every length. The exact title has to do then."""
    internet.artist(MB, "Some Name", (SPOTIFY,))
    internet.recordings[MB] = [{"title": f"New {i}", "first-release-date": "2024-05-17", "length": None} for i in range(3)]
    claudio("artist", SPOTIFY, *files("New 0", "New 1", "New 2", marked=True), "--record", tmp_path)
    assert "a generator's mark in 3 of 3 songs checked" in claudio("artist", SPOTIFY, "--record", tmp_path)[1]


def test_links_are_not_tied_for_good_by_being_sent_together(act, tmp_path):
    """MusicBrainz had somebody else's Apple page for this artist, and is corrected."""
    act.artist(MB, "Some Name", (SPOTIFY, APPLE, OTHER_APPLE))
    act.album("222", "Other Name", ["Theirs"])
    claudio("artist", SPOTIFY, APPLE, OTHER_APPLE, "--record", tmp_path)
    assert "Theirs" in rows(tmp_path)
    act.artist(MB, "Some Name", (SPOTIFY, APPLE))
    _, text = claudio("artist", SPOTIFY, "--record", tmp_path)
    assert f"Taken out of the record: 1 from {OTHER_APPLE}" in section(text, "For a person")
    assert "Theirs" not in rows(tmp_path) and OTHER_APPLE not in kept(tmp_path)["pages"]


# ---------- the record's file ----------


def a_record(*pages: str, **changes: object) -> str:
    empty = {"artist": None, "verdict": "unclear", "because": "nothing settles it", "investigated": "2026-12-01", "ties": [], "recordings": []}
    return json.dumps({**empty, "pages": dict.fromkeys(pages, "given"), **changes})


def test_a_failure_leaves_the_earlier_record(act, files, tmp_path, monkeypatch):
    claudio("artist", SPOTIFY, *files(*SAMPLE[:3], marked=True), "--record", tmp_path)
    before = kept(tmp_path)

    def disk_full(self, text, encoding):
        with self.open("w", encoding=encoding) as f:
            f.write(text[: len(text) // 2])
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(Path, "write_text", disk_full)
    status, text = claudio("artist", SPOTIFY, *files("New 3"), "--record", tmp_path)
    assert status == 1 and "New 3: no known fingerprint" in text and "0TestArtist00000000001.json: No space left on device" in text
    assert kept(tmp_path) == before


def test_a_folder_that_cannot_be_used_is_named(act, tmp_path):
    (tmp_path / "file").write_text("")
    status, text = claudio("artist", SPOTIFY, "--record", tmp_path / "file" / "records")
    assert status == 1 and "records cannot be used" in text and not act.asked, "before anything else is done"


def test_a_person_can_add_a_page_to_a_record(act, tmp_path):
    path = tmp_path / "apple-111.json"
    path.write_text(a_record(APPLE, ties=[{"because": "same photos and links", "pages": [APPLE, DEEZER]}]))
    for link in (APPLE, DEEZER, SPOTIFY):
        status, text = claudio("artist", link, "--record", tmp_path)
        assert status == 0 and "6 songs from 2024" in text
        assert kept(tmp_path)["ids"]["deezer"] == "5"
        assert kept(tmp_path)["ties"] == [{"because": "same photos and links", "pages": [APPLE, DEEZER]}]


def test_a_record_holds_nothing_about_other_artists(act, tmp_path):
    other = tmp_path / "apple-222.json"
    other.write_text(a_record(OTHER_APPLE, ties=[{"because": "same photos and links", "pages": [OTHER_APPLE, DEEZER]}]))
    claudio("artist", SPOTIFY, "--record", tmp_path)
    found = json.loads((tmp_path / "spotify-0TestArtist00000000001.json").read_text())
    assert found["ties"] == [] and OTHER_APPLE not in found["pages"]


def test_the_record_of_an_artist_whose_apple_page_moved(act, files, tmp_path):
    """MusicBrainz follows, and knows no Spotify page."""
    act.artist(MB, "Some Name", (APPLE,))
    claudio("artist", ENTRY, *files(*SAMPLE[:3], marked=True), "--record", tmp_path)
    assert [path.name for path in tmp_path.iterdir()] == ["apple-111.json"]
    act.pages.clear()
    act.artist(MB, "Some Name", (OTHER_APPLE,))
    act.songs["222"] = act.songs.pop("111")
    act.songs["222"][1][:] = [{**song, "artistId": 222} for song in act.songs["222"][1]]
    _, text = claudio("artist", ENTRY, "--record", tmp_path)
    assert "ai: most releases are generated" in text and rows(tmp_path)["New 0"]["pages"] == [OTHER_APPLE]


def test_the_record_of_somebody_else_in_the_same_entry(act, tmp_path):
    """MusicBrainz had taken two artists for one."""
    (tmp_path / "spotify-0TestArtist00000000002.json").write_text(a_record(OTHER_SPOTIFY, ENTRY))
    claudio("artist", SPOTIFY, "--record", tmp_path)
    assert sorted(path.name[-6] for path in tmp_path.iterdir()) == ["1", "2"]


def test_two_records_for_one_artist_need_a_choice(act, tmp_path):
    for page in (APPLE, OTHER_APPLE, SPOTIFY):
        platform = "apple" if "apple" in page else "spotify"
        (tmp_path / f"{platform}-{page.rsplit('/', 1)[1]}.json").write_text(a_record(page))
    status, text = claudio("artist", SPOTIFY, "--record", tmp_path)
    assert status == 2 and "apple-111.json and spotify-0TestArtist00000000001.json are about the same artist now" in text and "222" not in text


ROW = {"title": "New 0", "released": "2024-05-17", "date_disputed": False, "seconds": 20, "isrcs": [], "link": None, "pages": [APPLE], "copies": []}
COPY = {"label": None, "tag": None, "checked": "2026-12-01", "sha256": "", "seconds": 20, "measurement": None}


@pytest.mark.parametrize(
    ("content", "where"),
    [
        ('{"artist": ', ""),
        ('["a list"]', ""),
        ('{"artist": "Some Name"}', "pages"),
        (a_record("not a link"), "pages"),
        (a_record(APPLE, ties=[{"because": None, "pages": [APPLE, SPOTIFY]}]), "ties.0.because"),
        (a_record(APPLE, ties=[{"because": "", "pages": [5]}]), "ties.0.pages.0"),
        (a_record(APPLE, recordings=None), "recordings"),
        (a_record(APPLE, recordings=[{"title": "New 0"}]), "recordings.0.released"),
        (a_record(APPLE, recordings=[ROW, {**ROW, "released": "May 2024"}]), "recordings.1.released"),
        (a_record(APPLE, recordings=[{**ROW, "seconds": "long"}]), "recordings.0.seconds"),
        (a_record(APPLE, recordings=[{**ROW, "copies": [{**COPY, "measurement": {"speeds": [1.0], "rows": "AAAA"}}]}]), "recordings.0.copies.0.measurement.rows"),
        (a_record(APPLE, recordings=[{**ROW, "copies": [{**COPY, "measurement": {"speeds": [1.0], "rows": 5}}]}]), "recordings.0.copies.0.measurement.rows"),
        (a_record(APPLE, recordings=[{**ROW, "copies": [{**COPY, "measurement": {"speeds": [1.0], "rows": "eJwDAAAAAAE="}}]}]), "recordings.0.copies.0.measurement"),
        (a_record(APPLE, recordings=[{**ROW, "copies": [{**COPY, "label": {"says": "generated"}}]}]), "recordings.0.copies.0.label"),
    ],
)
def test_a_damaged_record_is_named(act, tmp_path, content, where):
    path = tmp_path / "apple-111.json"
    path.write_text(content)
    status, text = claudio("artist", SPOTIFY, "--record", tmp_path)
    assert status == 1 and f"{path} is damaged: {where}" in text and "Value error" not in text
    assert path.read_text() == content


def test_a_record_that_cannot_be_read_is_named(act, tmp_path):
    (tmp_path / "apple-111.json").mkdir()
    status, text = claudio("artist", SPOTIFY, "--record", tmp_path)
    assert status == 1 and f"{tmp_path / 'apple-111.json'} cannot be read: Is a directory" in text


def test_a_record_is_easy_to_read():
    text = record.text({"artist": "Caf\u00e9", "recordings": [{"title": "\u0926\u093f\u0932"}, {"title": "One"}]})
    assert text == '{\n  "artist": "Caf\u00e9",\n  "recordings": [\n    {"title": "\u0926\u093f\u0932"},\n    {"title": "One"}\n  ]\n}\n'
    assert json.loads(record.text({"artist": None, "recordings": []})) == {"artist": None, "recordings": []}


def test_a_measurement_survives_the_record(files):
    evidence = record.examine(files("New 0", marked=True)[0], "2026-12-22")
    row = json.loads(json.dumps(record._row(Recording("New 0", seconds=SECONDS, copies=[evidence]), 1)))
    again = record._evidence("New 0", record._Copy.model_validate(row["copies"][0]))
    assert np.array_equal(again.measured.rows, evidence.measured.rows)
    assert again.result.score == evidence.result.score


# ---------- claudio check ----------


def test_check_shows_label_and_tag(files, monkeypatch):
    (path,) = files("New 3")
    monkeypatch.setattr(credentials, "label", lambda path: BY_GENERATOR)
    monkeypatch.setattr(credentials, "tags", lambda path: credentials.Tags(generator="Udio as its artist"))
    status, text = claudio("check", path)
    assert status == 0
    assert "no known fingerprint" in text and "signed label by Google LLC" in text and "carries Udio as its artist" in text
    row = json.loads(claudio("check", "--json", path)[1])
    assert (row["found"], row["label"]["signer"], row["tag"]) == (False, "Google LLC", "Udio as its artist")
