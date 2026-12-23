"""Links to artist pages: one platform and one ID each.

The ID is all that Spotify, YouTube and Deezer links are used for. Their terms rule out keeping what
their APIs return.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import unquote, urlsplit


class LinkError(ValueError):
    """The links do not lead to one artist."""


# The address of an artist page: host, path. The first platform with a known page names an artist's record
ADDRESSES = {
    "spotify": (r"open\.spotify\.com", r"(?:/intl-[\w-]+)?/artist/(?P<id>[0-9A-Za-z]{22})"),
    "apple": (r"(?:geo\.)?(?:music|itunes)\.apple\.com", r"(?:/(?P<store>[a-z]{2}))?/artist/(?:[^/]+/)?(?:id)?(?P<id>\d+)"),
    "musicbrainz": (r"(?:\w+\.)?musicbrainz\.org", r"/artist/(?P<id>[0-9a-f-]{36})"),
    "youtube": (r"(?:www\.|m\.|music\.)?youtube\.com", r"/(?:channel/)?(?P<id>UC[\w-]{22}|@(?:[\w.-]|[^\x00-\xa0]){1,30})"),
    "deezer": (r"(?:www\.)?deezer\.com", r"(?:/[a-z]{2})?/artist/(?P<id>\d+)"),
}
PLATFORMS = tuple(ADDRESSES)


@dataclass(frozen=True, eq=False)
class Page:
    """An artist's page. It is the same one in every Apple store, and YouTube's handles are the same in capitals."""

    platform: str
    id: str
    store: str = "us"  # Apple's country

    def __str__(self) -> str:
        return f"{self.platform} {self.id.lower() if self.id.startswith('@') else self.id}"

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Page) and str(self) == str(other)

    def __hash__(self) -> int:
        return hash(str(self))

    def __lt__(self, other: Page) -> bool:
        """In the order of the platforms above."""
        return (PLATFORMS.index(self.platform), self.id, self.store) < (PLATFORMS.index(other.platform), other.id, other.store)

    @property
    def link(self) -> str:
        """The plain address. What people copy can hold a code that says who shared it."""
        site = {
            "spotify": "open.spotify.com/artist",
            "apple": f"music.apple.com/{self.store}/artist",
            "musicbrainz": "musicbrainz.org/artist",
            "youtube": "www.youtube.com" if self.id.startswith("@") else "www.youtube.com/channel",
            "deezer": "www.deezer.com/artist",
        }[self.platform]
        return f"https://{site}/{self.id}"


def parse(link: str) -> Page:
    """Platform and artist ID from the address of an artist page."""
    if m := re.fullmatch(r"spotify:artist:([0-9A-Za-z]{22})", link):
        return Page("spotify", m[1])
    try:
        address = urlsplit(link if "://" in link else f"https://{link}")
    except ValueError as e:
        raise LinkError(f"{link} is not an address") from e
    site = address.netloc.lower()
    for platform, (host, path) in ADDRESSES.items():
        if re.fullmatch(host, site):
            if m := re.match(path + r"(?:[/?]|$)", unquote(address.path), re.ASCII):
                found = m.groupdict()
                return Page(platform, found["id"], found.get("store") or "us")
            # Only this much of it. The rest can say who shared the link
            raise LinkError(f"{site}{address.path} is not an artist page. Open the artist on {platform} and copy that address")
    raise LinkError(f"{site or 'this'} is not supported, only artist pages on {', '.join(PLATFORMS)}")


def is_link(text: str) -> bool:
    return bool(re.match(r"https?://|spotify:|[\w.-]+\.(?:com|org)/", text, re.IGNORECASE))
