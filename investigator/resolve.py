"""From links to an artist: one ID per platform, and a dated list of recordings.

An artist is an ID, not a name, because names are shared. The submitter's links give the first IDs.
MusicBrainz and Soul Over AI know which pages on other platforms belong to the same artist. The
recordings come from Apple's lookup service and from MusicBrainz.

Spotify, YouTube and Deezer links give an ID and nothing else: their terms rule out keeping what
their APIs return.
"""

from __future__ import annotations

import contextlib
import re
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date
from hashlib import sha256
from typing import Any, NamedTuple
from urllib.parse import unquote, urlsplit

from . import lists, web

APPLE = "https://itunes.apple.com"
MUSICBRAINZ = "https://musicbrainz.org/ws/2"

GENERATORS_SINCE = 2023  # no generator the audio check knows was available before
SAMPLE = 12


class LinkError(ValueError):
    """The links do not lead to one artist."""


# ---------- links ----------


class Page(NamedTuple):
    platform: str
    id: str
    store: str = "us"  # Apple's country

    @property
    def link(self) -> str:
        """The plain address. What people copy can hold a code that says who shared it."""
        site = {
            "spotify": "open.spotify.com/artist",
            "apple": f"music.apple.com/{self.store}/artist",
            "youtube": "www.youtube.com" if self.id.startswith("@") else "www.youtube.com/channel",
            "deezer": "www.deezer.com/artist",
            "musicbrainz": "musicbrainz.org/artist",
        }[self.platform]
        return f"https://{site}/{self.id}"


# The address of an artist page: host, path
ADDRESSES = {
    "spotify": (r"open\.spotify\.com", r"(?:/intl-[\w-]+)?/artist/(?P<id>[0-9A-Za-z]{22})"),
    "apple": (r"(?:geo\.)?(?:music|itunes)\.apple\.com", r"(?:/(?P<store>[a-z]{2}))?/artist/(?:[^/]+/)?(?:id)?(?P<id>\d+)"),
    "youtube": (r"(?:www\.|m\.|music\.)?youtube\.com", r"/(?:channel/)?(?P<id>UC[\w-]{22}|@[^/]+)"),
    "deezer": (r"(?:www\.)?deezer\.com", r"(?:/[a-z]{2})?/artist/(?P<id>\d+)"),
    "musicbrainz": (r"(?:\w+\.)?musicbrainz\.org", r"/artist/(?P<id>[0-9a-f-]{36})"),
}


def parse(link: str) -> Page:
    """Platform and artist ID from the address of an artist page."""
    if m := re.fullmatch(r"spotify:artist:(\w{22})", link):
        return Page("spotify", m[1])
    parts = urlsplit(link if "://" in link else f"https://{link}")
    for platform, (host, path) in ADDRESSES.items():
        if re.fullmatch(host, parts.netloc.lower()):
            if m := re.match(path + r"(?:/|$)", unquote(parts.path)):
                found = m.groupdict()
                return Page(platform, found["id"], found.get("store") or "us")
            raise LinkError(f"{link} is not an artist page. Open the artist on {platform} and copy that address")
    raise LinkError(f"{link}: only {', '.join(ADDRESSES)} links are supported")


def is_link(text: str) -> bool:
    return bool(re.match(r"https?://|spotify:|[\w.-]+\.(?:com|org)/", text))


# ---------- recordings ----------


def plain(title: str) -> str:
    """A title reduced to its letters and digits, without "feat. somebody"."""
    title = unicodedata.normalize("NFKC", title).casefold()
    title = re.sub(r"[(\[](?:feat|ft|featuring|with)\b[^)\]]*[)\]]", "", title)
    return re.sub(r"[\W_]+", "", title)


def isrc_year(code: str) -> int | None:
    """The year in which a recording's ISRC was issued. It is part of the code: USS1Z2400001 is from 2024."""
    if not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{3}\d{7}", code):
        return None
    year = 2000 + int(code[5:7])
    return year if year <= date.today().year else year - 100


@dataclass
class Recording:
    title: str
    released: str | None = None  # the earliest date any source gives: 2024, 2024-05 or 2024-05-17
    seconds: float | None = None
    isrcs: list[str] = field(default_factory=list)
    link: str | None = None  # where to hear it
    claimed: bool = False  # only the submitter says that it is by this artist

    @property
    def date_disputed(self) -> bool:
        """The date is from before the generators, but every ISRC was issued later."""
        issued = [year for code in self.isrcs if (year := isrc_year(code))]
        return bool(self.released and int(self.released[:4]) < GENERATORS_SINCE and issued and min(issued) >= GENERATORS_SINCE)

    @property
    def older(self) -> bool:
        """Released before any generator the audio check knows."""
        return bool(self.released and int(self.released[:4]) < GENERATORS_SINCE and not self.date_disputed)

    def as_long_as(self, seconds: float | None) -> bool:
        """The same length, give or take the silence at the ends, as far as both are known."""
        return seconds is None or self.seconds is None or abs(seconds - self.seconds) <= 3


def merge(found: list[Recording]) -> list[Recording]:
    """One entry per recording, oldest first: albums, singles and catalogues repeat them."""
    merged: list[Recording] = []
    by_title: dict[str, list[Recording]] = {}
    for new in found:
        alike = by_title.setdefault(plain(new.title), [])
        known = next((r for r in alike if r.as_long_as(new.seconds)), None)
        if known is None:
            alike.append(new)
            merged.append(new)
            continue
        known.released = min(filter(None, (known.released, new.released)), default=None)
        known.seconds = known.seconds or new.seconds
        known.isrcs = sorted({*known.isrcs, *new.isrcs})
        known.link = known.link or new.link
    return sorted(merged, key=lambda r: (r.released or "9999", r.title))


def find(recordings: list[Recording], title: str, seconds: float | None, isrc: str | None) -> Recording | None:
    """The recording that a file is a copy of: the same ISRC, or a matching title and length.

    `title` may be a file name such as "02 - Artist - Title".
    """
    if isrc and (known := next((r for r in recordings if isrc in r.isrcs), None)):
        return known
    name = plain(title)

    def matches(r: Recording) -> bool:
        other = plain(r.title)
        contained = min(len(name), len(other)) > 3 and (other in name or name in other)
        return seconds is not None and r.as_long_as(seconds) and (name == other or (contained and r.seconds is not None))

    return min(filter(matches, recordings), key=lambda r: abs(len(plain(r.title)) - len(name)), default=None)


# ---------- the artist ----------


@dataclass
class Artist:
    name: str | None = None
    ids: dict[str, str] = field(default_factory=dict)  # platform -> ID, for pages that are the artist's alone
    store: str = "us"  # the Apple store that has the artist
    recordings: list[Recording] = field(default_factory=list)
    entry: dict[str, Any] | None = None  # the artist in MusicBrainz
    others: list[str] = field(default_factory=list)  # who else MusicBrainz has on the artist's pages
    notes: list[str] = field(default_factory=list)  # for a person to look at
    unavailable: dict[str, str] = field(default_factory=dict)  # source -> why it could not be read

    @contextlib.contextmanager
    def reading(self, source: str) -> Iterator[None]:
        """Notes a source that cannot be reached, and goes on without it."""
        try:
            yield
        except OSError as e:  # requests' exceptions are OSErrors too
            self.unavailable[source] = str(e)

    def add_page(self, page: Page) -> None:
        """Takes over a page on a platform where none is known yet. The submitter's links come first."""
        if page.platform not in self.ids:
            self.ids[page.platform] = page.id
            if page.platform == "apple":
                self.store = page.store

    def sample(self, size: int = SAMPLE) -> list[Recording]:
        """The recordings to check: a random choice that is the same for everyone who asks."""
        new = [r for r in self.recordings if not r.older]
        return sorted(new, key=lambda r: sha256(plain(r.title).encode()).digest())[:size]


def resolve(links: list[str]) -> Artist:
    """The artist behind these links. Raises LinkError if they do not lead to one."""
    artist = Artist()
    for page in map(parse, links):
        artist.add_page(page)
        if artist.ids[page.platform] != page.id:
            raise LinkError(f"two different {page.platform} pages. Give one link per platform")
    given = dict(artist.ids)
    confirmed = len(given) == 1
    with artist.reading("MusicBrainz"):
        confirmed |= _musicbrainz(artist)
    with artist.reading("Soul Over AI"):
        confirmed |= _soul_over_ai(artist, given)
    if not confirmed:
        artist.notes.append("No source confirms that these links belong to the same artist. Compare the pages first")
    found: list[Recording] = []
    if "apple" in artist.ids:
        with artist.reading("Apple"):
            found += _apple(artist)
    if artist.entry:
        with artist.reading("MusicBrainz"):
            found += _musicbrainz_recordings(artist.entry["id"])
    artist.recordings = merge(found)
    return artist


def _soul_over_ai(artist: Artist, given: dict[str, str]) -> bool:
    """Takes over the pages that the list has for this artist. Returns whether it knows every page in `given`."""
    entry = lists.soul_over_ai_entry(artist.ids)
    if entry is None or artist.others:  # among several artists on a page, the list may mean another one
        return False
    known = {platform: str(entry[platform]) for platform in ("spotify", "apple", "youtube") if entry[platform]}
    for platform, value in known.items():
        artist.add_page(Page(platform, value))
    artist.name = artist.name or entry["name"]
    return given.items() <= known.items()


# ---------- Apple ----------


def _apple(artist: Artist) -> list[Recording]:
    """Up to 200 songs on the artist's Apple page."""
    query = {"id": artist.ids["apple"], "entity": "song", "limit": 200, "country": artist.store}
    rows = web.get(f"{APPLE}/lookup", query)["results"]
    page = next((row for row in rows if row.get("wrapperType") == "artist"), None)
    if page is None:
        artist.notes.append(f"Apple has no artist {artist.ids['apple']} in its {artist.store} store")
        return []
    artist.name = page["artistName"]
    return [
        Recording(
            title=row["trackName"],
            released=(row.get("releaseDate") or "")[:10] or None,
            seconds=row["trackTimeMillis"] / 1000 if row.get("trackTimeMillis") else None,
            link=(row.get("trackViewUrl") or "").removesuffix("&uo=4") or None,
        )
        for row in rows
        if row.get("wrapperType") == "track" and row.get("artistId") == page["artistId"]  # not songs that only feature the artist
    ]


# ---------- MusicBrainz ----------

# MusicBrainz keeps Apple links with the country they were copied from. These are the usual ones
APPLE_STORES = ["us", "gb", "ca", "au", "nz", "ie", "de", "at", "ch", "fr", "be", "nl", "it", "es", "pt", "se", "no", "dk", "fi", "pl", "jp", "kr", "in", "br", "mx", "za"]


def _addresses(page: Page) -> list[str]:
    """The forms in which MusicBrainz may have this page."""
    if page.platform == "apple":
        return [page._replace(store=store).link for store in dict.fromkeys((page.store, *APPLE_STORES))]
    if page.platform == "youtube":
        return [page.link, page.link.replace("//www.", "//music.")]
    return [page.link]


def _owners(artist: Artist) -> dict[str, dict[str, str]]:
    """For each of the artist's pages elsewhere: the MusicBrainz artists it belongs to, as ID -> who that is."""
    pages = {
        address: platform
        for platform, value in artist.ids.items()
        if platform != "musicbrainz"
        for address in _addresses(Page(platform, value, artist.store))
    }
    owners: dict[str, dict[str, str]] = {platform: {} for platform in pages.values()}
    query = [*(("resource", address) for address in pages), ("inc", "artist-rels"), ("fmt", "json")]
    found = (web.look_up(f"{MUSICBRAINZ}/url", query) or {}) if pages else {}
    for url in found.get("urls", [found]):
        for relation in url.get("relations", []):
            if who := relation.get("artist"):
                about = f" ({who['disambiguation']})" if who.get("disambiguation") else ""
                owners[pages[url["resource"]]][who["id"]] = f"{who['name']}{about} https://musicbrainz.org/artist/{who['id']}"
    return owners


def _musicbrainz(artist: Artist) -> bool:
    """Finds the artist in MusicBrainz and takes over their other pages.

    A page that MusicBrainz links to several artists identifies none of them, so its ID is dropped.
    Returns whether MusicBrainz knows every page the artist had before.
    """
    given = {platform for platform in artist.ids if platform != "musicbrainz"}
    mbid = artist.ids.get("musicbrainz")
    if mbid is None:
        known = [found for found in _owners(artist).values() if found]
        if not known:
            return False
        common = set(known[0]).intersection(*known[1:])
        if len(common) > 1:
            choices = "; ".join(sorted(known[0][m] for m in common))
            raise LinkError(f"several artists share this page. Add the link of the one you mean: {choices}")
        mbid = next(iter(common), None)
    entry = web.look_up(f"{MUSICBRAINZ}/artist/{mbid}", {"inc": "url-rels+artist-rels+event-rels", "fmt": "json"}) if mbid else None
    if entry is None:
        raise LinkError("MusicBrainz has no artist with this ID" if mbid else "according to MusicBrainz, these links belong to different artists")

    artist.entry, artist.name, artist.ids["musicbrainz"] = entry, entry["name"], entry["id"]
    for relation in entry["relations"]:
        if relation["target-type"] == "url" and not relation.get("ended"):
            with contextlib.suppress(LinkError):
                artist.add_page(parse(relation["url"]["resource"]))
    if re.search(r"\bA\.?I\b", entry.get("disambiguation") or ""):
        artist.notes.append(f'MusicBrainz describes this artist as "{entry["disambiguation"]}"')

    owners = _owners(artist)
    others: dict[str, str] = {}
    for platform, found in owners.items():
        if found and entry["id"] not in found:
            raise LinkError("according to MusicBrainz, these links belong to different artists")
        if len(found) > 1:
            others |= found
            del artist.ids[platform]
    artist.others = sorted(who for m, who in others.items() if m != entry["id"])
    return all(owners[platform] for platform in given)


def _musicbrainz_recordings(mbid: str) -> list[Recording]:
    """The first hundred recordings MusicBrainz has for an artist, with their ISRCs."""
    rows = web.get(f"{MUSICBRAINZ}/recording", {"artist": mbid, "inc": "isrcs", "limit": 100, "fmt": "json"})["recordings"]
    return [
        Recording(
            title=row["title"],
            released=row["first-release-date"],
            seconds=row["length"] / 1000 if row.get("length") else None,
            isrcs=row.get("isrcs", []),
        )
        for row in rows
        if row.get("first-release-date")  # the others were never released
    ]


# ---------- names ----------


def candidates(name: str) -> list[dict[str, str]]:
    """Artists with this or a similar name on Apple. A name is shared, so someone has to pick one."""
    rows = web.get(f"{APPLE}/search", {"term": name, "entity": "musicArtist", "limit": 10})["results"]
    return [
        {"name": row["artistName"], "genre": row.get("primaryGenreName", ""), "link": row["artistLinkUrl"].split("?")[0]}
        for row in rows
        if row.get("artistLinkUrl")
    ]
