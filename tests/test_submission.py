"""What somebody gets who submits an artist on the web page. Only the web is faked."""

from __future__ import annotations

import json
from collections.abc import Iterable
from pathlib import Path

import pytest
from click.testing import CliRunner

from investigator import submission
from investigator.main import cli
from investigator.report import QUESTIONS

from .conftest import use_soul_over_ai

SPOTIFY, OTHER_SPOTIFY = (f"https://open.spotify.com/artist/0TestArtist0000000000{i}" for i in (1, 2))
APPLE, OTHER_APPLE = "https://music.apple.com/us/artist/111", "https://music.apple.com/us/artist/222"
YOUTUBE, CHANNEL = "https://www.youtube.com/@some.name", "https://www.youtube.com/channel/UC0123456789abcdefghijkl"
MB, OTHER_MB = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"
ENTRY = {
    "id": "x", "name": "Some Name", "spotify": SPOTIFY[-22:], "apple": 111, "youtube": None, "removed": False, "disclosure": "none",
    "notes": None, "markers": ["anonymous"], "issue": 12, "dateAdded": "2025-11-25T00:00:00Z",
}  # fmt: skip
NOBODY = "A name alone gets no verdict, because artists share names. Submit it again with a link to the artist's page.\n"
NO_ONE = "neither Apple Music's search nor the lists of AI artists have anyone with exactly this name"
ONE_BY_ONE = "Nothing shows that these pages belong to the same artist, so each was looked up by itself.\n"
NO_ID = json.dumps({"resource": APPLE, "relations": [{"target-type": "artist", "type": "streaming", "artist": {"id": "somebody", "name": "Some Name"}}]})
FOR_ALL = "\nA verdict has to hold for all of the links. Submit one of them alone to get its own.\n"


@pytest.fixture
def act(monkeypatch, tmp_path, internet):
    """A new act on Spotify and Apple, known to one list."""
    use_soul_over_ai(monkeypatch, tmp_path, [ENTRY])
    internet.album("111", "Some Name", [f"New {i}" for i in range(6)])
    return internet


@pytest.fixture
def listed(monkeypatch, tmp_path, internet):
    """The list, with an entry for each of these changes to the one above."""
    return lambda *changes: use_soul_over_ai(monkeypatch, tmp_path, [{**ENTRY, **change} for change in changes])


def on_loved_music(*names: str) -> list[dict]:
    """The other list, with artists of these names. The first is on the second Spotify page above."""
    return [{"name": name, "spotify": {"artistId": f"0TestArtist0000000000{i}"}, "verifiedAt": "2026-10-01T08:00:00Z", "tracks": []} for i, name in enumerate(names, 2)]


def answer(name: str, links: Iterable[str] = (), notes: str = "") -> dict:
    return submission.answer(name, {f"field {number}": link for number, link in enumerate(links, 1)}, notes)


def verdict(*args, **kwargs) -> tuple[str, str]:
    found = answer(*args, **kwargs)["verdict"]
    return found["verdict"], found["reasoning"]


def rows(found: dict, source: str) -> list[str]:
    return [row["finding"] for row in found["verdict"]["evidence"] if row["source"] == source]


# ---------- what the web page reads ----------


def test_the_form_that_the_web_page_reads(act):
    """meme-engine-web shows these fields. It has to be changed together with them."""
    result = CliRunner().invoke(cli, ["investigate", "--spotify-url", f"{SPOTIFY}?si=ShareCode123", "--youtube-url", "", "--apple-url", "", "--notes", "", "--", "Some Name"])
    assert result.exit_code == 0
    found = json.loads(result.stdout)
    assert found.keys() == {"artist", "verdict", "since", "budget", "completed_at"}
    assert found["verdict"].keys() == {"verdict", "confidence", "markers", "evidence", "reasoning"}
    assert (found["artist"], found["verdict"]["verdict"], found["since"]) == ("Some Name", "likely_ai", None)
    assert (found["verdict"]["confidence"], found["verdict"]["markers"], found["budget"]) == (None, [], {"iterations": 0, "usd_spent": 0})
    assert all(row.keys() == {"source", "finding", "weight"} and all(row.values()) for row in found["verdict"]["evidence"])
    assert found["verdict"]["reasoning"].startswith(f"Some Name ({SPOTIFY}, 6 songs from 2024): likely_ai, on the word of Soul Over AI alone.\nNo audio was checked. ")
    assert "ShareCode123" not in result.stdout
    assert submission.WITH_AUDIO in found["verdict"]["reasoning"] and submission.WITH_AUDIO.endswith("#investigate-an-artist")
    assert "\n## Investigate an artist\n" in (Path(__file__).parents[1] / "README.md").read_text(encoding="utf-8")


def test_the_evidence(act):
    found = answer("Some Name", [SPOTIFY])
    sections = {weight: list(dict.fromkeys(row["source"] for row in found["verdict"]["evidence"] if row["weight"] == weight)) for weight in ("counted", "not counted")}
    assert sections == {"counted": [*QUESTIONS.values(), "Known lists"], "not counted": ["Spotify", "Songs to check, in this order", "The artist"]}
    assert rows(found, "Was the audio generated?") == ["not enough audio (0 of the first 3 songs of the sample checked)"]
    assert rows(found, "Known lists") == ["Soul Over AI, since 2025-11-25: disclosure: none, signs: anonymous (https://github.com/xoundbyte/soul-over-ai/issues/12, CC BY 4.0)"]
    assert len(rows(found, "Songs to check, in this order")) == 6
    assert rows(found, "The artist") == [f"{SPOTIFY} (given)", f"{APPLE} (Soul Over AI)", "6 songs from 2024"]
    act.album("222", "Some Name", ["One"])
    assert rows(answer("Some Name", [OTHER_APPLE]), "Not looked up") == ["loved.music lists artists by their Spotify page, and none is known to be this artist's"]


def test_what_documents_a_performer(act):
    """MusicBrainz has shows and band members only for whoever asks for them."""
    act.artist(MB, "Some Name", (SPOTIFY, APPLE), shows=2)
    act.entries[MB]["relations"].append({"target-type": "artist", "type": "member of band", "artist": {"id": OTHER_MB, "name": "Some Singer"}})
    found = answer("Some Name", [SPOTIFY])
    assert rows(found, QUESTIONS["performer"]) == ["documented (live shows in MusicBrainz (2), band memberships in MusicBrainz (1))"]
    assert found["verdict"]["verdict"] == "unclear", "though a list has the artist"


@pytest.mark.parametrize(("when", "value"), [({"begin": "1999", "end": "2022"}, "documented"), ({"begin": "2022", "end": None}, "documented"), ({"begin": "1999", "end": "2004"}, "unknown"), ({}, "unknown")])
def test_a_membership_shows_that_a_band_was_still_there(internet, when, value):
    """Between songs from 2004 and 2024. Without that, somebody else may be using the name."""
    internet.album("111", "Some Name", ["Old"], released="2004-05-17")
    internet.album("111", "Some Name", ["New"])
    internet.artist(MB, "Some Name", (APPLE,))
    internet.entries[MB]["relations"].append({"target-type": "artist", "type": "member of band", "artist": {"id": OTHER_MB, "name": "Some Singer"}, **when})
    (found,) = rows(answer("Some Name", [APPLE]), QUESTIONS["performer"])
    assert found.partition(" ")[0] == value


@pytest.mark.parametrize("field", ["spotify-url", "youtube-url", "apple-url", "notes"])
def test_every_field_of_the_form_is_read(act, field):
    """People put links into the wrong ones."""
    result = CliRunner().invoke(cli, ["investigate", f"--{field}={SPOTIFY}", "--", "Some Name"])
    assert json.loads(result.stdout)["verdict"]["verdict"] == "likely_ai"


def test_a_name_that_looks_like_an_option(internet):
    result = CliRunner().invoke(cli, ["investigate", "--notes", "", "--", "--help"])
    assert json.loads(result.stdout)["artist"] == "--help"


def test_names_and_titles_keep_to_their_line(act):
    act.album("111", "Some\rName", [f"{i}\n::x::" for i in range(6)])
    found = answer("Another\rName", [APPLE])["verdict"]
    assert len(found["reasoning"].splitlines()) == len(found["reasoning"].split("\n"))
    found = answer("Some Name", [APPLE])["verdict"]
    assert all(len(text.splitlines()) == 1 for row in found["evidence"] for text in row.values())
    assert "::x::" in str(found["evidence"])


def test_the_verdict_can_be_about_the_new_songs_only(internet):
    """A band stopped in 2005. Generated songs under its name start to come out in 2024."""
    internet.album("111", "Some Name", [f"Old {i}" for i in range(6)], released="2005-05-17")
    internet.album("111", "Some Name", [f"New {i}" for i in range(9)])
    found = answer("Some Name", [APPLE])
    assert found["since"] == "2024-05-17" and "This is about the songs since 2024-05-17" in found["verdict"]["reasoning"]

    internet.album("222", "Some Name", [f"Older {i}" for i in range(6)], released="2004-05-17")
    internet.album("222", "Some Name", [f"Newer {i}" for i in range(9)], released="2025-05-17")
    assert answer("Some Name", [APPLE, OTHER_APPLE])["since"] == "2025-05-17", "of two such pages, the later day is true of both"
    assert answer("Some Name", [APPLE, YOUTUBE])["since"] is None, "there is no verdict that it could be about"

    internet.asked.clear()
    answer("Some Name", [APPLE, OTHER_APPLE])
    internet.answers = {"musicbrainz.org": sum("musicbrainz.org" in address for address in internet.asked) - 1}
    found = answer("Some Name", [APPLE, OTHER_APPLE])
    assert "since 2024-05-17" in found["verdict"]["reasoning"] and found["since"] is None, "nor if a source fails after the first page"


@pytest.mark.parametrize("date", ["2024", "2024-02"])
def test_since_says_no_more_than_the_source(internet, date):
    """MusicBrainz often has only a year or a month."""
    internet.album("111", "Some Name", [f"Old {i}" for i in range(6)], released="2005-05-17")
    internet.album("111", "Some Name", [f"New {i}" for i in range(9)])
    internet.artist(MB, "Some Name", (APPLE,))
    internet.recordings[MB] = [{"title": "The First New One", "first-release-date": date, "length": 200_000}]
    assert answer("Some Name", [APPLE])["since"] == date


# ---------- the name ----------


@pytest.mark.parametrize(
    ("typed", "called"),
    [
        ("SOME FINE NAME", "Some Fine Name"),
        ("some-name", "Some  Name!"),
        ("Some  Name", "Some Name"),  # which a page shows with one space
        ("Some Name", "Some, Name"),
        ("some - name", "Some - Name"),
        ("Some - Name", "Some \u2013 Name"),
        ("some \u2014 name", "Some \u2013 Name"),
        ("Some-Name", "Some\u2014Name"),
        ("S.O.M.E. Name", "Some Name"),
        ("St. Some-Name.", "ST SOME NAME"),
        ("Some... Name", "Some\u2026 Name"),
        ("Some\u2026 Name", "Some... Name"),
        ("Some \u0301Name", "Some \u0301Name"),
        ("Somebody\u2019s 'Name'", "Somebody's \u201cName\u201d"),
        ("Some Name", "So\u0301me Na\u0302me"),
        ("Some Name", "\uff33ome \u2665 Name"),
        ("some \u2665 name", "Some \u2665\ufe0f Name"),
        ("\u200eSome Name", "Some Name"),  # as copied from some programs
        ("MCINTYRE", "McIntyre"),
        ("Mcintyre", "McIntyre"),
        ("McIntyre", "McIntyre"),
        ("Some-In O'In S.In In It", "some-in o'in s.in in it"),
        ("\u0939\u093f\u0928\u094d\u0926\u0940", "\u0939\u093f\u0928\u094d\u0926\u0940"),
        ("The The", "the the"),
        (" !!!", "!!!"),
        ("\u2665", "\u2665 "),
    ],
)
def test_the_same_name(listed, typed, called):
    listed({"name": called})
    assert verdict(typed, [SPOTIFY])[0] == "likely_ai"


@pytest.mark.parametrize(
    ("typed", "called"),
    [
        ("Famous Band", "Some Name"),
        ("Some Name (feat. Famous Band)", "Some Name"),
        ("[with Famous Band] Some Name", "Some Name"),
        ("The Some Name", "Some Name"),
        ("S\u00f3me Name", "Some Name"),
        ("Some Name \U0001f150\U0001f151", "Some Name"),  # letters that count as symbols
        ("Some Name \u2665", "Some Name"),
        ("Some \u2665 \u2665 Name", "Some \u2665 Name"),
        ("Some" + "\u00a0" * 200 + "Name", "Some Name"),  # the page has no room for the rest of it
        ("Some" + " \u00a0" * 200 + "Name", "Some Name"),
        ("Some   Name", "Some Name"),
        ("Some\u00a0\u00a0Name", "Some Name"),
        ("Some... Name", "Some Name"),
        ("Some - Name", "Some Name"),  # reads as the song "Name", and the next three as well
        ("Some- Name", "Some Name"),
        ("Some\u2014Name", "Some Name"),
        ('Some "Name"', "Some Name"),
        ("Lil' Name", "Lil Name"),
        ("Some, Name", "Some Name"),
        ("Some - Fine Name", "Some Fine - Name"),
        ("McIntyre", "Mclntyre"),  # the capital "I" reads as a small "l"
        ("Some PaIe", "Some Paie"),  # which reads as "Pale"
        ("Mclntyre", "McIntyre"),
        ("Some Name", "Some Name 2"),
        ("Some Name", "Some Name (feat. Famous Band)"),
        ("\u30b1\u30f3\u30b8", "\u30b1\u30f3\u30b7"),  # signs that make another letter
        ("\u0915\u0940", "\u0915\u093f"),
        ("\u0439", "\u0438"),
        ("a\u0363", "a"),  # a letter that is written above another
        ("\u202eSome Name", "Some Name"),  # shown from right to left
        ("Some Name\u200e", "Some Name"),
        ("???", "!!!"),
        ("\u2605", "\u2665"),
        ("", "The"),
        (" ", "\u2665"),
    ],
)
def test_another_name(listed, typed, called):
    """The web page shows the verdict under the name that was typed in, so that can say nothing else."""
    listed({"name": called})
    value, why = verdict(typed, [SPOTIFY])
    assert value == "unclear" and why.startswith(f"{SPOTIFY}: this is {called}. Submit it under exactly that name.\n{NOBODY}")


def test_nothing_that_was_added_to_a_name_goes_unseen():
    """There are characters that nobody sees, and some of them turn the text around: "Desa" can be made to read "Sade"."""
    ordinary = " \u00a0\u3000-\u2010\u2011'\u2018\u2019`\u00b4\"\u201c\u201d."
    samples = "\ue000\ufe0f\ufeff\U0001ccd6\U0001f150\U000e0041"  # for private use, invisible, or a letter that counts as a symbol
    assert "".join(c for c in map(chr, range(0x3001)) if submission._is(f"So{c}me", "Some")) == "".join(sorted(ordinary))
    assert not [c for c in samples if submission._is(f"So{c}me", "Some")]
    assert not submission._is("\u2067de\u200fSa", "Desa"), "which is shown as Sade"


def test_every_name_of_an_artist_will_do(internet):
    internet.artist(MB, "Some Name Band", (APPLE,))
    internet.album("111", "Some Name", [f"Old {i}" for i in range(6)], released="2005-05-17")
    for name in ("Some Name", "Some Name Band"):
        value, why = verdict(name, [APPLE])
        assert value == "likely_human" and why.startswith(f"{name} ({APPLE}, 6 songs"), "with the name that was meant"


def test_a_list_accuses_under_one_name(act):
    """If a list and MusicBrainz have different names for a page, one of them can have the wrong page."""
    act.artist(MB, "Performer", (SPOTIFY, APPLE))
    value, why = verdict("Performer", [SPOTIFY])
    assert value == "unclear" and why.startswith(f"{SPOTIFY}: Soul Over AI has this artist as Some Name. Submit it under exactly that name.\n")
    assert verdict("Some Name", [SPOTIFY])[0] == "likely_ai"

    act.artist(MB, "Performer", (SPOTIFY,))
    value, why = verdict("Performer", [SPOTIFY])
    assert value == "unclear" and why.startswith(f"Performer ({SPOTIFY}, no list of recordings): unclear, nothing settles it.")


def test_two_lists_can_have_two_of_the_names(act):
    act.artist(MB, "Other Name", (SPOTIFY, APPLE))
    act.loved_music = [{**on_loved_music("Other Name")[0], "spotify": {"artistId": SPOTIFY[-22:]}}]
    for name in ("Some Name", "Other Name"):
        value, why = verdict(name, [SPOTIFY])
        assert value == "likely_ai" and why.startswith(f"{name} ({SPOTIFY}, 6 songs from 2024): likely_ai, on the word of Soul Over AI and loved.music alone.")


def test_a_name_alone_gets_the_artists_who_have_it(act):
    """A famous band can share its name with an act on a list."""
    act.album("222", "SOME NAME", [f"Old {i}" for i in range(6)], released="2005-05-17")
    act.album("333", "Some Name Tribute", ["One"])
    found = answer("Some Name")
    assert (found["verdict"]["verdict"], found["since"]) == ("unclear", None)
    assert found["verdict"]["evidence"] == [
        {"source": f"Some Name ({SPOTIFY}, 6 songs from 2024)", "finding": "likely_ai, on the word of Soul Over AI alone", "weight": "not counted"},
        {"source": f"SOME NAME ({OTHER_APPLE}, 6 songs from 2005, 6 of them from before 2023)", "finding": "likely_human, a body of work from before 2023", "weight": "not counted"},
    ]
    assert found["verdict"]["reasoning"] == (
        f"{NOBODY}Found under this name:\n"
        f"Some Name ({SPOTIFY}, 6 songs from 2024): likely_ai, on the word of Soul Over AI alone.\n"
        f"SOME NAME ({OTHER_APPLE}, 6 songs from 2005, 6 of them from before 2023): likely_human, a body of work from before 2023."
    )


def test_a_name_that_nobody_has(act):
    act.loved_music = on_loved_music("Listed")
    value, why = verdict("Some")
    assert value == "unclear" and why == f"{NOBODY}Please note: {NO_ONE}.\nPlease note: similar names on Apple Music: Some Name {APPLE}."
    for number in range(300, 307):
        act.album(str(number), f"Something {number}", ["One"])
    assert verdict("Some")[1].endswith("Something 303 https://music.apple.com/us/artist/303."), "five of them"
    assert f"Listed ({OTHER_SPOTIFY}, no list of recordings): likely_ai, on the word of loved.music alone." in verdict("listed")[1]


def test_the_search_goes_on_until_it_has_five_artists(internet, listed):
    """Not five pages, because a list and Apple Music have the same artists."""
    listed(*({"spotify": f"0TestArtist0000000000{i}", "apple": 100 + i} for i in range(3)))
    for number in (100, 101, 102, 103, 104):
        internet.album(str(number), "Some Name", [f"Song {number}"])
    found = answer("Some Name")["verdict"]
    assert len(found["evidence"]) == 5 and "Please note" not in found["reasoning"]
    internet.album("105", "Some Name", ["Song 105"])
    found = answer("Some Name")["verdict"]
    assert len(found["evidence"]) == 5 and found["reasoning"].endswith("Please note: more than 5 artists have this name.")


# ---------- a verdict has to hold for every link ----------


def test_pages_that_nothing_connects_are_looked_up_one_by_one(act):
    act.album("222", "Some Name", [f"Old {i}" for i in range(6)], released="2005-05-17")
    found = answer("Some Name", [SPOTIFY, OTHER_APPLE, APPLE])
    why = found["verdict"]["reasoning"]
    assert found["verdict"]["verdict"] == "unclear", "they do not agree"
    assert why.startswith(ONE_BY_ONE) and FOR_ALL in why and "--same-artist" not in why
    assert f"Some Name ({SPOTIFY}, 6 songs from 2024): likely_ai" in why and f"Some Name ({OTHER_APPLE}, 6 songs from 2005" in why
    assert APPLE not in why, "it belongs to the first one"
    assert rows(found, f"Some Name ({OTHER_APPLE}, 6 songs from 2005, 6 of them from before 2023)") == ["likely_human, a body of work from before 2023"]
    assert len(rows(found, "Was the audio generated?")) == 2

    act.loved_music = on_loved_music("Some Name")
    submission.lists.loved_music.cache_clear()
    value, why = verdict("Some Name", [SPOTIFY, OTHER_SPOTIFY])
    assert value == "likely_ai" and why.startswith(ONE_BY_ONE) and FOR_ALL not in why, "these do"


def test_pages_with_songs_in_common_are_one_artists(internet):
    for number in ("111", "222"):
        internet.album(number, "Some Name", ["One", "Two", "Three"])
    why = verdict("Some Name", [APPLE, OTHER_APPLE])[1]
    assert why.startswith(f"Some Name ({APPLE} and {OTHER_APPLE}, 3 songs from 2024): unclear")


def test_two_artists_on_one_apple_page(internet):
    """Apple has them there because they share the name. Its songs tie the act on the list to the singer's pages."""
    internet.artist(MB, "Some Name", (OTHER_SPOTIFY, APPLE), "singer")
    internet.album("111", "Some Name", [f"Sung {i}" for i in range(3)], released="2021-05-17")
    internet.album("111", "Some Name", ["New"])
    internet.loved_music = [{**on_loved_music("Some Name")[0], "spotify": {"artistId": SPOTIFY[-22:]}, "tracks": [{"title": "New", "releaseDate": "2024-05-17"}]}]
    for link in (OTHER_SPOTIFY, APPLE):
        value, why = verdict("Some Name", [SPOTIFY, link])
        assert value == "unclear" and why.startswith(f"{ONE_BY_ONE}Some Name ({SPOTIFY}, no list of recordings): likely_ai, on the word of loved.music alone.\nSome Name ({link}, 4 songs")


@pytest.mark.parametrize("released", ["2024-05-17", "2005-05-17"])
def test_there_is_no_verdict_on_a_page_that_nobody_knows(internet, listed, released):
    """It can be a performer's, and the page next to it that of an act with the same name. Or the other way round."""
    listed(*[{}] * (released > "2023"))
    internet.album("111", "Some Name", [f"Song {i}" for i in range(6)], released=released)
    found = answer("Some Name", [YOUTUBE, APPLE])
    assert found["verdict"]["verdict"] == "unclear"
    assert found["verdict"]["reasoning"].startswith(f"{ONE_BY_ONE}{YOUTUBE}: nothing is known about this page.\nSome Name ({APPLE}, 6 songs")
    assert FOR_ALL in found["verdict"]["reasoning"]
    assert [row["weight"] for row in found["verdict"]["evidence"] if row["source"].startswith((YOUTUBE, "Some Name ("))] == ["not counted", "counted"]
    assert verdict("Some Name", [APPLE])[0] in ("likely_ai", "likely_human")

    value, why = verdict("Some Name", [YOUTUBE])
    assert value == "unclear" and why.startswith(f"{YOUTUBE}: nothing is known about this page.\n{NOBODY}Found under this name:\nSome Name (")


def test_nobody_is_named_twice(act):
    act.album("222", "Other Name", ["One"])
    act.loved_music = [{**on_loved_music("Some Name")[0], "spotify": {"artistId": SPOTIFY[-22:]}}]
    assert verdict("Third Name", [SPOTIFY, APPLE, OTHER_APPLE])[1].count("this is Some Name") == 1
    act.artist(MB, "Performer", (SPOTIFY, APPLE))
    assert verdict("Performer", [SPOTIFY, APPLE, OTHER_APPLE])[1].count("has this artist as Some Name") == 1
    act.artist(OTHER_MB, "Another Performer", (SPOTIFY,))
    assert verdict("Some Name")[1].count(f"{SPOTIFY}: several artists share this page") == 1, "though both lists have it"
    why = verdict("Some Name", [SPOTIFY])[1]
    assert why.count("several artists share this page") == 1 and NO_ONE not in why


def test_the_pages_that_were_submitted_are_not_found_again(act):
    """Their artist also has the name that was typed, but the list has them under another one."""
    act.album("222", "Performer", ["One"])
    act.artist(MB, "Performer", (SPOTIFY, APPLE, OTHER_APPLE))
    why = verdict("Performer", [SPOTIFY])[1]
    assert f"{why}\n" == f"{SPOTIFY}: Soul Over AI has this artist as Some Name. Submit it under exactly that name.\n{NOBODY}"
    assert verdict("Performer", [YOUTUBE, SPOTIFY])[1].count("Soul Over AI has this artist as") == 1
    act.album("333", "Performer", ["Two"])
    assert "Found under this name:\nPerformer (https://music.apple.com/us/artist/333, 1 song from 2024): unclear" in verdict("Performer", [SPOTIFY])[1]


def test_an_artist_whom_only_apples_search_knows(internet):
    internet.album("111", "Some Name", ["One"])
    internet.instead = {"/lookup": (200, '{"results": []}')}
    assert f"{verdict('Some Name', [APPLE])[1]}\n" == f"{APPLE}: nothing is known about this page.\n{NOBODY}"
    assert f"Found under this name:\n{APPLE}: nothing is known about this page." in verdict("Some Name")[1]


def test_a_page_under_another_name(act):
    act.artist(MB, "Performer", (OTHER_SPOTIFY,), shows=3)
    value, why = verdict("Some Name", [OTHER_SPOTIFY, SPOTIFY])
    assert value == "unclear" and f"{OTHER_SPOTIFY}: this is Performer. Submit it under exactly that name.\n" in why and FOR_ALL in why


def test_a_link_that_cannot_be_used(act):
    """What was typed is not repeated, or anybody could have the program say what they like."""
    text = "https://Everything by this singer is stolen. See youtube.com"
    for link in (text, "https://open.spotify.com/track/0TestTrack000000000001?si=ShareCode123", "n/a"):
        result = CliRunner().invoke(cli, ["investigate", f"--apple-url={SPOTIFY}", f"--youtube-url={link}", "--", "Some Name"])
        found = json.loads(result.stdout)["verdict"]
        assert found["verdict"] == "unclear" and "The link for YouTube: this is not the address of an artist page on spotify, apple, " in found["reasoning"]
        assert f"Some Name ({SPOTIFY}, 6 songs from 2024): likely_ai" in found["reasoning"] and FOR_ALL in found["reasoning"] and ONE_BY_ONE not in found["reasoning"]
        assert not [words for words in ("stolen", "ShareCode123", "n/a") if words in result.stdout]
    value, why = verdict("Some Name", ["n/a"])
    assert value == "unclear" and why.startswith("The link for field 1: this is not the address of") and "Found under this name:" in why


def test_five_pages_are_the_most(internet):
    for number in range(100, 107):
        internet.album(str(number), "Some Name", [f"Song {i} of {number}" for i in range(6)], released="2005-05-17")
    links = [f"https://music.apple.com/us/artist/{number}" for number in range(100, 107)]
    assert verdict("Some Name", links[:5])[0] == "likely_human"
    found = answer("Some Name", links)["verdict"]
    assert found["verdict"] == "unclear"
    assert [link for link in links if f"{link}: not looked up, because 5 pages are the most." in found["reasoning"]] == links[5:]
    assert sum(row["source"].startswith("Some Name (") for row in found["evidence"]) == 5

    found = answer("Some Name", links[-1:], " ".join(links))["verdict"]["reasoning"]
    assert f"Some Name ({links[-1]}, 6 songs" in found, "the notes come last"
    assert verdict("Some Name", links[:1] * 3, " ".join(links[:1] * 4))[0] == "likely_human", "it is only one page"


def test_a_page_that_several_artists_share_needs_a_choice(internet):
    internet.artist(MB, "Some Name", (SPOTIFY,))
    internet.artist(OTHER_MB, "Other Name", (SPOTIFY,))
    value, why = verdict("Some Name", [SPOTIFY])
    assert value == "unclear" and f"{SPOTIFY}: several artists share this page. Add the link of the one you mean" in why


def test_another_page_can_make_the_choice(internet):
    """The channel is a label's."""
    internet.artist(MB, "Some Name", (CHANNEL, APPLE))
    internet.artist(OTHER_MB, "Other Name", (CHANNEL,))
    internet.album("111", "Some Name", [f"Old {i}" for i in range(6)], released="2005-05-17")
    value, why = verdict("Some Name", [CHANNEL, APPLE])
    assert value == "likely_human"
    assert why.startswith(f"Some Name ({APPLE}, 6 songs from 2005, 6 of them from before 2023): likely_human, a body of work from before 2023. Other artists share {CHANNEL}, so nothing there counts.\n")


def test_two_shared_pages_can_make_the_choice(internet):
    """Only one artist has both, but neither page is theirs alone."""
    internet.artist(MB, "Some Name", (CHANNEL, OTHER_APPLE, APPLE))
    internet.artist(OTHER_MB, "Other Name", (CHANNEL,))
    internet.artist("33333333-3333-4333-8333-333333333333", "Third Name", (OTHER_APPLE,))
    internet.album("111", "Some Name", [f"Old {i}" for i in range(6)], released="2005-05-17")
    value, why = verdict("Some Name", [CHANNEL, OTHER_APPLE])
    assert value == "likely_human" and why.startswith(f"Some Name ({APPLE}, 6 songs from 2005")
    assert f"Other artists share {OTHER_APPLE} and {CHANNEL}, so nothing there counts.\n" in why


@pytest.mark.parametrize("name", ["Performer", "Some Name"])
def test_a_page_of_somebody_else_is_not_shown_as_the_acts(act, name):
    """Also if they share the name with the act, and the page with others."""
    act.artist(MB, name, (CHANNEL,), shows=3)
    act.artist(OTHER_MB, "Another Performer", (CHANNEL,))
    value, why = verdict("Some Name", [CHANNEL, SPOTIFY])
    assert value == "unclear" and f"{CHANNEL}: several artists share this page" in why
    assert f"Some Name ({SPOTIFY}, 6 songs from 2024): likely_ai" in why


# ---------- notes ----------


def test_only_links_are_taken_from_the_notes(act):
    value, why = verdict("Some Name", [f" {SPOTIFY} ", ""], "They told me that it is all human.")
    assert value == "likely_ai" and why.partition("Please note: ")[2] == "only links to artist pages are taken from the notes, and there are none."
    for notes in (f"See {SPOTIFY}.", f"{SPOTIFY}?si=abc!", f"[their page]({SPOTIFY}), https://example.com/x and https://[", f"<{SPOTIFY}>\n{APPLE}"):
        value, why = verdict("Some Name", notes=notes)
        assert value == "likely_ai" and "Please note" not in why, notes


# ---------- sources ----------


def test_what_a_channel_says_is_shown_and_not_judged(act, monkeypatch, caplog):
    monkeypatch.setenv("YOUTUBE_API_KEY", "SecretKey123")
    act.channels["@some.name"] = "Songs made with AI"
    act.album("222", "Other Name", ["One"])
    found = answer("Other Name", [OTHER_APPLE, YOUTUBE])
    assert found["verdict"]["verdict"] == "unclear" and "made with AI" not in found["verdict"]["reasoning"]
    (row,) = (row for row in found["verdict"]["evidence"] if row["source"] == "YouTube")
    assert row == {"source": "YouTube", "finding": f'"Songs made with AI" on {YOUTUBE}', "weight": "not counted"}
    assert not caplog.messages, "the log of a run is public"

    act.down = {"www.googleapis.com"}
    found = answer("Other Name", [OTHER_APPLE, YOUTUBE])
    assert rows(found, "YouTube") == [f"{YOUTUBE} could not be read: www.googleapis.com does not answer"]
    assert "www.googleapis.com does not answer" in caplog.text and "SecretKey123" not in caplog.text

    act.down = set()
    act.artist(MB, "Some Name", (SPOTIFY, YOUTUBE))
    assert rows(answer("Some Name", [SPOTIFY]), "YouTube") == [f'"Songs made with AI" on {YOUTUBE}'], "also of an artist who is known"


@pytest.mark.parametrize(("host", "source"), [("itunes.apple.com", "Apple Music"), ("musicbrainz.org", "MusicBrainz"), ("huggingface.co", "loved.music")])
def test_no_verdict_while_a_source_is_down(act, caplog, host, source):
    act.down = {host}
    found = answer("Some Name", [SPOTIFY])
    assert found["verdict"]["verdict"] == "unclear" and f"unclear, {source} could not be read, so a verdict could be wrong.\n" in found["verdict"]["reasoning"]
    assert found["verdict"]["reasoning"].endswith(f"Please note: {source} could not be read, so there is no verdict. Submit this again later.")
    assert rows(found, "Could not be read. Run this again later") == [f"{source}: {host} does not answer"]
    assert caplog.text.count(host) == 1


@pytest.mark.parametrize("text", ["null", "[]", "{}", '"busy"', "<html>", '{"results": [null]}', '{"urls": [{}], "relations": 1}', '{"artists": [{"spotify": "x"}]}', '{"artists": [{}]}', NO_ID])
@pytest.mark.parametrize(("part", "source"), [("/lookup", "Apple Music"), ("/ws/2/url", "MusicBrainz"), ("/ws/2/artist", "MusicBrainz"), ("/ws/2/recording", "MusicBrainz"), ("huggingface.co", "loved.music")])
def test_an_answer_in_another_form_counts_as_none(act, part, source, text):
    act.artist(MB, "Some Name", (SPOTIFY, APPLE))
    act.instead = {part: (200, text)}
    value, why = verdict("Some Name", [SPOTIFY])
    assert value == "unclear" and why.endswith(f"Please note: {source} could not be read, so there is no verdict. Submit this again later.")


@pytest.mark.parametrize("number", [0, -3, 10**18, "x"])
def test_a_search_result_that_leads_to_no_page(internet, number):
    internet.instead = {"/search": (200, json.dumps({"results": [{"artistId": number, "artistName": "Some Name"}]}))}
    assert "Please note: Apple Music could not be read" in verdict("Some Name")[1]


def test_search_results_with_gaps(internet):
    rows = [{"artistName": "Some Name"}, {"artistId": 5}, {"artistId": None, "artistName": "Some Name"}, {"artistId": 111, "artistName": None}]
    internet.instead = {"/search": (200, json.dumps({"results": rows}))}
    assert verdict("Some Name")[1].endswith(f"Please note: {NO_ONE}.")


def test_no_verdict_if_a_source_fails_on_the_way(internet):
    """After the first page was read."""
    for number in ("111", "222"):
        internet.album(number, "Some Name", [f"Old {i} of {number}" for i in range(6)], released="2005-05-17")
    assert verdict("Some Name", [APPLE, OTHER_APPLE])[0] == "likely_human"
    calls = sum("musicbrainz.org" in address for address in internet.asked)
    internet.answers = {"musicbrainz.org": calls - 1}
    value, why = verdict("Some Name", [APPLE, OTHER_APPLE])
    assert f"Some Name ({APPLE}, 6 songs from 2005, 6 of them from before 2023): likely_human" in why
    assert value == "unclear" and why.endswith("Please note: MusicBrainz could not be read, so there is no verdict. Submit this again later.")


def test_nothing_is_said_to_be_unknown_while_a_source_is_down(internet):
    """It might know the page, or have another name for the artist."""
    internet.album("111", "Kino", ["One"])
    internet.down = {"musicbrainz.org"}
    value, why = verdict("\u041a\u0438\u043d\u043e", [YOUTUBE, APPLE])
    assert value == "unclear" and why.startswith(f"{ONE_BY_ONE}{YOUTUBE}: unclear, MusicBrainz could not be read, so a verdict could be wrong.\nKino ({APPLE}, 1 song from 2024): unclear, ")
    assert not [words for words in ("nothing is known", "this is", "A name alone") if words in why]


def test_a_search_that_fails_is_named(act):
    act.down = {"huggingface.co", "itunes.apple.com"}
    value, why = verdict("Nobody")
    assert value == "unclear" and why == f"{NOBODY}Please note: loved.music and Apple Music could not be read, so there is no verdict. Submit this again later."
    assert "MusicBrainz" not in verdict("Some Name")[1], "who is found is shown"


def test_a_source_that_fails_is_not_asked_again(act):
    act.down = {"musicbrainz.org", "itunes.apple.com", "huggingface.co"}
    answer("Some Name", [YOUTUBE, OTHER_SPOTIFY, OTHER_APPLE], CHANNEL)
    assert len(act.asked) == 3 * submission.web.TRIES

    act.down, act.asked = {"itunes.apple.com"}, []
    act.artist(MB, "Some Name", (OTHER_APPLE,))
    act.artist(OTHER_MB, "Other Name", (OTHER_APPLE,))
    value, why = verdict("Some Name", [OTHER_APPLE])
    assert value == "unclear" and "several artists share this page" in why and "Found under this name:" in why
    assert sum(address.startswith("https://itunes.apple.com/") for address in act.asked) == submission.web.TRIES, "nor for the search"


@pytest.mark.parametrize("links", [[YOUTUBE, OTHER_SPOTIFY, OTHER_APPLE, CHANNEL], []])
def test_an_answer_comes_while_the_page_still_waits(act, links):
    """It gives up after five minutes, and the run needs some of that to start."""
    for number in range(100, 105):
        act.album(str(number), "Some Name", [f"Song {number}"])
    act.takes = 25
    value, why = verdict("Some Name", links)
    assert value == "unclear" and "could not be read, so there is no verdict" in why
    assert act.clock.now <= submission.TIME + 10


def test_a_label_with_a_hundred_artists(internet):
    """Looking all of them up would take minutes."""
    for number in range(100):
        mbid = f"{number:08d}-1111-4111-8111-111111111111"
        internet.artist(mbid, f"Artist {number}", (CHANNEL, f"https://music.apple.com/us/artist/{number + 1000}"))
    internet.album("1099", "Artist 99", [f"Old {i}" for i in range(6)], released="2005-05-17")
    value, why = verdict("Artist 99", [CHANNEL, "https://music.apple.com/us/artist/1099"])
    assert value == "likely_human"
    value, why = verdict("Artist 99", [CHANNEL])
    assert value == "unclear" and why.count("https://musicbrainz.org/artist/") == 10 and "; 90 more." in why
    internet.album("111", "Some Name", ["One"])
    verdict("Some Name", [CHANNEL, APPLE])
    assert internet.clock.now < 90
