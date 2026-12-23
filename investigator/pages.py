"""Links to artist pages: one platform and one ID each.

A link to Spotify or Deezer is used for its ID alone. Neither of them is asked for anything, because their
terms rule out keeping what their APIs return.
"""

from __future__ import annotations

import contextlib
import re
import unicodedata
from dataclasses import dataclass
from urllib.parse import unquote, urlsplit, urlunsplit


class LinkError(ValueError):
    """The links do not lead to one artist."""


# The address of an artist page: host, path. The first platform with a known page names an artist's record
ADDRESSES = {
    "spotify": (r"open\.spotify\.com", r"(?:/intl-[\w-]+)?/artist/(?P<id>[0-9A-Za-z]{22})"),
    "apple": (r"(?:geo\.)?(?:music|itunes)\.apple\.com", r"(?:/(?P<store>[a-z]{2}))?/artist/(?:[^/]+/)?(?:id)?(?P<id>[1-9]\d{0,17})"),
    "musicbrainz": (r"(?:\w+\.)?musicbrainz\.org", r"/artist/(?P<id>[0-9a-f-]{36})"),
    "youtube": (r"(?:www\.|m\.|music\.)?youtube\.com", r"/(?:channel/)?(?P<id>UC[\w-]{22}|@[^/?]{1,30})"),
    "deezer": (r"(?:www\.)?deezer\.com", r"(?:/[a-z]{2})?/artist/(?P<id>[1-9]\d{0,17})"),
}
PLATFORMS = tuple(ADDRESSES)

# What follows the "?" of any other address can lead to the page, or say who shared it. On these sites only this leads there
NEEDED = {
    "youtube.com": ("v", "list", "lc", "lb"),
    "facebook.com": ("id", "v", "fbid", "story_fbid", "set", "multi_permalinks", "comment_id", "reply_comment_id"),
    "apple.com": ("i",),
    **dict.fromkeys(("youtu.be", "spotify.com", "instagram.com", "threads.com", "threads.net", "tiktok.com", "x.com", "twitter.com", "soundcloud.com", "reddit.com"), ()),
}
# Elsewhere everything can, except for what trackers and the buttons for sharing add
ADDED = re.compile(r"(?:utm|mc|pk|mtm|ig|ref)_.*|_hs.*|igsh(?:id)?|share.*|trk.*|.*clid|ref|si|source|feature|smid|cmp|sk")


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
            if (m := re.match(path + r"(?:[/?]|$)", unquote(address.path), re.ASCII)) and _is_plain(m["id"].removeprefix("@")):
                return Page(platform, m["id"], m.groupdict().get("store") or "us")
            # Only this much of it. The rest can say who shared the link
            raise LinkError(f"{site}{address.path} is not an artist page. Open the artist on {platform} and copy that address")
    raise LinkError(f"{site or 'this'} is not supported, only artist pages on {', '.join(PLATFORMS)}")


def _is_plain(found: str) -> bool:
    """Whether this can be an ID. YouTube's handles have letters and numbers of any script, but no spaces."""
    return all(c in "_-.\u00b7" or unicodedata.category(c)[0] in "LMN" for c in found)


def address(link: str) -> str:
    """The address of any page, without what can say who shared it. Raises LinkError if it is none."""
    with contextlib.suppress(LinkError):
        return parse(link).link
    with contextlib.suppress(ValueError):
        found = urlsplit(link)
        host = found.netloc.rpartition("@")[2]  # not somebody's password
        if found.scheme in ("http", "https") and "." in host:
            needed = NEEDED.get(".".join(host.lower().split(".")[-2:]))
            kept = [x for x in found.query.split("&") if (not ADDED.fullmatch(_key(x)) if needed is None else _key(x) in needed)]
            return urlunsplit((found.scheme, host, found.path, "&".join(kept), found.fragment if needed is None else ""))
    raise LinkError(f"{link} is not the address of a page")


def _key(part: str) -> str:
    return part.partition("=")[0]


def is_link(text: str) -> bool:
    return bool(re.match(r"https?://|spotify:|[\w.-]+\.(?:com|org)/", text, re.IGNORECASE))
