"""The published lists of AI music artists."""

from __future__ import annotations

import json

import pytest
import requests

from investigator import lists, resolve

from .conftest import use_soul_over_ai

S1, S2 = "0TestArtist00000000001", "0TestArtist00000000002"
MB, OTHER_MB = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"
CHANNEL = "UC0123456789abcdefghijkl"
ENTRY = {
    "name": "Some Name", "spotify": S1, "apple": 111, "youtube": None, "removed": False,
    "disclosure": "none", "notes": None, "markers": ["anonymous"], "issue": None, "dateAdded": "2025-11-25T00:00:00Z",
}  # fmt: skip
QUOTE = 'The bio states: "All songs are made with AI."'


@pytest.fixture
def soul_over_ai(monkeypatch, tmp_path, internet):
    def use(*changes: dict) -> None:
        path = tmp_path / "artists.json"
        path.write_text(json.dumps([{**ENTRY, **change} for change in changes]))
        use_soul_over_ai(monkeypatch, path)

    return use


def look_up(*links: str) -> resolve.Artist:
    return resolve.resolve(links)


SPOTIFY, OTHER_SPOTIFY = (f"https://open.spotify.com/artist/{i}" for i in (S1, S2))
APPLE = "https://music.apple.com/us/artist/111"
YOUTUBE = f"https://www.youtube.com/channel/{CHANNEL}"


@pytest.mark.parametrize(
    ("disclosure", "notes", "disclosed"),
    [
        ("full", QUOTE, "yes"),
        ("confirmed", "The bio states: “Made with AI.”", "yes"),
        ("confirmed", 'Instagram: "vocals and beats by Ai"', "yes"),
        ("confirmed", 'Le site dit : «voix générées par IA».', "yes"),
        ("partial", 'The bio states: "Vocals: Suno."', "partly"),
        ("partial", "Every release is from 2025, with generated covers.", None),  # not the artist's words
        ("confirmed", 'Uses AI covers, and calls themselves a "virtual artist".', None),  # which can mean anything
        ("confirmed", 'Released a 12" single and a 7" single.', None),
        ("partial", 'The bio states: "J\'ai écrit les paroles, with modern audio tools."', None),
        ("confirmed", None, None),
        ("none", 'The label writes "AI artist".', None),
    ],
)
def test_a_disclosure_needs_words_that_name_ai(soul_over_ai, disclosure, notes, disclosed):
    soul_over_ai({"disclosure": disclosure, "notes": notes})
    (entry,) = lists.soul_over_ai()
    assert entry.disclosed == disclosed
    assert notes is None or entry.says == notes


def test_a_listing_without_notes_shows_the_signs_it_rests_on(soul_over_ai):
    soul_over_ai({}, {"issue": 12}, {"removed": True})
    first, second = lists.soul_over_ai()
    assert first.says == "disclosure: none, signs: anonymous"
    assert (first.since, first.link, first.ids) == ("2025-11-25", "https://souloverai.com", {"spotify": S1, "apple": "111"})
    assert second.link.endswith("/issues/12")


def test_an_entry_gives_the_artists_other_pages(soul_over_ai, internet):
    soul_over_ai({})
    internet.album("111", "Some Name", ["One"])
    for links in ([SPOTIFY], [APPLE], [SPOTIFY, APPLE]):
        artist = look_up(*links)
        assert artist.ids == {"spotify": S1, "apple": "111"}
        assert (artist.name, [x.source for x in artist.listings]) == ("Some Name", ["Soul Over AI"])
        assert artist.links == links and not artist.notes, "the list ties them together"
    assert not look_up(OTHER_SPOTIFY).listings


def test_a_shared_channel_makes_nobody_a_listed_artist(soul_over_ai, internet):
    """Labels put their artists on one channel. In the list itself, two channels belong to two entries each."""
    soul_over_ai({"youtube": CHANNEL, "disclosure": "confirmed", "notes": QUOTE})
    internet.artist(MB, "Performer", (OTHER_SPOTIFY, YOUTUBE))
    artist = look_up(OTHER_SPOTIFY)
    assert artist.ids["spotify"] == S2 and artist.ids["youtube"] == CHANNEL
    assert not artist.listings and "apple" not in artist.ids


def test_an_entry_does_not_bring_back_a_shared_page(soul_over_ai, internet):
    """Two artists share a Spotify page, and the list has it for one of them."""
    internet.artist(MB, "Some Name", (SPOTIFY, APPLE))
    internet.artist(OTHER_MB, "Some Name", (SPOTIFY,), "producer")
    internet.album("111", "Some Name", ["One"])
    soul_over_ai({})
    artist = look_up(APPLE)
    assert artist.listings and artist.others
    assert artist.ids == {"apple": "111", "musicbrainz": MB}


def test_a_channel_with_two_entries_needs_a_choice(soul_over_ai):
    soul_over_ai({"youtube": CHANNEL}, {"youtube": CHANNEL, "name": "Other Name", "spotify": S2, "apple": 222})
    with pytest.raises(resolve.LinkError, match=f"several artists share this page.*Some Name {SPOTIFY}; Other Name {OTHER_SPOTIFY}"):
        look_up(YOUTUBE)
    assert look_up(OTHER_SPOTIFY).name == "Other Name"
    assert look_up(YOUTUBE, SPOTIFY).name == "Some Name"


def test_the_copy_in_this_repository_has_the_fields():
    lists.soul_over_ai.cache_clear()
    entries = lists.soul_over_ai()
    assert len(entries) > 1_000
    assert all(entry.name and entry.ids for entry in entries)
    assert {entry.disclosed for entry in entries} == {None, "yes", "partly"}


def test_loved_music_is_looked_up_by_spotify_id(internet):
    track = {"title": "One", "isrc": "USS1Z2400001", "releaseDate": "2025-01-01"}
    internet.loved_music = [{"name": "Some Name", "spotify": {"artistId": S1}, "verifiedAt": "2026-10-01T08:00:00Z", "tracks": [track]}]
    entry = lists.loved_music(S1)
    assert (entry.source, entry.since, entry.disclosed, entry.name) == ("loved.music", "2026-10-01", None, "Some Name")
    assert entry.recordings == [{"title": "One", "isrc": "USS1Z2400001"}]
    assert lists.loved_music(S2) is None
    artist = look_up(SPOTIFY)
    assert (artist.name, artist.listings) == ("Some Name", [entry])


def test_loved_music_is_not_asked_without_a_spotify_id(internet):
    look_up(APPLE)
    assert not any("huggingface" in address for address in internet.asked)


def test_a_list_that_has_gone_is_an_error(monkeypatch, internet):
    monkeypatch.setattr(lists, "LOVED_MUSIC", "https://example.org/gone")
    with pytest.raises(requests.RequestException):
        lists.loved_music(S1)
