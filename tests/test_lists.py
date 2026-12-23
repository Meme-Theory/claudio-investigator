"""The published lists of AI music artists."""

from __future__ import annotations

import json

import pytest
import requests

from investigator import lists
from investigator.pages import LinkError
from investigator.resolve import Artist, resolve

from .conftest import use_soul_over_ai

S1, S2 = "0TestArtist00000000001", "0TestArtist00000000002"
SPOTIFY, OTHER_SPOTIFY = (f"https://open.spotify.com/artist/{i}" for i in (S1, S2))
APPLE, OTHER_APPLE = "https://music.apple.com/us/artist/111", "https://music.apple.com/us/artist/222"
CHANNEL = "UC0123456789abcdefghijkl"
YOUTUBE = f"https://www.youtube.com/channel/{CHANNEL}"
MB, OTHER_MB = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"
ENTRY = {
    "name": "Some Name", "spotify": S1, "apple": 111, "youtube": None, "removed": False,
    "disclosure": "none", "notes": None, "markers": ["anonymous"], "issue": None, "dateAdded": "2025-11-25T00:00:00Z",
}  # fmt: skip
OTHER = {"name": "Other Name", "spotify": S2, "apple": 222}
QUOTE = 'The bio states: "All songs are made with AI."'


@pytest.fixture
def soul_over_ai(monkeypatch, tmp_path, internet):
    def use(*changes: dict) -> None:
        path = tmp_path / "artists.json"
        path.write_text(json.dumps([{**ENTRY, **change} for change in changes]))
        use_soul_over_ai(monkeypatch, path)

    return use


def listed(artist: Artist) -> list[str]:
    return [x.name for x in artist.listings]


# ---------- what the lists say ----------


@pytest.mark.parametrize(
    ("disclosure", "notes", "disclosed"),
    [
        ("full", QUOTE, "yes"),
        ("confirmed", "The bio states: “Made with AI.”", "partly"),  # it may mean the cover
        ("confirmed", 'Instagram: "vocals and beats by Ai"', "partly"),
        ("confirmed", 'Le site dit : «voix générées par IA».', "partly"),
        ("partial", 'The bio states: "Vocals: Suno."', "partly"),
        ("partial", "Every release is from 2025, with generated covers.", None),  # not the artist's words
        ("full", 'Uses AI covers, and calls themselves a "virtual artist".', None),  # which can mean anything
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


def test_the_copy_in_this_repository_has_the_fields():
    lists.soul_over_ai.cache_clear()
    entries = lists.soul_over_ai()
    assert len(entries) > 1_000
    assert all(entry.name and entry.pages[0].platform == "spotify" for entry in entries)
    assert {entry.disclosed for entry in entries} == {None, "yes", "partly"}


def test_loved_music_is_looked_up_by_spotify_id(internet):
    track = {"title": "One", "isrc": "USS1Z2400001", "releaseDate": "2025-01-01"}
    row = {"name": "Some Name", "spotify": {"artistId": S1}, "verifiedAt": "2026-10-01T08:00:00Z", "tracks": [track, {"title": "Two", "isrc": None}]}
    internet.loved_music = [row]
    (entry,) = lists.loved_music([S1, S2])
    assert (entry.source, entry.since, entry.disclosed, entry.name) == ("loved.music", "2026-10-01", None, "Some Name")
    assert entry.recordings == [{"title": "One", "released": "2025-01-01", "isrc": "USS1Z2400001"}, {"title": "Two", "released": None, "isrc": None}]
    assert lists.loved_music([S2]) == []
    artist = resolve([SPOTIFY])
    assert (artist.name, artist.listings) == ("Some Name", [entry])


def test_loved_music_is_not_asked_without_a_spotify_page(internet):
    resolve([APPLE])
    assert not any("huggingface" in address for address in internet.asked)


def test_a_list_that_has_gone_is_an_error(monkeypatch, internet):
    monkeypatch.setattr(lists, "LOVED_MUSIC", "https://example.org/gone")
    with pytest.raises(requests.RequestException):
        lists.loved_music([S1])


# ---------- whom they mean ----------


def test_an_entry_gives_the_artists_other_pages(soul_over_ai, internet):
    soul_over_ai({})
    internet.album("111", "Some Name", ["One"])
    for links in ([SPOTIFY], [APPLE], [SPOTIFY, APPLE]):
        artist = resolve(links)
        assert artist.ids == {"spotify": S1, "apple": "111"}
        assert (artist.name, listed(artist)) == ("Some Name", ["Some Name"])
        assert not artist.notes
    assert not resolve([OTHER_SPOTIFY]).listings


def test_an_entry_counts_whichever_links_are_given(soul_over_ai, internet):
    """Apple has given the artist another ID since they were listed."""
    soul_over_ai({})
    internet.artist(MB, "Some Name", (SPOTIFY, OTHER_APPLE))
    internet.album("222", "Some Name", ["One"])
    for links in ([SPOTIFY], [OTHER_APPLE], [SPOTIFY, OTHER_APPLE], [f"https://musicbrainz.org/artist/{MB}"]):
        assert listed(resolve(links)) == ["Some Name"]


@pytest.mark.parametrize("in_common", [{}, {"apple": None, "youtube": CHANNEL}])
def test_every_name_of_the_artist_counts(soul_over_ai, internet, in_common):
    """MusicBrainz has another one than Apple and the list. The result does not depend on the link."""
    soul_over_ai(in_common)
    internet.artist(MB, "Some Name Band", (APPLE, YOUTUBE))
    internet.album("111", "Some Name", ["One"])
    entry = f"https://musicbrainz.org/artist/{MB}"
    for link in (SPOTIFY, APPLE, YOUTUBE, entry):
        artist = resolve([link])
        assert artist.ids == {"spotify": S1, "apple": "111", "youtube": CHANNEL, "musicbrainz": MB}
        assert (artist.name, listed(artist)) == ("Some Name", ["Some Name"])
        (note,) = artist.notes
        assert note.startswith(f"Not the same name everywhere: Some Name ({APPLE}); Some Name Band ({entry}); Some Name (Soul Over AI). ")


def test_an_apple_page_with_another_name_is_not_taken_from_an_entry(soul_over_ai, internet):
    soul_over_ai({})
    internet.album("111", "Performer", ["Theirs"])
    artist = resolve([SPOTIFY])
    assert (listed(artist), artist.ids, artist.recordings) == (["Some Name"], {"spotify": S1}, [])
    assert artist.notes == [f"Soul Over AI has {APPLE} as a page of Some Name, but Apple Music calls that artist Performer. Find out which is right"]


def test_two_entries_for_one_artist(soul_over_ai):
    for entries in ([{}, {"name": "Other Name"}], [{"name": "Other Name"}, {}]):
        soul_over_ai(*entries)
        artist = resolve([SPOTIFY])
        assert artist.name == "Other Name" and len(artist.listings) == 2
        assert artist.notes == ["Not the same name everywhere: Other Name (Soul Over AI); Some Name (Soul Over AI). Find out whether that is one artist"]


def test_the_name_tells_which_artist_of_a_label_is_meant(soul_over_ai, internet):
    internet.artist(MB, "Some Name", (YOUTUBE,))
    internet.artist(OTHER_MB, "Other Name", (YOUTUBE, OTHER_SPOTIFY))
    assert resolve([SPOTIFY, YOUTUBE]).ids == {"spotify": S1}, "not being the other one is not enough"
    soul_over_ai({"apple": None})  # with the name
    assert resolve([SPOTIFY, YOUTUBE]).ids == {"spotify": S1, "musicbrainz": MB}
    internet.artist("33333333-3333-4333-8333-333333333333", "SOME NAME", (YOUTUBE,))
    assert resolve([SPOTIFY, YOUTUBE]).ids == {"spotify": S1}, "either of them can be meant"


def test_a_shared_channel_makes_nobody_a_listed_artist(soul_over_ai, internet):
    """Labels put their artists on one channel."""
    soul_over_ai({"youtube": CHANNEL, "disclosure": "full", "notes": QUOTE})
    internet.artist(MB, "Performer", (OTHER_SPOTIFY, YOUTUBE))
    artist = resolve([OTHER_SPOTIFY])
    assert artist.ids["spotify"] == S2 and artist.ids["youtube"] == CHANNEL
    assert not artist.listings and "apple" not in artist.ids
    assert artist.notes == [f"Soul Over AI has {YOUTUBE} as a page of Some Name {SPOTIFY}. Find out whether that is this artist"]


@pytest.mark.parametrize("own", [OTHER_SPOTIFY, OTHER_APPLE])
def test_a_channel_does_not_connect_two_artists(soul_over_ai, internet, own):
    """MusicBrainz has the channel of a label for one of its artists, and the list for another one."""
    soul_over_ai({"youtube": CHANNEL})
    internet.artist(MB, "Performer", (YOUTUBE, own))
    with pytest.raises(LinkError, match="nothing shows that"):
        resolve([SPOTIFY, YOUTUBE])
    assert resolve([SPOTIFY]).ids == {"spotify": S1, "apple": "111"}
    assert resolve([YOUTUBE]).name == "Performer"

    internet.entries[MB]["name"] = "Some Name"
    if own == OTHER_APPLE:
        assert resolve([SPOTIFY, YOUTUBE]).entry, "with the same name it is one artist"
    else:
        with pytest.raises(LinkError, match="nothing shows that"):  # but not with another Spotify page
            resolve([SPOTIFY, YOUTUBE])


def test_the_channel_of_a_label_does_not_win_over_the_artists_own_page(soul_over_ai, internet):
    soul_over_ai({"youtube": CHANNEL})
    internet.album("222", "Performer", ["One"])
    for links in ([YOUTUBE, OTHER_APPLE], [OTHER_APPLE, YOUTUBE]):
        with pytest.raises(LinkError, match="nothing shows that"):
            resolve(links)
        assert not resolve(links, same_artist=True).listings


def test_the_same_apple_page_needs_the_same_name(soul_over_ai, internet):
    """Apple puts artists with the same name on one page, and changes names."""
    soul_over_ai({})
    internet.album("111", "Performer", ["One"])
    artist = resolve([APPLE])
    assert artist.name == "Performer" and not artist.listings
    assert "Some Name" in artist.notes[0]


def test_an_entry_does_not_bring_back_a_shared_page(soul_over_ai, internet):
    """Two artists share a Spotify page, and the list has it for one of them."""
    internet.artist(MB, "Some Name", (SPOTIFY, APPLE))
    internet.artist(OTHER_MB, "Some Name", (SPOTIFY,), "producer")
    internet.album("111", "Some Name", ["One"])
    soul_over_ai({})
    artist = resolve([APPLE])
    assert artist.listings and artist.others and not artist.notes
    assert artist.ids == {"apple": "111", "musicbrainz": MB}
    producer = resolve([f"https://musicbrainz.org/artist/{OTHER_MB}"])
    assert not producer.listings
    assert producer.notes == [f"Soul Over AI has {SPOTIFY} as a page of Some Name {SPOTIFY}. Find out whether that is this artist"]


def test_the_pages_of_an_entry_are_checked_with_musicbrainz(soul_over_ai, internet):
    """The list has a singer's Apple page for a generated act of the same name."""
    soul_over_ai({"spotify": S2})
    internet.artist(MB, "Some Name", (SPOTIFY, APPLE), "singer", shows=3)
    internet.album("111", "Some Name", ["Theirs"], released="2004-05-17")
    act = resolve([OTHER_SPOTIFY])
    assert (listed(act), act.ids, act.entry, act.recordings) == (["Some Name"], {"spotify": S2}, None, [])
    assert act.notes == [f"{APPLE} was not used, because MusicBrainz has it as a page of Some Name (singer) https://musicbrainz.org/artist/{MB}"]
    singer = resolve([APPLE])
    assert not singer.listings and singer.entry["id"] == MB

    internet.artist(OTHER_MB, "Some Name", (OTHER_SPOTIFY,), "producer")
    act = resolve([OTHER_SPOTIFY])
    assert (act.entry["id"], act.recordings) == (OTHER_MB, [])


def test_a_performer_on_the_list_is_the_same_by_any_link(soul_over_ai, internet):
    """MusicBrainz has only their Apple page."""
    soul_over_ai({})
    internet.artist(MB, "Some Name", (APPLE,), shows=3)
    internet.album("111", "Some Name", ["One"])
    for links in ([SPOTIFY], [APPLE], [SPOTIFY, APPLE]):
        artist = resolve(links)
        assert artist.ids == {"spotify": S1, "apple": "111", "musicbrainz": MB}
        assert listed(artist) == ["Some Name"] and not artist.notes


def test_a_channel_with_two_entries_needs_a_choice(soul_over_ai, internet):
    """There are two of these in the list."""
    soul_over_ai({"youtube": CHANNEL}, {**OTHER, "youtube": CHANNEL})
    with pytest.raises(LinkError, match=f"several artists share this page.*Some Name {SPOTIFY}; Other Name {OTHER_SPOTIFY}"):
        resolve([YOUTUBE])
    assert listed(resolve([OTHER_SPOTIFY])) == ["Other Name"]
    assert listed(resolve([YOUTUBE, SPOTIFY])) == ["Some Name"]
