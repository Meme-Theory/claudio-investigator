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


def rec(title: str, released: str | None = "2024-05-17", seconds: float | None = 180, *isrcs: str) -> r.Recording:
    return r.Recording(title, released, seconds, list(isrcs))


def titles(artist: r.Artist) -> list[str]:
    return [x.title for x in artist.recordings]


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
        ("https://www.youtube.com/@some.name%3Fsi%3DShareCode123", "youtube", "@some.name"),  # encoded on the way
        ("https://www.youtube.com/@%E0%A4%B9%E0%A4%BF%E0%A4%A8%E0%A5%8D%E0%A4%A6%E0%A5%80", "youtube", "@\u0939\u093f\u0928\u094d\u0926\u0940"),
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
        "https://[open.spotify.com/artist/0TestArtist00000000001",
        "https://www.youtube.com/@some.name%00",
        "https://www.youtube.com/@some.name&si=ShareCode123",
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
    assert len(r.merge([r.Recording("🌊", seconds=60), r.Recording("🔥", seconds=60)])) == 2, "titles without letters are titles too"


@pytest.mark.parametrize(
    "title",
    ["Night Drive (Radio Edit)", "Night Drive (feat. Somebody) [Slowed]", "Night Drive - Live", "Night Drive (Remastered 2024)", "Night Drive (Take 2)", "NIGHT DRIVE (But It Hits Hard) [Rock Cover]"],
)
def test_versions_of_a_song(title):
    assert r.song(title) == r.song("Night Drive")


@pytest.mark.parametrize("title", ["Night Drive (Part 2)", "Night Drive II", "Night Drive (Act II)", "Night Drive - The Return", "Night Drives", "(Drive)", "🌊"])
def test_other_songs(title):
    assert r.song(title) and r.song(title) != r.song("Night Drive")


@pytest.mark.parametrize(
    ("text", "known"),
    [
        ("2024-05-17", "2024-05-17"), ("2024-05", "2024-05"), ("2024", "2024"), ("2024-??-17", "2024"), ("2023-00-00", "2023"),
        ("2024-02-30", "2024-02"), ("????-05-17", None), ("0000", None), ("", None), (None, None),
    ],
)  # fmt: skip
def test_dates_keep_what_is_known(text, known):
    assert r.known_date(text) == known


def test_isrc_year():
    assert r.isrc_year("USS1Z2400001") == 2024
    assert r.isrc_year("GBAYE6900001") == 1969
    assert r.isrc_year("not a code") is None


def test_recordings_from_before_the_generators():
    assert rec("a", "2022-12-31").older and rec("a", "2019").older
    assert not rec("a", "2023-01-01").older
    assert not rec("a", None).older


def test_a_date_that_every_isrc_contradicts_does_not_count():
    assert rec("a", "2019-01-01", 180, "USS1Z2400001").date_disputed
    assert not rec("a", "2019-01-01", 180, "USS1Z2400001").older
    assert rec("a", "2019-01-01", 180, "USS1Z1900001", "USS1Z2400001").older


def test_merging_keeps_the_earliest_date_and_every_isrc():
    merged = r.merge(
        [
            rec("Same (feat. X)", "2024-05-17", 180.4, "USS1Z2400001"),
            rec("same", "2024-03-01", 179, "USS1Z2400002"),
            rec("Same", "2021-01-01", 240),  # another version
            rec("First", "2020-01-01"),
        ]
    )
    assert [(x.title, x.released) for x in merged] == [("First", "2020-01-01"), ("Same", "2021-01-01"), ("Same (feat. X)", "2024-03-01")]
    assert merged[-1].isrcs == ["USS1Z2400001", "USS1Z2400002"]


@pytest.mark.parametrize(("dates", "kept"), [(("2025-03-01", "2025"), "2025-03-01"), (("2025", "2025-03"), "2025-03"), (("2024", "2025-03-01"), "2024"), ((None, "2024"), "2024")])
def test_a_bare_year_does_not_replace_a_full_date(dates, kept):
    for order in (dates, dates[::-1]):
        assert r.merge([rec("a", d) for d in order])[0].released == kept


def test_a_record_does_not_bring_back_somebody_elses_page():
    """Apple page 222 was taken for this artist's until MusicBrainz was corrected."""
    artist = r.Artist(recordings=[r.Recording("Mine", pages=["apple 111"])])
    artist.add(r.Page("apple", "111"))
    theirs = [r.Recording("Theirs", pages=["apple 222"]), r.Recording("Theirs and Checked", pages=["apple 222"], copies=["evidence"])]
    artist.remember([r.Recording("Taken Down", pages=["apple 111", "apple 222"]), *theirs])
    assert titles(artist) == ["Mine", "Taken Down"]
    assert artist.notes == ["Taken out of the record, because the page that lists them is not this artist's: Theirs and Checked"]


def test_what_the_pages_say_now_counts_more_than_a_record():
    now = [rec("Backdated", "2024-05-17")]
    (merged, gone) = sorted(r.merge(now, [rec("Backdated", "2015-01-01"), rec("Taken Down", "2024-02-01")]), key=lambda x: x.title)
    assert (merged.released, gone.released) == ("2024-05-17", "2024-02-01")


@pytest.mark.parametrize(
    ("title", "seconds", "isrc", "found"),
    [
        ("night drive", 181, None, "Night Drive"),
        ("02 - Some Name - Night Drive", 181, None, "Night Drive"),
        ("Night Drive (Remastered)", 300, None, "Night Drive (Remastered)"),
        ("Night Drive", 300, None, "Night Drive (Remastered)"),
        ("Chapter I", 120, None, "Chapter I"),
        ("Chapter II", 120, None, None),  # not "Chapter I" and more
        ("Some Name - Chapter I (Official Audio)", 121, None, "Chapter I"),
        ("something else", 100, "USS1Z2400001", "Night Drive"),
        ("Night Drive", 200, None, None),  # another length
        ("Night Drive", None, None, None),  # a file that cannot be read
        ("Go", 180, None, None),  # too short to look for inside other titles
        ("Unknown", 180, None, None),
    ],
)
def test_files_are_matched_by_isrc_or_by_title_and_length(title, seconds, isrc, found):
    known = [rec("Night Drive", "2024-01-01", 180, "USS1Z2400001"), rec("Night Drive (Remastered)", "2024-01-01", 300), rec("Gone", "2024-01-01", 180), rec("Chapter I", "2024-01-01", 120)]
    match = r.find(known, title, seconds, isrc)
    assert (match and match.title) == found


def test_the_sample_is_the_same_for_everyone():
    new, old = [rec(f"New {i}") for i in range(40)], [rec(f"Old {i}", "2015-01-01") for i in range(40)]
    sample = r.Artist(recordings=[*new, *old]).sample()
    assert len(sample) == r.SAMPLE
    assert not any(x.older for x in sample)
    assert sample == r.Artist(recordings=[*old, *reversed(new)]).sample()


def test_the_sample_has_one_recording_of_a_song():
    versions = [rec(f"New {i}{version}") for i in range(4) for version in ("", " (Slowed)", " (Radio Edit)")]
    sample = r.Artist(recordings=versions).sample()
    assert sorted(r.song(x.title) for x in sample) == ["new0", "new1", "new2", "new3"]
    assert len({x.title for x in sample if "(" in x.title}) >= 1, "any version can be the one"


# ---------- links -> artist ----------


def test_a_spotify_link_leads_to_the_other_pages_and_the_recordings(internet):
    internet.artist(MB, "Some Name", (SPOTIFY, APPLE))
    internet.album("111", "Some Name", ["One", "Two"])
    internet.recordings[MB] = [
        {"title": "One", "first-release-date": "2024-02-01", "length": 181_000, "isrcs": ["USS1Z2400001"]},
        {"title": "Bootleg", "first-release-date": "", "length": 181_000},
        {"title": "Three", "first-release-date": "2024-??-17", "length": 181_000},
    ]
    artist = r.resolve([SPOTIFY])
    assert artist.name == "Some Name"
    assert artist.ids == {"spotify": "0TestArtist00000000001", "apple": "111", "musicbrainz": MB}
    assert (artist.store, artist.links) == ("gb", [SPOTIFY])
    assert [(x.title, x.released, x.isrcs) for x in artist.recordings] == [("Three", "2024", []), ("One", "2024-02-01", ["USS1Z2400001"]), ("Two", "2024-05-17", [])]
    assert artist.recordings[1].pages == ["apple 111", f"musicbrainz {MB}"]
    assert not any((artist.notes, artist.others, artist.unavailable, artist.missing))


def test_the_current_page_comes_before_an_earlier_one(internet):
    internet.artist(MB, "Some Name", (OTHER_SPOTIFY, SPOTIFY, APPLE))
    internet.entries[MB]["relations"][0]["ended"] = True
    internet.album("111", "Some Name", ["One"])
    assert r.resolve([APPLE]).ids["spotify"] == "0TestArtist00000000001"
    assert not r.resolve([OTHER_SPOTIFY]).notes, "the earlier one is the artist's as well"


def test_a_handle_in_another_script(internet):
    internet.artist(MB, "Some Name", ("https://www.youtube.com/@\u0928\u093e\u092e",))
    assert r.resolve(["https://www.youtube.com/@%E0%A4%A8%E0%A4%BE%E0%A4%AE"]).name == "Some Name"


def test_songs_that_only_feature_the_artist_are_left_out(internet):
    internet.album("111", "Some Name", ["Mine"])
    internet.songs["111"][1].append({**internet.songs["111"][1][0], "trackName": "Not Mine", "artistId": 999})
    assert titles(r.resolve([APPLE])) == ["Mine"]


def test_an_artist_whom_apple_does_not_know(internet):
    artist = r.resolve([APPLE])
    assert artist.recordings == []
    assert "no artist 111" in artist.notes[0]


def test_lists_that_are_cut_off_say_so(internet):
    internet.artist(MB, "Some Name", (SPOTIFY, APPLE))
    internet.album("111", "Some Name", [f"New {i}" for i in range(260)])
    internet.recordings[MB] = [{"title": f"Old {i}", "first-release-date": "2004", "length": 180_000} for i in range(140)]
    artist = r.resolve([SPOTIFY])
    assert len(artist.recordings) == 300
    assert artist.missing == ["only 100 of the 140 recordings in MusicBrainz were read", "Apple gives out 200 songs at most"]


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
    assert artist.links == [f"https://musicbrainz.org/artist/{MB}"]
    assert titles(artist) == ["One"]
    assert len(artist.others) == 1 and "producer" in artist.others[0]
    assert not artist.notes, "the submitter did nothing wrong"


def test_a_shared_apple_page_is_not_read(internet):
    internet.artist(MB, "Some Name", (SPOTIFY, APPLE))
    internet.artist(OTHER_MB, "Some Name", (APPLE,), "producer")
    internet.album("111", "Some Name", ["Somebody's"])
    internet.recordings[MB] = [{"title": "Mine", "first-release-date": "2004", "length": 180_000}]
    for links in ([SPOTIFY], [SPOTIFY, APPLE]):
        artist = r.resolve(links)
        assert titles(artist) == ["Mine"]
        assert artist.others


def test_links_to_different_artists_are_refused(internet):
    internet.artist(MB, "Some Name", (SPOTIFY,))
    internet.artist(OTHER_MB, "Other Name", (APPLE,))
    for links in ([SPOTIFY, APPLE], [f"https://musicbrainz.org/artist/{MB}", APPLE]):
        with pytest.raises(r.LinkError, match=r"different artists.*Other Name"):
            r.resolve(links)
    with pytest.raises(r.LinkError, match="two different spotify pages"):
        r.resolve([SPOTIFY, OTHER_SPOTIFY])
    handle = "https://www.youtube.com/@some.name"
    assert r.resolve([handle, handle.upper().replace("HTTPS://WWW.YOUTUBE.COM", "https://www.youtube.com")]).links == [handle], "a handle in capitals is the same"
    with pytest.raises(r.LinkError, match="MusicBrainz has no artist 33333333"):
        r.resolve(["https://musicbrainz.org/artist/33333333-3333-4333-8333-333333333333"])


def test_a_musicbrainz_entry_that_was_merged_into_another(internet):
    internet.artist(MB, "Some Name", (SPOTIFY,))
    internet.entries[OTHER_MB] = internet.entries[MB]  # the earlier ID leads to the entry with the new one
    artist = r.resolve([f"https://musicbrainz.org/artist/{OTHER_MB}"])
    assert artist.ids == {"musicbrainz": MB, "spotify": "0TestArtist00000000001"}
    assert not artist.notes


# ---------- which links belong together ----------


def test_a_link_that_nothing_ties_to_the_artist_is_not_used(internet):
    """Somebody pairs a performer's Spotify page with a generated act of the same name on Apple Music, or the other way round."""
    internet.artist(MB, "Some Name", (SPOTIFY,), shows=3)
    internet.recordings[MB] = [{"title": f"Old {i}", "first-release-date": "2004", "length": 180_000} for i in range(6)]
    internet.album("111", "Some Name", ["Old 1", "Old 2", *(f"New {i}" for i in range(6))])
    for links in ([SPOTIFY, APPLE], [APPLE, f"https://musicbrainz.org/artist/{MB}"]):
        artist = r.resolve(links)
        assert titles(artist) == [f"Old {i}" for i in range(6)]
        assert "apple" not in artist.ids and APPLE not in artist.links
        (note,) = artist.notes
        assert note.startswith(f"No source shows that {APPLE} belongs to this artist, so it was not used")


def test_recordings_in_common_tie_an_apple_page_to_the_artist(internet):
    internet.artist(MB, "Some Name", (SPOTIFY,))
    internet.recordings[MB] = [{"title": f"New {i}", "first-release-date": "2024", "length": 181_000} for i in range(3)]
    internet.album("111", "Some Name", [f"New {i}" for i in range(9)])
    artist = r.resolve([SPOTIFY, APPLE])
    assert artist.ids["apple"] == "111" and len(artist.recordings) == 9
    assert artist.links == [SPOTIFY, APPLE] and not artist.notes

    internet.recordings[MB][0]["length"] = 240_000  # the same title, but another recording
    assert "apple" not in r.resolve([SPOTIFY, APPLE]).ids


def test_without_any_tie_the_apple_page_is_the_one_investigated(internet):
    internet.album("111", "Some Name", ["One"])
    youtube = "https://www.youtube.com/@some.name"
    artist = r.resolve([youtube, SPOTIFY, APPLE])
    assert (artist.ids, artist.links, titles(artist)) == ({"apple": "111"}, [APPLE], ["One"])
    assert len(artist.notes) == 2
    assert r.resolve([youtube, SPOTIFY]).ids == {"spotify": "0TestArtist00000000001"}, "a channel can be a label's"


def test_loved_music_can_tie_a_spotify_page_to_the_artist(internet):
    internet.album("111", "Some Name", ["One", "Two"])
    track = {"title": "ONE", "isrc": "USS1Z2400001", "releaseDate": "2025"}
    entry = {"name": "Some Name", "spotify": {"artistId": "0TestArtist00000000001"}, "verifiedAt": "2026-10-01T08:00:00Z", "tracks": [track]}
    internet.loved_music = [entry]
    artist = r.resolve([SPOTIFY, APPLE])
    assert artist.ids == {"apple": "111", "spotify": "0TestArtist00000000001"} and artist.links == [SPOTIFY, APPLE]
    assert [x.source for x in artist.listings] == ["loved.music"]
    for change in ({"name": "Other Name"}, {"tracks": [{**track, "title": "Three"}]}):
        internet.loved_music = [{**entry, **change}]
        artist = r.resolve([SPOTIFY, APPLE])
        assert artist.ids == {"apple": "111"} and not artist.listings


def test_links_from_a_record_are_trusted(internet):
    """A person who has compared the pages can add a link there."""
    internet.album("111", "Some Name", ["One"])
    artist = r.resolve([SPOTIFY], known=[APPLE, SPOTIFY])
    assert artist.ids == {"apple": "111", "spotify": "0TestArtist00000000001"}
    assert not artist.notes


@pytest.mark.parametrize(
    ("ids", "same"),
    [
        ({"spotify": "S1"}, True),
        ({"spotify": "S1", "apple": "999"}, True),  # one of the two has a wrong Apple page
        ({"apple": "111"}, True),
        ({"apple": "111", "youtube": "UC-a-channel"}, True),  # the ID and the handle of a channel cannot be compared
        ({"apple": "111", "spotify": "S2"}, False),  # two artists on one Apple page
        ({"youtube": "@label", "spotify": "S2"}, False),
        ({"youtube": "@Label"}, True),  # capitals make no difference in a handle
        ({"apple": "999"}, False),
        ({"deezer": "5"}, False),
        ({}, False),
    ],
)
def test_what_belongs_to_an_artist(ids, same):
    artist = r.Artist()
    for page in (r.Page("spotify", "S1"), r.Page("apple", "111"), r.Page("youtube", "@label")):
        artist.add(page)
    assert artist.matches(ids) == same


def test_an_entry_that_mentions_ai_gets_a_note(internet):
    internet.artist(MB, "Some Name", (SPOTIFY,), "AI generated artist")
    assert r.resolve([SPOTIFY]).notes == ['MusicBrainz describes this artist as "AI generated artist"']


def test_a_source_that_does_not_answer_is_named(internet):
    internet.album("111", "Some Name", ["One"])
    internet.down = {"musicbrainz.org"}
    artist = r.resolve([APPLE, SPOTIFY])
    assert list(artist.unavailable) == ["MusicBrainz"]
    assert titles(artist) == ["One"]
    assert not artist.notes, "nobody can say yet whether the links belong together"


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
