"""Links to artist pages."""

from __future__ import annotations

import pytest

from investigator.pages import LinkError, Page, is_link, parse

MB = "11111111-1111-4111-8111-111111111111"


@pytest.mark.parametrize(
    ("link", "platform", "value"),
    [
        ("https://open.spotify.com/artist/0TestArtist00000000001?si=abc", "spotify", "0TestArtist00000000001"),
        ("https://open.spotify.com/intl-de/artist/0TestArtist00000000001", "spotify", "0TestArtist00000000001"),
        ("open.spotify.com/artist/0TestArtist00000000001", "spotify", "0TestArtist00000000001"),
        ("https://Open.Spotify.com/artist/0TestArtist00000000001", "spotify", "0TestArtist00000000001"),
        ("spotify:artist:0TestArtist00000000001", "spotify", "0TestArtist00000000001"),
        ("https://music.apple.com/us/artist/some-name/111", "apple", "111"),
        ("Https://music.apple.com/us/artist/111", "apple", "111"),  # as phones write it
        ("https://music.apple.com/artist/111", "apple", "111"),
        ("https://itunes.apple.com/gb/artist/some-name/id111?uo=4", "apple", "111"),
        ("https://www.youtube.com/channel/UC0123456789abcdefghijkl", "youtube", "UC0123456789abcdefghijkl"),
        ("https://music.youtube.com/channel/UC0123456789abcdefghijkl", "youtube", "UC0123456789abcdefghijkl"),
        ("https://www.youtube.com/@Some.Name/videos", "youtube", "@Some.Name"),
        ("https://www.youtube.com/@some.name%3Fsi%3DShareCode123", "youtube", "@some.name"),  # encoded on the way
        ("https://www.youtube.com/@%E0%A4%B9%E0%A4%BF%E0%A4%A8%E0%A5%8D%E0%A4%A6%E0%A5%80", "youtube", "@\u0939\u093f\u0928\u094d\u0926\u0940"),
        ("https://www.deezer.com/en/artist/222", "deezer", "222"),
        (f"https://musicbrainz.org/artist/{MB}", "musicbrainz", MB),
    ],
)
def test_links_give_platform_and_id(link, platform, value):
    page = parse(link)
    assert (page.platform, page.id) == (platform, value)
    assert is_link(link)
    assert parse(page.link) == page, "the plain address has to lead to the same page"


@pytest.mark.parametrize(
    "link",
    [
        "https://open.spotify.com/track/0TestArtist00000000001?si=ShareCode123",
        "https://spotify.link/ShareCode123",
        "https://music.apple.com/us/album/some-name/111",
        "https://www.youtube.com/watch?v=ShareCode123",
        "https://open.spotify.com.example.org/artist/0TestArtist00000000001",
        "https://example.com/artist/111",
        "https://[open.spotify.com/artist/0TestArtist00000000001",
        "https://www.youtube.com/@some.name%00",
        "https://www.youtube.com/@some.name&si",
        "https://music.apple.com/us/artist/\u0661\u0661\u0661",  # digits, but not Apple's
        "",
    ],
)
def test_other_links_are_refused(link):
    with pytest.raises(LinkError) as e:
        parse(link)
    assert "ShareCode123" not in str(e.value), "it says who shared the link"


@pytest.mark.parametrize("text", ["Some Name", "song.mp3", "music/some name.wav", "dot.com.mp3", "AC/DC", "Dr. Dre"])
def test_names_and_files_are_no_links(text):
    assert not is_link(text)


def test_which_pages_are_the_same():
    assert Page("youtube", "@Some.Name") == Page("youtube", "@some.name")
    assert Page("apple", "111", "gb") == Page("apple", "111", "us")
    assert len({Page("youtube", "@Some.Name"), Page("youtube", "@some.name"), Page("apple", "111", "gb"), Page("apple", "111")}) == 2
    assert Page("youtube", "UC0123456789abcdefghijkl") != Page("youtube", "UC0123456789ABCDEFGHIJKL")
    assert Page("apple", "111") != Page("deezer", "111")


def test_the_order_of_pages():
    """By platform, so that a record is named after the best known one, and otherwise the same for everyone."""
    ordered = [Page("spotify", "0TestArtist00000000001"), Page("apple", "111", "gb"), Page("apple", "111", "us"), Page("apple", "222"), Page("musicbrainz", MB), Page("deezer", "111")]
    assert [(page.platform, page.id, page.store) for page in sorted(reversed(ordered))] == [(page.platform, page.id, page.store) for page in ordered]
