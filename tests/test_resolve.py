"""From links to an artist and a list of recordings."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from investigator import resolve as r
from investigator import web
from investigator.pages import LinkError, parse
from investigator.recordings import Recording, song
from investigator.statements import Statement

SPOTIFY = "https://open.spotify.com/artist/0TestArtist00000000001"
OTHER_SPOTIFY = "https://open.spotify.com/artist/0TestArtist00000000002"
APPLE, OTHER_APPLE = "https://music.apple.com/gb/artist/111", "https://music.apple.com/us/artist/222"
YOUTUBE, DEEZER = "https://www.youtube.com/channel/UC0123456789abcdefghijkl", "https://www.deezer.com/artist/5"
MB, OTHER_MB = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"
ENTRY, OTHER_ENTRY = (f"https://musicbrainz.org/artist/{mbid}" for mbid in (MB, OTHER_MB))


def rec(title: str, released: str | None = "2024-05-17", seconds: float | None = 180, **more) -> Recording:
    return Recording(title, released, seconds, **more)


def titles(artist: r.Artist) -> list[str]:
    return [x.title for x in artist.recordings]


def pages(artist: r.Artist) -> dict[str, str]:
    return {page.link: because for page, because in artist.pages.items()}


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
    assert pages(artist) == {SPOTIFY: "given", ENTRY: "MusicBrainz", APPLE: "MusicBrainz"}
    assert [(x.title, x.released, x.isrcs) for x in artist.recordings] == [("Three", "2024", []), ("One", "2024-02-01", ["USS1Z2400001"]), ("Two", "2024-05-17", [])]
    assert artist.recordings[1].pages == [parse(APPLE), parse(ENTRY)]
    assert not any((artist.notes, artist.others, artist.unavailable, artist.missing))


@pytest.mark.parametrize(
    ("given", "in_musicbrainz"),
    [
        ("https://www.youtube.com/@%E0%A4%A8%E0%A4%BE%E0%A4%AE", "https://www.youtube.com/@\u0928\u093e\u092e"),
        ("https://www.youtube.com/@Some.Name", "https://www.youtube.com/@Some.Name"),
        ("https://www.youtube.com/@Some.Name", "https://www.youtube.com/@some.name"),
        ("https://www.youtube.com/@some.name", "https://music.youtube.com/@some.name"),
        ("https://music.apple.com/us/artist/some-name/111", "https://itunes.apple.com/us/artist/id111"),
        ("https://music.apple.com/us/artist/111", "https://itunes.apple.com/artist/id111"),
        ("https://music.apple.com/us/artist/111", "https://music.apple.com/my/artist/111"),
        ("https://music.apple.com/hr/artist/111", "https://music.apple.com/hr/artist/111"),
    ],
)
def test_the_forms_of_an_address(internet, given, in_musicbrainz):
    internet.artist(MB, "Some Name", (in_musicbrainz,))
    internet.album("111", "Some Name", ["One"])
    assert r.resolve([given]).entry["id"] == MB


def test_nothing_is_asked_for_twice(internet):
    internet.artist(MB, "Some Name", (SPOTIFY, APPLE, OTHER_APPLE, YOUTUBE))
    internet.album("111", "Some Name", ["One"])
    for links in ([SPOTIFY], [APPLE, ENTRY]):
        internet.asked.clear()
        r.resolve(links)
        assert len(internet.asked) == len(set(internet.asked)) > 5


def test_every_page_of_the_artist_is_read(internet):
    """Apple has some artists twice, and what one page lacks can be what protects them."""
    internet.artist(MB, "Some Name", (SPOTIFY, APPLE, OTHER_APPLE))
    internet.album("111", "Some Name", ["New"])
    internet.album("222", "Some Name", ["Old"], released="2004-05-17")
    for link in (SPOTIFY, APPLE, OTHER_APPLE, ENTRY):
        assert titles(r.resolve([link])) == ["Old", "New"]


def test_only_the_artists_own_songs_count(internet):
    internet.artist(MB, "Some Name", (APPLE,))
    internet.album("111", "Some Name", ["Mine"])
    internet.songs["111"][1].append({**internet.songs["111"][1][0], "trackName": "Not Mine", "artistId": 999})
    credit = [{"artist": {"id": OTHER_MB}}, {"artist": {"id": MB}}]
    internet.recordings[MB] = [
        {"title": "Ours", "first-release-date": "2004", "length": 180_000, "artist-credit": credit[::-1]},
        {"title": "Not Mine Either", "first-release-date": "2004", "length": 180_000, "artist-credit": credit},
    ]
    assert titles(r.resolve([APPLE])) == ["Ours", "Mine"]


def test_songs_that_are_not_out_yet_are_left_out(internet):
    today = datetime.now(UTC).date()
    internet.artist(MB, "Some Name", (APPLE,))
    internet.album("111", "Some Name", ["Out Today"], released=today.isoformat())
    internet.album("111", "Some Name", ["Not Yet"], released=(today + timedelta(days=9)).isoformat())
    internet.album("111", "Some Name", ["Announced"])
    del internet.songs["111"][1][-1]["releaseDate"]
    internet.recordings[MB] = [{"title": "Next Year", "first-release-date": str(today.year + 1), "length": 180_000}]
    assert titles(r.resolve([APPLE])) == ["Out Today"]


@pytest.mark.parametrize(
    ("page", "album", "counts"),
    [
        ("1900000000", 1_900_000_001, False),  # the page and the album are from 2026
        ("1900000000", 1_500_000_000, True),  # the album was there before, on another page
        ("1671000000", 1_671_000_000, False),  # both are from February 2023
        ("1660000000", 1_660_000_000, True),  # and these from December 2022
        ("111", 1_900_000_001, True),  # human artists move old albums to another distributor
        ("1900000000", None, True),
    ],
)
def test_an_old_date_for_what_apple_got_only_now(internet, page, album, counts):
    """Whoever delivers a song can give it any date. Apple's numbers tell when it was delivered."""
    internet.album(page, "Some Name", ["Old"], released="2015-05-17", number=album)
    internet.album(page, "Some Name", ["New"], number=1_900_000_002)
    artist = r.resolve([f"https://music.apple.com/us/artist/{page}"])
    assert [(x.title, x.released, x.older, x.date_disputed) for x in artist.recordings] == [("Old", "2015-05-17", counts, not counts), ("New", "2024-05-17", False, False)]


def test_musicbrainz_can_confirm_an_old_date(internet):
    page = "https://music.apple.com/us/artist/1900000000"
    internet.artist(MB, "Some Name", (page,))
    internet.album("1900000000", "Some Name", ["On CD", "Never Seen Before"], released="1995-05-17", number=1_900_000_001)
    internet.recordings[MB] = [{"title": "On CD", "first-release-date": "1995", "length": 180_000}]
    assert [(x.title, x.older) for x in r.resolve([page]).recordings] == [("Never Seen Before", False), ("On CD", True)]


def test_lists_that_can_be_incomplete_say_so(internet):
    internet.artist(MB, "Some Name", (SPOTIFY, APPLE))
    internet.album("111", "Some Name", [f"New {i}" for i in range(260)])
    internet.recordings[MB] = [{"title": f"Old {i}", "first-release-date": "2004", "length": 180_000} for i in range(140)]
    artist = r.resolve([SPOTIFY])
    assert len(artist.recordings) == 300
    assert artist.missing == ["Apple gives out 200 songs at most", "only 100 of the 140 recordings in MusicBrainz were read"]
    internet.recordings[MB] = internet.recordings[MB][:100]
    assert r.resolve([SPOTIFY]).missing == ["Apple gives out 200 songs at most"]
    assert r.resolve([OTHER_SPOTIFY]).missing == ["no page on Apple Music is known to be this artist's"]
    assert r.resolve([OTHER_APPLE]).missing == ["Apple has no artist 222 in its us store"]
    assert r.resolve([OTHER_APPLE.replace("/us/", "/jp/")]).missing == ["Apple has no artist 222 in its us or jp store"]


def test_the_store_in_the_link_does_not_choose_the_sample(internet):
    """Of an artist with more songs than Apple gives out, every store gives out others."""
    internet.album("222", "Some Name", [f"New {i}" for i in range(250)], only_in="us")
    internet.album("222", "Some Name", [f"Other {i}" for i in range(250)], only_in="jp")
    american, japanese = (r.resolve([OTHER_APPLE.replace("/us/", f"/{store}/")]) for store in ("us", "jp"))
    assert (len(american.recordings), len(japanese.recordings)) == (200, 400)
    assert [versions[0].title for versions in american.sample()] == [versions[0].title for versions in japanese.sample()]


def test_songs_that_only_the_store_in_the_link_has(internet):
    """They can be the older ones that protect a performer."""
    internet.album("222", "Some Name", ["New"])
    internet.album("222", "Some Name", [f"Old {i}" for i in range(6)], released="2004-05-17", only_in="jp")
    internet.album("222", "Some Name", [f"New {i}" for i in range(6)], only_in="jp")
    assert titles(r.resolve([OTHER_APPLE])) == ["New"]
    artist = r.resolve([OTHER_APPLE.replace("/us/", "/jp/")])
    assert len(artist.recordings) == 13 and sum(x.older for x in artist.recordings) == 6
    assert artist.sample()[0][0].title == "New" and len(artist.sample()) == 7


def test_the_name_in_the_store_that_everyone_gets(internet):
    """Others can have it in another script."""
    internet.album("222", "Some Name", ["One"])
    row = {"wrapperType": "artist", "artistId": 222, "artistName": "\u306a\u307e\u3048"}
    internet.instead = {"country=jp": (200, json.dumps({"results": [row]}))}
    assert r.resolve([OTHER_APPLE.replace("/us/", "/jp/")]).name == "Some Name"


def test_a_page_shared_by_two_artists_needs_a_choice(internet):
    """The same name on one page. Judging the page would judge one artist by the other's recordings."""
    internet.artist(MB, "Some Name", (SPOTIFY, APPLE), "rock band, 2002-2006")
    internet.artist(OTHER_MB, "Some Name", (SPOTIFY,), "producer")
    internet.album("111", "Some Name", ["One"])

    with pytest.raises(LinkError, match="several artists share this page") as e:
        r.resolve([SPOTIFY])
    assert "rock band, 2002-2006" in str(e.value) and OTHER_ENTRY in str(e.value)

    artist = r.resolve([SPOTIFY, ENTRY])
    assert artist.ids == {"musicbrainz": MB, "apple": "111"}, "the shared page identifies nobody"
    assert titles(artist) == ["One"]
    assert len(artist.others) == 1 and "producer" in artist.others[0]
    assert not artist.notes, "the submitter did nothing wrong"


def test_links_that_are_all_shared_can_still_lead_to_one_artist(internet):
    internet.artist(MB, "Some Name", (SPOTIFY, YOUTUBE, APPLE))
    internet.artist(OTHER_MB, "Some Name", (SPOTIFY,), "producer")
    internet.artist("33333333-3333-4333-8333-333333333333", "Other Name", (YOUTUBE,))
    internet.album("111", "Some Name", ["One"])
    artist = r.resolve([SPOTIFY, YOUTUBE])
    assert pages(artist) == {ENTRY: "MusicBrainz", APPLE: "MusicBrainz"} and titles(artist) == ["One"]


def test_a_shared_apple_page_is_not_read(internet):
    internet.artist(MB, "Some Name", (SPOTIFY, APPLE))
    internet.artist(OTHER_MB, "Some Name", (APPLE,), "producer")
    internet.album("111", "Some Name", ["Somebody's"])
    internet.recordings[MB] = [{"title": "Mine", "first-release-date": "2004", "length": 180_000}]
    for links in ([SPOTIFY], [SPOTIFY, APPLE]):
        artist = r.resolve(links)
        assert titles(artist) == ["Mine"]
        assert artist.others


def test_the_artists_of_a_label_can_share_a_channel(internet):
    internet.artist(MB, "Some Name", (SPOTIFY, APPLE, YOUTUBE))
    internet.artist(OTHER_MB, "Other Name", (YOUTUBE,))
    internet.album("111", "Some Name", ["One"])
    artist = r.resolve([SPOTIFY, YOUTUBE])
    assert artist.ids == {"spotify": "0TestArtist00000000001", "musicbrainz": MB, "apple": "111"}
    assert not artist.others, "that makes the page with the songs nobody else's"

    internet.album("222", "New Act", ["Two"])  # an act of the same label that MusicBrainz does not know
    artist = r.resolve([YOUTUBE, OTHER_APPLE])
    assert (artist.name, artist.ids) == ("New Act", {"apple": "222"})
    (note,) = artist.notes
    assert note.startswith(f"{YOUTUBE} was not used, because MusicBrainz has it as a page of Some Name") and "Other Name" in note


def test_only_the_artists_own_entry_is_tied_to_them(internet):
    """Two entries have the page, and both are looked at to find the right one."""
    internet.artist(MB, "Some Name", (YOUTUBE,))
    internet.artist(OTHER_MB, "Other Name", (YOUTUBE,))
    internet.album("111", "Some Name", ["One"])
    artist = r.resolve([APPLE, YOUTUBE], same_artist=True)
    assert artist.entry["id"] == MB and OTHER_ENTRY not in str(artist.ties) and not artist.notes


def test_a_label_with_many_artists(internet):
    """MusicBrainz has them all on one channel. It takes a second to look at each, so only those with the right name are."""
    for number in range(40):
        internet.artist(f"{number:08d}-1111-4111-8111-111111111111", "Some Name" if number == 25 else f"Artist {number}", (YOUTUBE,))
    with pytest.raises(LinkError, match=r"several artists share this page.*Artist 0 .*; 30 more$"):
        r.resolve([YOUTUBE])
    internet.album("111", "Some Name", ["One"])
    assert r.resolve([APPLE, YOUTUBE], same_artist=True).entry["id"] == "00000025-1111-4111-8111-111111111111"
    assert sum("/ws/2/artist/" in address for address in internet.asked) == 1


def test_links_to_different_artists_are_refused(internet):
    internet.artist(MB, "Some Name", (SPOTIFY,))
    internet.artist(OTHER_MB, "Other Name", (APPLE,))
    for links in ([SPOTIFY, APPLE], [ENTRY, APPLE], [ENTRY, OTHER_ENTRY]):
        with pytest.raises(LinkError, match=r"different artists.*Other Name"):
            r.resolve(links, same_artist=True)
    with pytest.raises(LinkError, match="MusicBrainz has no artist 33333333"):
        r.resolve(["https://musicbrainz.org/artist/33333333-3333-4333-8333-333333333333"])


def test_a_musicbrainz_entry_that_was_merged_into_another(internet):
    internet.artist(MB, "Some Name", (SPOTIFY,))
    earlier = "00000000-0000-4000-8000-000000000000"
    internet.entries[earlier] = internet.entries[MB]  # the earlier ID leads to the entry with the new one
    link = f"https://musicbrainz.org/artist/{earlier}"
    for links in ([link], [link, SPOTIFY], [link, ENTRY]):
        artist = r.resolve(links)
        assert artist.ids == {"musicbrainz": MB, "spotify": "0TestArtist00000000001"}
        assert parse(link) in artist.pages and not artist.notes


def test_the_order_of_the_links_makes_no_difference(internet):
    internet.artist(MB, "Some Name", (SPOTIFY, APPLE, YOUTUBE))
    internet.album("111", "Some Name", ["One"])
    one, other = r.resolve([SPOTIFY, APPLE, YOUTUBE]), r.resolve([YOUTUBE, APPLE, SPOTIFY, SPOTIFY])
    assert (list(one.pages.items()), titles(one)) == (list(other.pages.items()), titles(other))

    american, asked = APPLE.replace("/gb/", "/us/"), []
    for links in ([APPLE, american], [american, APPLE]):
        internet.asked.clear()
        r.resolve(links)
        asked.append(sorted(internet.asked))
    assert asked[0] == asked[1]


# ---------- which links belong together ----------


def test_links_that_nothing_ties_together_are_refused(internet):
    """Somebody pairs a performer's Spotify page with a generated act of the same name on Apple Music, or the other way round."""
    internet.artist(MB, "Some Name", (SPOTIFY,), shows=3)
    internet.recordings[MB] = [{"title": f"Old {i}", "first-release-date": "2004", "length": 180_000} for i in range(6)]
    internet.album("111", "Some Name", ["Old 1", "Old 2", *(f"New {i}" for i in range(6))])
    for links in ([SPOTIFY, APPLE], [APPLE, ENTRY], [SPOTIFY, DEEZER], [SPOTIFY, OTHER_SPOTIFY]):
        with pytest.raises(LinkError, match=r"nothing shows that .* belong to the same artist.*--same-artist"):
            r.resolve(links)
    assert titles(r.resolve([SPOTIFY])) == [f"Old {i}" for i in range(6)]
    assert r.resolve([APPLE]).entry is None


def test_a_person_can_say_that_they_do(internet):
    internet.artist(MB, "Some Name", (SPOTIFY,))
    internet.album("111", "Some Name", ["One"])
    artist = r.resolve([SPOTIFY, APPLE, DEEZER], same_artist=True)
    assert artist.ids == {"spotify": "0TestArtist00000000001", "apple": "111", "deezer": "5", "musicbrainz": MB}
    (tie,) = [tie for tie in artist.ties if tie.lasting]
    assert tie == (r.PERSON, [parse(SPOTIFY), parse(APPLE), parse(DEEZER)])
    for link in (SPOTIFY, APPLE, DEEZER):
        assert r.resolve([link], known=[tie]).ids == artist.ids, "and it counts later as well"
    assert len(r.resolve([SPOTIFY, APPLE, DEEZER], known=[tie], same_artist=True).ties) == len(artist.ties)


def test_a_page_that_a_person_added_leads_to_the_entry(internet):
    """Under another name than the one on Apple Music, as if its own link had been given."""
    internet.artist(MB, "Some Name and the Others", (DEEZER,))
    internet.album("111", "Some Name", ["One"])
    artist = r.resolve([APPLE], known=[r.Tie(r.PERSON, [parse(DEEZER), parse(APPLE)])])
    assert artist.ids == {"deezer": "5", "apple": "111", "musicbrainz": MB}


def test_what_a_person_said_ends_where_musicbrainz_knows_better(internet):
    internet.artist(MB, "Some Name", (SPOTIFY,))
    internet.artist(OTHER_MB, "Other Name", (APPLE,))
    internet.album("111", "Other Name", ["Theirs"])
    artist = r.resolve([SPOTIFY], known=[r.Tie(r.PERSON, [parse(SPOTIFY), parse(APPLE)])])
    assert artist.ids == {"spotify": "0TestArtist00000000001", "musicbrainz": MB} and not artist.recordings
    assert artist.notes == [f"{APPLE} was not used, because MusicBrainz has it as a page of Other Name {OTHER_ENTRY}"]
    assert not artist.others


def test_recordings_in_common_tie_two_pages(internet):
    internet.artist(MB, "Some Name", (SPOTIFY,))
    internet.recordings[MB] = [{"title": f"New {i}", "first-release-date": "2024", "length": 181_000} for i in range(3)]
    internet.album("111", "Some Name", [f"New {i}" for i in range(9)])
    internet.album("222", "Some Name", [f"New {i}" for i in range(5, 9)])
    artist = r.resolve([SPOTIFY, APPLE])
    assert artist.ids["apple"] == "111" and len(artist.recordings) == 9
    assert pages(r.resolve([APPLE, OTHER_APPLE, ENTRY])) == {APPLE: "given", OTHER_APPLE: "given", ENTRY: "given", SPOTIFY: "MusicBrainz"}

    internet.recordings[MB][0]["length"] = 240_000  # the same title, but another recording
    with pytest.raises(LinkError, match="nothing shows"):
        r.resolve([SPOTIFY, APPLE])


def test_songs_tie_nothing_that_a_source_ties_already(internet):
    """A record would keep that tie, even if MusicBrainz corrects its own."""
    internet.artist(MB, "Some Name", (SPOTIFY, APPLE))
    internet.album("111", "Some Name", [f"New {i}" for i in range(3)])
    internet.recordings[MB] = [{"title": f"New {i}", "first-release-date": "2024", "length": 180_000} for i in range(3)]
    track = {"title": "New 1", "releaseDate": "2024-05-17"}
    internet.loved_music = [{"name": "Some Name", "spotify": {"artistId": SPOTIFY[-22:]}, "verifiedAt": "2026-10-01T08:00:00Z", "tracks": [track]}]
    artist = r.resolve([SPOTIFY])
    assert [tie.because for tie in artist.ties] == ["MusicBrainz"] and len(artist.listings) == 1


def test_songs_do_not_make_one_artist_of_two_spotify_pages(internet):
    """Apple puts artists with the same name on one page. This one has the songs of a singer and of an act on the list."""
    internet.artist(MB, "Some Name", (OTHER_SPOTIFY, APPLE), "singer")
    internet.album("111", "Some Name", [f"Sung {i}" for i in range(3)], released="2021-05-17")
    internet.album("111", "Some Name", [f"New {i}" for i in range(3)])
    internet.album("222", "Some Name", [f"New {i}" for i in range(3)])
    track = {"title": "New 1", "releaseDate": "2024-05-17"}
    internet.loved_music = [{"name": "Some Name", "spotify": {"artistId": SPOTIFY[-22:]}, "verifiedAt": "2026-10-01T08:00:00Z", "tracks": [track]}]
    compared = [r.Tie(r.PERSON, [parse(SPOTIFY), parse(OTHER_APPLE)])]
    for links, known in (([SPOTIFY, OTHER_SPOTIFY], []), ([SPOTIFY, APPLE], []), ([SPOTIFY, ENTRY], []), ([OTHER_APPLE, APPLE], compared)):
        with pytest.raises(LinkError, match=f"nothing shows that {SPOTIFY} and {OTHER_SPOTIFY} belong to the same artist"):
            r.resolve(links, known)
        artist = r.resolve(links, known, same_artist=True)
        assert (len(artist.recordings), len(artist.listings), artist.entry["id"]) == (6, 1, MB), "a person can compare them"
    assert not r.resolve([APPLE]).listings and not r.resolve([SPOTIFY]).entry


def test_an_artist_can_have_two_spotify_pages(internet):
    internet.artist(MB, "Some Name", (SPOTIFY, OTHER_SPOTIFY))
    for links in ([SPOTIFY], [SPOTIFY, OTHER_SPOTIFY], [ENTRY]):
        assert {SPOTIFY, OTHER_SPOTIFY} <= pages(r.resolve(links)).keys()


@pytest.mark.parametrize(
    ("track", "name", "tied"),
    [
        ({"releaseDate": "2024-05-17"}, "Some Name", True),
        ({"isrc": "USS1Z2400001"}, "Some Name", True),
        ({"isrc": "USS1Z2400001"}, "Some Name Band", True),
        ({"releaseDate": "2024-05-17"}, "Other Name", False),
        ({"releaseDate": "2024-05-18"}, "Some Name", False),
        ({"releaseDate": "2024"}, "Some Name", False),  # many songs have the same title
        ({"title": "Three", "releaseDate": "2024-05-17"}, "Some Name", False),
        ({}, "Some Name", False),
    ],
)
def test_loved_music_can_tie_a_spotify_page_to_the_artist(internet, track, name, tied):
    internet.album("111", "Some Name", ["One", "Two"])
    internet.artist(MB, "Some Name Band", (APPLE,))
    internet.recordings[MB] = [{"title": "One", "first-release-date": "2024", "length": 180_000, "isrcs": ["USS1Z2400001"]}]
    entry = {"name": name, "spotify": {"artistId": "0TestArtist00000000001"}, "verifiedAt": "2026-10-01T08:00:00Z"}
    internet.loved_music = [{**entry, "tracks": [{"title": "ONE", "isrc": None, **track}]}]
    if tied:
        artist = r.resolve([SPOTIFY, APPLE])
        assert artist.ids == {"spotify": "0TestArtist00000000001", "apple": "111", "musicbrainz": MB}
        assert [x.source for x in artist.listings] == ["loved.music"]
    else:
        with pytest.raises(LinkError, match="nothing shows"):
            r.resolve([SPOTIFY, APPLE])


@pytest.mark.parametrize("old, new", [("111", "222"), ("222", "111")])
def test_the_ids_of_whoever_uses_the_name_of_an_earlier_artist(internet, old, new):
    """Not the earlier artist's entry in MusicBrainz, even if it has the new songs, nor what only this entry ties to them."""
    internet.artist(MB, "Some Name", (SPOTIFY, APPLE, OTHER_APPLE, DEEZER))
    internet.album(old, "Some Name", ["Old", "Older"], released="2004-05-17")
    internet.album(new, "Some Name", ["New"])
    internet.recordings[MB] = [{"title": "New", "first-release-date": "2024-05-17", "length": 180_000}]
    before, now = (f"https://music.apple.com/us/artist/{page}" for page in (old, new))
    for link in (SPOTIFY, ENTRY, before):
        assert r.resolve([link]).ids_since_the_silence == {"apple": new}, "whichever link was given"
    assert r.resolve([SPOTIFY]).ids == {"spotify": "0TestArtist00000000001", "apple": "111", "deezer": "5", "musicbrainz": MB}

    def compared(*pairs: tuple[str, str]) -> dict[str, str]:
        ties = [r.Tie(r.PERSON, [parse(link) for link in pair]) for pair in pairs]
        return r.resolve([SPOTIFY], known=ties).ids_since_the_silence

    assert compared((now, DEEZER)) == {"apple": new, "deezer": "5"}
    assert compared((now, ENTRY), (ENTRY, DEEZER)) == {"apple": new}
    assert compared((now, before)) == {"apple": new}, "the page with the new songs comes first"


def test_an_entry_that_mentions_ai_gets_a_note(internet):
    internet.artist(MB, "Some Name", (SPOTIFY,), "AI generated artist")
    assert r.resolve([SPOTIFY]).notes == ['MusicBrainz describes this artist as "AI generated artist"']


def test_answers_with_gaps(internet):
    internet.artist(MB, "Some Name", (APPLE,), about=None)
    internet.entries[MB]["relations"] += [{"target-type": "event", "type": "main performer", "event": {"id": "1", "life-span": when}} for when in (None, {})]
    internet.album("111", "Some Name", ["One", "Two", "Three"])
    _, two, three = internet.songs["111"][1]
    two |= {"trackName": None}
    three |= {"trackTimeMillis": None, "trackViewUrl": None, "collectionId": None}
    internet.recordings[MB] = [
        {"title": "Four", "first-release-date": "2004", "length": None, "isrcs": None},
        {"title": "Nobody's", "first-release-date": "2004", "artist-credit": []},
        {"title": "Without a Date", "first-release-date": None},
    ]
    artist = r.resolve([APPLE])
    assert [(x.title, x.seconds, x.link) for x in artist.recordings] == [("Four", None, None), ("One", 180, "https://music.apple.com/us/song/1"), ("Three", None, None)]
    assert not artist.notes and not artist.unavailable

    internet.songs["111"] = (None, [])
    assert "Apple has no artist 111 in its us or gb store" in r.resolve([APPLE]).missing


def test_the_number_of_an_album_leads_to_no_artist(internet):
    """Apple numbers both alike, and answers with the album and its songs."""
    row = {"artistId": 5, "artistName": "Some Name", "collectionId": 111, "releaseDate": "2024-05-17T12:00:00Z"}
    album = [{"wrapperType": "collection", **row}, {"wrapperType": "track", "trackName": "One", **row}]
    internet.instead = {"/lookup": (200, json.dumps({"results": album}))}
    artist = r.resolve([APPLE])
    assert artist.name is None and not artist.recordings and artist.missing == ["Apple has no artist 111 in its us or gb store"]


def test_an_artist_without_a_name_is_none(internet):
    internet.instead = {"/lookup": (200, json.dumps({"results": [{"wrapperType": "artist", "artistId": 111}]}))}
    artist = r.resolve([APPLE])
    assert not artist.names and artist.missing == ["Apple has no artist 111 in its us or gb store"]


def test_a_store_that_does_not_exist(internet):
    """Apple's site shows the American one then."""
    internet.album("111", "Some Name", ["One"])
    british = r.resolve([APPLE.replace("/gb/", "/uk/")])
    assert titles(british) == ["One"] and not british.unavailable
    internet.instead = {"country=us": (400, "{}")}
    assert "400" in r.resolve([APPLE]).unavailable["Apple Music"], "that one exists"


def test_an_entry_that_musicbrainz_does_not_give_out(internet):
    internet.artist(MB, "Some Name", (SPOTIFY,))
    internet.instead = {"/ws/2/artist/": (404, "{}")}
    assert MB in r.resolve([SPOTIFY]).unavailable["MusicBrainz"]
    internet.instead = {"/ws/2/artist/": (400, "{}")}  # the answer to an ID that cannot be one
    with pytest.raises(LinkError, match="MusicBrainz has no artist 00000000-0000-0000-0000-000000000000"):
        r.resolve(["https://musicbrainz.org/artist/00000000-0000-0000-0000-000000000000"])


def test_a_source_that_does_not_answer_is_named(internet):
    internet.album("111", "Some Name", ["One"])
    internet.down = {"musicbrainz.org"}
    artist = r.resolve([APPLE, SPOTIFY])
    assert list(artist.unavailable) == ["MusicBrainz"]
    assert titles(artist) == ["One"]
    assert not artist.notes, "nobody can say yet whether the links belong together"
    assert sum("musicbrainz" in address for address in internet.asked) == web.TRIES, "one call, because each can take a minute"


def test_a_source_that_failed_before_is_not_asked(internet):
    internet.artist(MB, "Some Name", (SPOTIFY, APPLE))
    failed = {source: "timed out" for source in ("MusicBrainz", "Apple Music", "loved.music", "Soul Over AI")}
    artist = r.resolve([SPOTIFY, APPLE], unavailable=failed)
    assert not internet.asked and artist.unavailable is failed and pages(artist) == {SPOTIFY: "given", APPLE: "given"}


def test_a_name_gives_candidates(internet):
    internet.album("111", "Some Name", [])
    assert r.candidates("some name") == [{"name": "Some Name", "genre": "Pop", "link": "https://music.apple.com/us/artist/111"}]


# ---------- what a record adds ----------


def an_artist(*recordings: Recording) -> r.Artist:
    return r.Artist([parse(APPLE)], recordings=list(recordings))


def test_the_last_reading_of_a_quote_counts():
    """Whatever stands between its words. A quote can also have none."""
    artist, link = an_artist(), "https://band.example/bio"
    readings = [("yes", "Made with AI!"), ("yes", "\U0001f916"), ("partly", "made with  AI"), ("partly", "\U0001f3b5")]
    artist.heed(Statement(says, quote, link, "2026-12-23") for says, quote in readings)
    assert [(x.says, x.quote) for x in artist.statements] == [("partly", "made with  AI"), ("yes", "\U0001f916"), ("partly", "\U0001f3b5")]


def test_what_is_no_longer_in_the_lists_is_remembered():
    apple = parse(APPLE)
    artist = an_artist(rec("Still There", pages=[apple]))
    artist.remember([rec("Still There", pages=[apple], copies=["evidence"]), rec("Taken Down", "2025-01-01", pages=[apple])])
    assert [(x.title, x.absent, x.copies) for x in artist.recordings] == [("Still There", False, ["evidence"]), ("Taken Down", True, [])]
    assert not artist.notes


def test_a_record_does_not_bring_back_somebody_elses_page():
    """Apple page 222 was taken for this artist's until MusicBrainz was corrected."""
    apple, other = parse(APPLE), parse(OTHER_APPLE)
    theirs = [rec("Theirs", pages=[other]), rec("Theirs and Checked", pages=[other], copies=["evidence"])]
    artist = an_artist(rec("Mine", pages=[apple]))
    artist.remember([rec("Ours", pages=[apple, other]), *theirs])
    assert [(x.title, x.pages) for x in artist.recordings] == [("Mine", [apple]), ("Ours", [apple])]
    assert artist.notes == [f"Taken out of the record: 2 from {OTHER_APPLE}, which nothing ties to this artist any more. Checked before: Theirs and Checked"]

    artist = an_artist(rec("Mine", pages=[apple]))
    artist.unavailable = {"MusicBrainz": "timed out"}
    artist.remember(theirs)
    assert len(artist.recordings) == 3 and not artist.notes, "nobody can say yet whose page that is"


def test_evidence_moves_with_the_song_to_a_new_page():
    """Apple gives an artist another ID, and MusicBrainz follows."""
    artist = an_artist(rec("Same Song", pages=[parse(APPLE)]))
    artist.remember([rec("Same Song", pages=[parse(OTHER_APPLE)], copies=["evidence"])])
    assert [(x.pages, x.copies) for x in artist.recordings] == [([parse(APPLE)], ["evidence"])] and not artist.notes


def test_the_earliest_date_ever_seen_counts():
    """A performer's old songs are released again as new ones. Or an act gives new songs an old date for a while."""
    apple = parse(APPLE)
    artist = an_artist(rec("Released Again", "2024-05-17", pages=[apple]), rec("New", "2025-05-17", pages=[apple]))
    artist.remember([rec("Released Again", "2015-01-01", pages=[apple]), rec("New", "2025-01-01", pages=[apple])])
    assert [(x.title, x.released) for x in artist.recordings] == [("Released Again", "2015-01-01"), ("New", "2025-01-01")]
    assert artist.notes == ["Dated before 2023 in the record, but not on the pages now: Released Again. Find out which is right"]


# ---------- the sample ----------


def checked(marked: bool | None):
    return type("Copy", (), {"generated": marked})()


def sampled(*recordings: Recording) -> list[str]:
    """The titles to look for, in order."""
    return [versions[0].title for versions in r.Artist(recordings=list(recordings)).sample()]


def test_the_sample_is_the_same_for_everyone():
    new, old = [rec(f"New {i}") for i in range(40)], [rec(f"Old {i}", "2015-01-01") for i in range(40)]
    chosen = sampled(*new, *old)
    assert len(chosen) == r.SAMPLE and all(title.startswith("New") for title in chosen)
    assert chosen == sampled(*old, *reversed(new))
    assert chosen != sorted(chosen) and len({title[-1] for title in chosen}) > 5, "a random choice"


def test_a_new_version_moves_no_song_in_the_sample():
    new = [rec(f"New {i}") for i in range(40)]
    again = [rec(f"New {i}{version}", "2025-01-01") for i in range(0, 40, 3) for version in (" (Slowed)", " (Radio Edit)", " - Live")]
    assert sampled(*new) == sampled(*again, *new), "and the first release is the one to look for"


def test_a_new_version_of_an_old_song_is_not_in_the_sample():
    """A remaster can go through tools that leave a generator's traces, and says nothing about the new songs."""
    assert sampled(rec("Song", "2004-01-01"), rec("Song (2024 Remaster)"), rec("New")) == ["New"]


def test_only_songs_that_somebody_can_get_hold_of_are_in_the_sample():
    gone, was_checked = rec("Gone", absent=True), rec("Gone but Checked", absent=True, copies=[checked(False)])
    unreadable = rec("Gone and Unreadable", absent=True, copies=[checked(None)])
    short, unknown = rec("Interlude", seconds=14.0), rec("Without a Length", seconds=None)
    assert set(sampled(gone, was_checked, unreadable, short, unknown)) == {"Gone but Checked", "Without a Length"}
    assert sampled(rec("Song", seconds=10), rec("Song (Extended)")) == ["Song (Extended)"]


def test_songs_that_are_easy_to_find_come_first():
    """MusicBrainz knows songs that no platform has."""
    without = [rec(f"New {i}") for i in range(20)]
    linked = [rec(f"Other {i}", link="https://music.apple.com/us/song/1") for i in range(5)]
    assert {title.split()[0] for title in sampled(*without, *linked)[:5]} == {"Other"}
    assert sampled(rec("Song", "2024-01-01"), rec("Song (Live)", "2024-06-01", link="https://music.apple.com/us/song/1")) == ["Song (Live)"]


def test_a_song_that_is_taken_down_keeps_its_place():
    """Or whoever takes down the marked ones would need new songs checked."""
    linked = [rec(f"New {i}", link="https://music.apple.com/us/song/1") for i in range(30)]
    before = sampled(*linked)
    for x in linked:
        if x.title in before[:3]:
            x.absent, x.copies = True, [checked(True)]
    assert sampled(*linked) == before

    slowed = rec(f"{before[0]} (Slowed)")  # another version is left, and nobody knows where
    assert sampled(*linked, slowed) == [slowed.title, *before[1:]]


def test_the_sample_is_by_song(internet):
    versions = [rec(f"New {i}{version}") for i in range(4) for version in ("", " (Slowed)", " (Radio Edit)")]
    found = r.Artist(recordings=versions).sample()
    assert sorted(song(x[0].title) for x in found) == ["new0", "new1", "new2", "new3"] and all(len(x) == 3 for x in found)
