"""From links to an artist and a list of recordings."""

from __future__ import annotations

import pytest
import requests
import responses

from investigator import resolve as r
from investigator import web

SPOTIFY = "https://open.spotify.com/artist/0TestArtist00000000001"
OTHER_SPOTIFY = "https://open.spotify.com/artist/0TestArtist00000000002"
APPLE = "https://music.apple.com/gb/artist/111"
MB, OTHER_MB = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"


def song(title: str, released: str | None = "2024-05-17", seconds: float | None = 180, *isrcs: str) -> r.Recording:
    return r.Recording(title, released, seconds, list(isrcs))


# ---------- links ----------


@pytest.mark.parametrize(
    ("link", "platform", "value"),
    [
        ("https://open.spotify.com/artist/0TestArtist00000000001?si=abc", "spotify", "0TestArtist00000000001"),
        ("https://open.spotify.com/intl-de/artist/0TestArtist00000000001", "spotify", "0TestArtist00000000001"),
        ("open.spotify.com/artist/0TestArtist00000000001", "spotify", "0TestArtist00000000001"),
        ("spotify:artist:0TestArtist00000000001", "spotify", "0TestArtist00000000001"),
        ("https://music.apple.com/us/artist/some-name/111", "apple", "111"),
        ("https://music.apple.com/artist/111", "apple", "111"),
        ("https://itunes.apple.com/gb/artist/some-name/id111?uo=4", "apple", "111"),
        ("https://www.youtube.com/channel/UC0123456789abcdefghijkl", "youtube", "UC0123456789abcdefghijkl"),
        ("https://music.youtube.com/channel/UC0123456789abcdefghijkl", "youtube", "UC0123456789abcdefghijkl"),
        ("https://www.youtube.com/@some.name/videos", "youtube", "@some.name"),
        ("https://www.deezer.com/en/artist/222", "deezer", "222"),
        (f"https://musicbrainz.org/artist/{MB}", "musicbrainz", MB),
    ],
)
def test_links_give_platform_and_id(link, platform, value):
    page = r.parse(link)
    assert (page.platform, page.id) == (platform, value)
    assert r.is_link(link)
    assert r.parse(page.link) == page, "the plain address has to lead to the same page"


@pytest.mark.parametrize(
    "link",
    [
        "https://open.spotify.com/track/0TestArtist00000000001",
        "https://music.apple.com/us/album/some-name/111",
        "https://www.youtube.com/watch?v=abcdefghijk",
        "https://open.spotify.com.example.org/artist/0TestArtist00000000001",
        "https://example.com/artist/111",
    ],
)
def test_other_links_are_refused(link):
    with pytest.raises(r.LinkError):
        r.parse(link)


@pytest.mark.parametrize("text", ["Some Name", "song.mp3", "music/some name.wav", "AC/DC", "Dr. Dre"])
def test_names_and_files_are_no_links(text):
    assert not r.is_link(text)


# ---------- recordings ----------


def test_titles_are_compared_without_guests_and_punctuation():
    assert r.plain("Don\u2019t Stop! (feat. Somebody)") == r.plain("dont stop [ft. Somebody Else]") == "dontstop"
    assert r.plain("Don't Stop (Live)") != r.plain("Don't Stop")


def test_isrc_year():
    assert r.isrc_year("USS1Z2400001") == 2024
    assert r.isrc_year("GBAYE6900001") == 1969
    assert r.isrc_year("not a code") is None


def test_recordings_from_before_the_generators():
    assert song("a", "2022-12-31").older and song("a", "2019").older
    assert not song("a", "2023-01-01").older
    assert not song("a", None).older


def test_a_date_that_every_isrc_contradicts_does_not_count():
    assert song("a", "2019-01-01", 180, "USS1Z2400001").date_disputed
    assert not song("a", "2019-01-01", 180, "USS1Z2400001").older
    assert song("a", "2019-01-01", 180, "USS1Z1900001", "USS1Z2400001").older


def test_merging_keeps_the_earliest_date_and_every_isrc():
    merged = r.merge(
        [
            song("Same (feat. X)", "2024-05-17", 180.4, "USS1Z2400001"),
            song("same", "2024-03-01", 179, "USS1Z2400002"),
            song("Same", "2021-01-01", 240),  # another version
            song("First", "2020-01-01"),
        ]
    )
    assert [(x.title, x.released) for x in merged] == [("First", "2020-01-01"), ("Same", "2021-01-01"), ("Same (feat. X)", "2024-03-01")]
    assert merged[-1].isrcs == ["USS1Z2400001", "USS1Z2400002"]


@pytest.mark.parametrize(
    ("title", "seconds", "isrc", "found"),
    [
        ("night drive", 181, None, "Night Drive"),
        ("02 - Some Name - Night Drive", 181, None, "Night Drive"),
        ("Night Drive (Remastered)", 300, None, "Night Drive (Remastered)"),
        ("Night Drive", 300, None, "Night Drive (Remastered)"),
        ("something else", 100, "USS1Z2400001", "Night Drive"),
        ("Night Drive", 200, None, None),  # another length
        ("Night Drive", None, None, None),  # a file that cannot be read
        ("Go", 180, None, None),  # too short to look for inside other titles
        ("Unknown", 180, None, None),
    ],
)
def test_files_are_matched_by_isrc_or_by_title_and_length(title, seconds, isrc, found):
    known = [song("Night Drive", "2024-01-01", 180, "USS1Z2400001"), song("Night Drive (Remastered)", "2024-01-01", 300), song("Gone", "2024-01-01", 180)]
    match = r.find(known, title, seconds, isrc)
    assert (match and match.title) == found


def test_the_sample_is_the_same_for_everyone():
    new, old = [song(f"New {i}") for i in range(40)], [song(f"Old {i}", "2015-01-01") for i in range(40)]
    sample = r.Artist(recordings=[*new, *old]).sample()
    assert len(sample) == r.SAMPLE
    assert not any(x.older for x in sample)
    assert sample == r.Artist(recordings=[*old, *reversed(new)]).sample()


# ---------- links -> artist ----------


def test_a_spotify_link_leads_to_the_other_pages_and_the_recordings(internet):
    internet.artist(MB, "Some Name", (SPOTIFY, APPLE))
    internet.album("111", "Some Name", ["One", "Two"])
    internet.recordings[MB] = [
        {"title": "One", "first-release-date": "2024-02-01", "length": 181_000, "isrcs": ["USS1Z2400001"]},
        {"title": "Bootleg", "first-release-date": "", "length": 181_000},
    ]
    artist = r.resolve([SPOTIFY])
    assert artist.name == "Some Name"
    assert artist.ids == {"spotify": "0TestArtist00000000001", "apple": "111", "musicbrainz": MB}
    assert artist.store == "gb"
    assert [(x.title, x.released, x.isrcs) for x in artist.recordings] == [("One", "2024-02-01", ["USS1Z2400001"]), ("Two", "2024-05-17", [])]
    assert not artist.notes and not artist.others and not artist.unavailable


def test_songs_that_only_feature_the_artist_are_left_out(internet):
    internet.album("111", "Some Name", ["Mine"])
    internet.songs["111"][1].append({**internet.songs["111"][1][0], "trackName": "Not Mine", "artistId": 999})
    assert [x.title for x in r.resolve([APPLE]).recordings] == ["Mine"]


def test_an_artist_whom_apple_does_not_know(internet):
    artist = r.resolve([APPLE])
    assert artist.recordings == []
    assert "no artist 111" in artist.notes[0]


def test_a_page_shared_by_two_artists_needs_a_choice(internet):
    """The same name on one page. Judging the page would judge one artist by the other's recordings."""
    internet.artist(MB, "Some Name", (SPOTIFY, APPLE), "rock band, 2002-2006")
    internet.artist(OTHER_MB, "Some Name", (SPOTIFY,), "producer")
    internet.album("111", "Some Name", ["One"])

    with pytest.raises(r.LinkError, match="several artists share this page") as e:
        r.resolve([SPOTIFY])
    assert "rock band, 2002-2006" in str(e.value) and f"https://musicbrainz.org/artist/{OTHER_MB}" in str(e.value)

    artist = r.resolve([SPOTIFY, f"https://musicbrainz.org/artist/{MB}"])
    assert artist.ids == {"musicbrainz": MB, "apple": "111"}, "the shared page identifies nobody"
    assert [x.title for x in artist.recordings] == ["One"]
    assert len(artist.others) == 1 and "producer" in artist.others[0]


def test_a_shared_apple_page_is_not_read(internet):
    internet.artist(MB, "Some Name", (SPOTIFY, APPLE))
    internet.artist(OTHER_MB, "Some Name", (APPLE,), "producer")
    internet.album("111", "Some Name", ["Somebody's"])
    internet.recordings[MB] = [{"title": "Mine", "first-release-date": "2004", "length": 180_000}]
    artist = r.resolve([SPOTIFY])
    assert [x.title for x in artist.recordings] == ["Mine"]
    assert artist.others


def test_links_to_different_artists_are_refused(internet):
    internet.artist(MB, "Some Name", (SPOTIFY,))
    internet.artist(OTHER_MB, "Some Name", (APPLE,))
    for links in ([SPOTIFY, APPLE], [f"https://musicbrainz.org/artist/{MB}", APPLE]):
        with pytest.raises(r.LinkError, match="different artists"):
            r.resolve(links)
    with pytest.raises(r.LinkError, match="two different spotify pages"):
        r.resolve([SPOTIFY, OTHER_SPOTIFY])
    with pytest.raises(r.LinkError, match="no artist with this ID"):
        r.resolve(["https://musicbrainz.org/artist/33333333-3333-4333-8333-333333333333"])


def test_links_that_nothing_ties_together_get_a_note(internet):
    internet.artist(MB, "Some Name", (SPOTIFY,))
    internet.album("111", "Some Name", ["One"])
    artist = r.resolve([SPOTIFY, APPLE])
    assert any("Compare the pages" in note for note in artist.notes)
    assert artist.recordings


def test_an_entry_that_mentions_ai_gets_a_note(internet):
    internet.artist(MB, "Some Name", (SPOTIFY,), "AI generated artist")
    assert r.resolve([SPOTIFY]).notes == ['MusicBrainz describes this artist as "AI generated artist"']


def test_a_source_that_does_not_answer_is_named(internet):
    internet.album("111", "Some Name", ["One"])
    internet.down = {"musicbrainz.org"}
    artist = r.resolve([APPLE])
    assert list(artist.unavailable) == ["MusicBrainz"]
    assert [x.title for x in artist.recordings] == ["One"]


def test_a_name_gives_candidates(internet):
    internet.album("111", "Some Name", [])
    assert r.candidates("some name") == [{"name": "Some Name", "genre": "", "link": "https://music.apple.com/us/artist/111"}]


# ---------- HTTP ----------


def test_a_busy_service_is_asked_again(monkeypatch):
    monkeypatch.delenv("MUSICBRAINZ_USER_AGENT", raising=False)
    monkeypatch.setattr("time.sleep", lambda seconds: None)
    web._session.cache_clear()
    with responses.RequestsMock() as mock:
        for _ in range(3):
            mock.get("https://musicbrainz.org/ws/2/x", status=503)
        mock.get("https://musicbrainz.org/ws/2/x", json={"ok": True})
        assert web.get("https://musicbrainz.org/ws/2/x") == {"ok": True}
        assert "ClAudioInvestigator" in mock.calls[0].request.headers["User-Agent"]


def test_only_a_missing_page_is_nothing(internet):
    assert web.look_up(f"https://musicbrainz.org/ws/2/artist/{MB}") is None
    internet.down = {"musicbrainz.org"}
    with pytest.raises(requests.RequestException):
        web.look_up(f"https://musicbrainz.org/ws/2/artist/{MB}")
