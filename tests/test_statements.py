"""What there is to read of an artist's own words. The rule for what counts is in test_rule.py."""

from __future__ import annotations

import pytest

from investigator.pages import parse
from investigator.statements import Statement, to_read

SPOTIFY = "https://open.spotify.com/artist/0TestArtist00000000001"
HANDLE, CHANNEL = "https://www.youtube.com/@Some.Name", "https://www.youtube.com/channel/UC0123456789abcdefghijkl"
KEY = "SecretKey123"


@pytest.fixture
def key(monkeypatch, internet):
    monkeypatch.setenv("YOUTUBE_API_KEY", KEY)
    return internet


def read(*links: str) -> list[tuple[str, str, bool]]:
    return [tuple(words) for words in to_read(map(parse, links))]


def test_a_channels_description_is_shown_word_for_word(key):
    key.channels = {"@Some.Name": "Songs by me.\n\nMusic:  AI \U0001f3b5", "UC0123456789abcdefghijkl": "Just songs."}
    assert read(HANDLE, CHANNEL) == [
        ("YouTube", f'"Songs by me. Music: AI \U0001f3b5" on {HANDLE}', False),
        ("YouTube", f'"Just songs." on {CHANNEL}', False),
    ]
    assert len(key.asked) == 2 and KEY not in "".join(key.asked), "addresses end up in logs"


def test_a_channel_with_nothing_to_read(key):
    key.channels = {"@Some.Name": " \n"}
    assert read(HANDLE, CHANNEL) == [("YouTube", f"{HANDLE} has no description", False), ("YouTube", f"{CHANNEL} is not there any more", False)]


def test_a_channel_that_cannot_be_read_is_an_error(key):
    key.down = {"www.googleapis.com"}
    ((source, line, failed),) = read(HANDLE)
    assert (source, failed) == ("YouTube", True)
    assert line == f"{HANDLE} could not be read: www.googleapis.com does not answer"


def test_without_a_key_a_person_reads_it_there(internet):
    expected = [("Spotify", f"read the bio on {SPOTIFY}", False), ("YouTube", f"read the description on {HANDLE}", False)]
    assert read(SPOTIFY, HANDLE) == expected
    assert read("https://music.apple.com/us/artist/111", "https://www.deezer.com/artist/5") == []
    assert not internet.asked


def test_the_page_that_a_statement_is_on():
    def on(link: str) -> object:
        return Statement("yes", "Made with AI", link, "2026-12-01").page

    assert on(HANDLE) == parse("https://www.youtube.com/@some.name")
    assert on("https://www.youtube.com/watch?v=0TestVideo1") is None
    assert on("https://band.example/about") is None
