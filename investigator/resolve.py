"""From links to an artist: one ID per platform, and a dated list of recordings.

An artist is an ID, not a name, because names are shared. MusicBrainz and the lists of AI artists know
which pages on different platforms belong to the same artist. A link that nothing ties to the others is
not used, so that nobody is judged by somebody else's recordings. The recordings come from Apple's
lookup service and from MusicBrainz.

Spotify, YouTube and Deezer links give an ID and nothing else: their terms rule out keeping what
their APIs return.
"""

from __future__ import annotations

import contextlib
import re
import unicodedata
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import date
from hashlib import sha256
from itertools import batched
from typing import TYPE_CHECKING, Any, NamedTuple
from urllib.parse import unquote, urlsplit

from . import lists, web

if TYPE_CHECKING:
    from .record import Evidence

APPLE = "https://itunes.apple.com"
MUSICBRAINZ = "https://musicbrainz.org/ws/2"
APPLE_LIMIT, MUSICBRAINZ_LIMIT = 200, 100  # what one call returns at most

GENERATORS_SINCE = 2023  # no generator the audio check knows was available before
SAMPLE = 12
IN_COMMON = 3  # recordings that two pages have to share to be taken for the same artist's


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

    @property
    def key(self) -> tuple[str, str]:
        """What it takes to be the same page. YouTube's handles are the same in capitals."""
        return self.platform, self.id.lower() if self.id.startswith("@") else self.id


# The address of an artist page: host, path
ADDRESSES = {
    "spotify": (r"open\.spotify\.com", r"(?:/intl-[\w-]+)?/artist/(?P<id>[0-9A-Za-z]{22})"),
    "apple": (r"(?:geo\.)?(?:music|itunes)\.apple\.com", r"(?:/(?P<store>[a-z]{2}))?/artist/(?:[^/]+/)?(?:id)?(?P<id>\d+)"),
    "youtube": (r"(?:www\.|m\.|music\.)?youtube\.com", r"/(?:channel/)?(?P<id>UC[\w-]{22}|@(?:[\w.-]|[^\x00-\xa0]){1,30})"),
    "deezer": (r"(?:www\.)?deezer\.com", r"(?:/[a-z]{2})?/artist/(?P<id>\d+)"),
    "musicbrainz": (r"(?:\w+\.)?musicbrainz\.org", r"/artist/(?P<id>[0-9a-f-]{36})"),
}


def parse(link: str) -> Page:
    """Platform and artist ID from the address of an artist page."""
    if m := re.fullmatch(r"spotify:artist:([0-9A-Za-z]{22})", link):
        return Page("spotify", m[1])
    try:
        parts = urlsplit(link if "://" in link else f"https://{link}")
    except ValueError as e:
        raise LinkError(f"{link} is not an address") from e
    for platform, (host, path) in ADDRESSES.items():
        if re.fullmatch(host, parts.netloc.lower()):
            if m := re.match(path + r"(?:[/?]|$)", unquote(parts.path), re.ASCII):
                found = m.groupdict()
                return Page(platform, found["id"], found.get("store") or "us")
            raise LinkError(f"{link} is not an artist page. Open the artist on {platform} and copy that address")
    raise LinkError(f"{link}: only {', '.join(ADDRESSES)} links are supported")


def is_link(text: str) -> bool:
    return bool(re.match(r"https?://|spotify:|[\w.-]+\.(?:com|org)/", text))


# ---------- titles ----------

# Words for another version of the same song, and numbers that make it another song: "(Part 2)"
VERSION = re.compile(r"\b(?:live|version|edit|(?:re)?mix(?:ed)?|remaster(?:ed)?|demo|acoustic|instrumental|karaoke|slowed|sped|extended|radio|take|session)s?\b")
NUMBERED = re.compile(r"\b\d{1,3}\b|\b[ivx]+$")


def _normal(title: str) -> str:
    """Lower case, without "(feat. Somebody)"."""
    title = unicodedata.normalize("NFKC", title).casefold()
    return re.sub(r"[(\[](?:feat|ft|featuring|with)\b[^)\]]*[)\]]", " ", title)


def _words(title: str) -> list[str]:
    return re.findall(r"[^\W_]+", re.sub("['\u2019]", "", _normal(title)))


def plain(title: str) -> str:
    """A title reduced to its letters and digits, or as it is if it has none."""
    return "".join(_words(title)) or title


def song(title: str) -> str:
    """What the versions of a song have in common: its title without "(Radio Edit)", "[Slowed]" or " - Live"."""
    kept = re.sub(r"[(\[]([^)\]]*)[)\]]", lambda m: m[0] if NUMBERED.search(m[1]) and not VERSION.search(m[1]) else " ", _normal(title))
    head, *tails = kept.split(" - ")
    return "".join(_words(" ".join([head, *(t for t in tails if not VERSION.search(t))]))) or plain(title)


# ---------- recordings ----------


def known_date(text: str | None) -> str | None:
    """As much of a date as is known. MusicBrainz has dates such as 2024-??-17, and some have zeros."""
    known = None
    for part, rest in zip((text or "").split("-"), ("-01-01", "-01", ""), strict=False):
        so_far = f"{known}-{part}" if known else part
        try:
            date.fromisoformat(so_far + rest)
        except ValueError:
            break
        known = so_far
    return known


def isrc_year(code: str) -> int | None:
    """The year in which a recording's ISRC was issued. It is part of the code: USS1Z2400001 is from 2024."""
    if not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{3}\d{7}", code):
        return None
    year = 2000 + int(code[5:7])
    return year if year <= date.today().year else year - 100


@dataclass(eq=False)
class Recording:
    title: str
    released: str | None = None  # the earliest date any source gives: 2024, 2024-05 or 2024-05-17
    seconds: float | None = None
    isrcs: list[str] = field(default_factory=list)
    link: str | None = None  # where to hear it
    pages: list[str] = field(default_factory=list)  # the artist's pages that list it
    copies: list[Evidence] = field(default_factory=list)  # what the files of it showed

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


def merge(found: Iterable[Recording], earlier: Iterable[Recording] = ()) -> list[Recording]:
    """One entry per recording, oldest first: albums, singles and catalogues repeat them.

    `earlier` ones are from a record. For those that are still on the artist's pages, the date given there counts.
    """
    merged: dict[str, list[Recording]] = {}
    for new, current in [*((r, True) for r in found), *((r, False) for r in earlier)]:
        alike = merged.setdefault(plain(new.title), [])
        known = next((r for r in alike if r.as_long_as(new.seconds)), None)
        if known is None:
            alike.append(new)
            continue
        if current or not known.released:
            # Of 2025 and 2025-03-01, the one that says more
            known.released = min(filter(None, (known.released, new.released)), key=lambda d: d.ljust(10, "9"), default=None)
        known.seconds = known.seconds or new.seconds
        known.isrcs = sorted({*known.isrcs, *new.isrcs})
        known.link = known.link or new.link
        known.pages = sorted({*known.pages, *new.pages})
        known.copies += new.copies
    return sorted((r for alike in merged.values() for r in alike), key=lambda r: (r.released or "9999", r.title, r.seconds or 0))


def find(recordings: list[Recording], title: str, seconds: float | None, isrc: str | None) -> Recording | None:
    """The recording that a file is a copy of: the same ISRC, or a matching title and length.

    `title` may be a file name such as "02 - Artist - Title".
    """
    if isrc and (known := next((r for r in recordings if isrc in r.isrcs), None)):
        return known
    if seconds is None:
        return None
    name = _words(title)
    matches: list[tuple[int, float, Recording]] = []  # how far the titles and the lengths are apart
    for r in recordings:
        if not r.as_long_as(seconds):
            continue
        shorter, longer = sorted((name, _words(r.title)), key=lambda words: len("".join(words)))
        contained = len("".join(shorter)) > 3 and f" {' '.join(shorter)} " in f" {' '.join(longer)} "
        if plain(title) == plain(r.title):
            matches.append((0, abs((r.seconds or seconds) - seconds), r))
        elif contained and r.seconds is not None:
            matches.append((len("".join(longer)) - len("".join(shorter)), abs(r.seconds - seconds), r))
    return min(matches, key=lambda match: match[:2])[2] if matches else None


def songs(recordings: Iterable[Recording]) -> dict[str, list[Recording]]:
    """The recordings of each song."""
    found: dict[str, list[Recording]] = {}
    for r in recordings:
        found.setdefault(song(r.title), []).append(r)
    return found


def _in_common(some: list[Recording], others: list[Recording]) -> int:
    """How many titles two lists share, each with the same length."""
    timed = [(plain(r.title), r) for r in others if r.seconds]
    return len({title for r in some if r.seconds for title, other in timed if title == plain(r.title) and other.as_long_as(r.seconds)})


# ---------- the artist ----------


@dataclass
class Artist:
    name: str | None = None
    ids: dict[str, str] = field(default_factory=dict)  # platform -> ID, for pages that are the artist's alone
    pages: set[tuple[str, str]] = field(default_factory=set)  # these, and further ones on the same platforms
    store: str = "us"  # the Apple store that has the artist
    recordings: list[Recording] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)  # why there may be more recordings
    entry: dict[str, Any] | None = None  # the artist in MusicBrainz
    others: list[str] = field(default_factory=list)  # who else MusicBrainz has on the artist's pages
    listings: list[lists.Listing] = field(default_factory=list)  # in lists of AI artists
    links: list[str] = field(default_factory=list)  # the links given, as far as they are this artist's
    notes: list[str] = field(default_factory=list)  # for a person to look at
    unavailable: dict[str, str] = field(default_factory=dict)  # source -> why it could not be read

    @contextlib.contextmanager
    def reading(self, source: str) -> Iterator[None]:
        """Notes a source that cannot be reached, and goes on without it."""
        try:
            yield
        except OSError as e:  # requests' exceptions are OSErrors too
            self.unavailable[source] = str(e)

    def page(self, platform: str) -> Page | None:
        return Page(platform, self.ids[platform], self.store) if platform in self.ids else None

    def add(self, page: Page) -> None:
        """Takes over a page. The first one on a platform is the one that is read."""
        self.pages.add(page.key)
        if page.platform not in self.ids:
            self.ids[page.platform] = page.id
            if page.platform == "apple":
                self.store = page.store

    def matches(self, ids: dict[str, str]) -> bool:
        """Whether something with these IDs is about this artist: the same Spotify page, or a page in common and none that differs.

        A page in common is not enough. The artists of a label share a YouTube channel, and Apple puts
        artists with the same name on one page.
        """
        if "spotify" in ids and ids["spotify"] == self.ids.get("spotify"):
            return True
        # A YouTube channel has an ID and a handle, which cannot be compared
        kinds = {(platform, value.startswith("@")) for platform, value in self.pages}
        both = [Page(platform, value).key in self.pages for platform, value in ids.items() if (platform, value.startswith("@")) in kinds]
        return bool(both) and all(both)

    def remember(self, earlier: list[Recording]) -> None:
        """Adds what a record has: evidence, and recordings that have gone from the artist's pages since.

        Not those from a page that is no longer taken for the artist's.
        """
        pages = {" ".join(page) for page in self.pages}
        everything = merge(self.recordings, earlier)
        self.recordings = [r for r in everything if pages.intersection(r.pages)]
        if checked := [r.title for r in everything if r.copies and not pages.intersection(r.pages)]:
            self.notes.append(f"Taken out of the record, because the page that lists them is not this artist's: {', '.join(checked)}")

    def sample(self, size: int = SAMPLE) -> list[Recording]:
        """The recordings to check: one each of songs chosen at random, but the same for everyone who asks."""
        new = [r for r in self.recordings if not r.older]
        chosen: dict[str, Recording] = {}
        for r in sorted(new, key=lambda r: (sha256(plain(r.title).encode()).digest(), r.seconds or 0)):
            chosen.setdefault(song(r.title), r)
        return list(chosen.values())[:size]


def resolve(links: Iterable[str], known: Iterable[str] = ()) -> Artist:
    """The artist behind these links. Raises LinkError if they do not lead to one.

    `known` are links that belong to the artist according to an earlier investigation or a person.
    """
    given: dict[str, Page] = {}
    for page in map(parse, links):
        if given.setdefault(page.platform, page).key != page.key:
            raise LinkError(f"two different {page.platform} pages. Give one link per platform")
    trusted = [parse(link) for link in known]
    artist = Artist()

    linked: dict[Page, bool] = {}
    with artist.reading("MusicBrainz"):
        linked, shared = _musicbrainz(artist, [*given.values(), *trusted])
        given = {platform: page for platform, page in given.items() if page.key not in shared}
        trusted = [page for page in trusted if page.key not in shared]
    artist.pages = {page.key for page in linked}
    for page in (*(page for page in given.values() if page.key in artist.pages), *trusted, *(page for page, current in linked.items() if current)):
        artist.add(page)
    if not artist.ids:  # nothing ties the links together. Apple's page has the recordings, and a YouTube channel can be a label's
        artist.add(min(given.values(), key=lambda page: ("apple", "spotify", "deezer", "youtube", "musicbrainz").index(page.platform)))

    with artist.reading("Soul Over AI"):
        _soul_over_ai(artist)
    artist.recordings = _recordings(artist, given.get("apple"))
    if spotify := artist.page("spotify") or given.get("spotify"):
        with artist.reading("loved.music"):
            _loved_music(artist, spotify)

    used: dict[tuple[str, str], str] = {}
    for page in (*given.values(), *trusted):
        if page.key in artist.pages:
            used.setdefault(page.key, page.link)
        elif not artist.unavailable:
            artist.notes.append(f"No source shows that {page.link} belongs to this artist, so it was not used. Compare the pages, or investigate it alone")
    artist.links = list(used.values())
    return artist


def _recordings(artist: Artist, apple: Page | None) -> list[Recording]:
    """The recordings in MusicBrainz and on the artist's Apple page. `apple` is the one given, which may be somebody else's."""
    in_musicbrainz: list[Recording] = []
    on_apple: list[Recording] = []
    if artist.entry:
        with artist.reading("MusicBrainz"):
            in_musicbrainz = _musicbrainz_recordings(artist, artist.entry["id"])
    if page := artist.page("apple") or apple:
        with artist.reading("Apple"):
            on_apple = _apple(artist, page, in_musicbrainz)
    return merge([*on_apple, *in_musicbrainz])


# ---------- the lists ----------


def _soul_over_ai(artist: Artist) -> None:
    """The artist's entry in this list, and the pages it has for them."""
    entries = [entry for entry in lists.soul_over_ai() if artist.matches(entry.ids)]
    if len(entries) > 1:
        choices = "; ".join(f"{entry.name} {Page(*next(iter(entry.ids.items()))).link}" for entry in entries)
        raise LinkError(f"several artists share this page. Add the link of the one you mean: {choices}")
    for entry in entries:
        artist.listings.append(entry)
        artist.name = artist.name or entry.name
        if not artist.others:  # else these can be the shared pages
            for platform, value in entry.ids.items():
                artist.add(Page(platform, value))


def _loved_music(artist: Artist, page: Page) -> None:
    """The artist's entry in this list, by their Spotify page.

    If nothing else shows that the page is theirs, the same name and a song in common do.
    """
    entry = lists.loved_music(page.id)
    if entry is None:
        return
    titles = {plain(r.title) for r in artist.recordings}
    same = plain(entry.name) == plain(artist.name or "") and any(plain(r["title"]) in titles for r in entry.recordings)
    if page.key in artist.pages or same:
        artist.add(page)
        artist.listings.append(entry)
        artist.name = artist.name or entry.name


# ---------- Apple ----------


def _apple(artist: Artist, page: Page, others: list[Recording]) -> list[Recording]:
    """The songs on an Apple page. If nothing else shows that it is the artist's, recordings in common with `others` do."""
    query = {"id": page.id, "entity": "song", "limit": APPLE_LIMIT, "country": page.store}
    rows = web.get(f"{APPLE}/lookup", query)["results"]
    owner = next((row for row in rows if row.get("wrapperType") == "artist"), None)
    tracks = [row for row in rows if row.get("wrapperType") == "track"]
    found = [
        Recording(
            title=row["trackName"],
            released=known_date((row.get("releaseDate") or "")[:10]),
            seconds=row["trackTimeMillis"] / 1000 if row.get("trackTimeMillis") else None,
            link=(row.get("trackViewUrl") or "").removesuffix("&uo=4") or None,
            pages=[f"apple {page.id}"],
        )
        for row in tracks
        if owner and row.get("artistId") == owner["artistId"]  # not songs that only feature the artist
    ]
    if page.key not in artist.pages:
        if _in_common(found, others) < IN_COMMON:
            return []
        artist.add(page)
    if owner is None:
        artist.notes.append(f"Apple has no artist {page.id} in its {page.store} store")
        return []
    artist.name = owner["artistName"]
    if len(tracks) >= APPLE_LIMIT:
        artist.missing.append(f"Apple gives out {APPLE_LIMIT} songs at most")
    return found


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


def _owners(pages: Iterable[Page]) -> dict[Page, dict[str, str]]:
    """The MusicBrainz artists that each of these pages belongs to, as ID -> who that is. Without pages it does not know."""
    asked = {page.key: page for page in pages if page.platform != "musicbrainz"}
    addresses = dict.fromkeys(address for page in asked.values() for address in _addresses(page))
    owners: dict[Page, dict[str, str]] = {}
    for some in batched(addresses, 60):  # more would make the address of the call too long
        found = web.look_up(f"{MUSICBRAINZ}/url", [*(("resource", address) for address in some), ("inc", "artist-rels"), ("fmt", "json")]) or {}
        for url in found.get("urls", [found]):
            for relation in url.get("relations", []):
                if who := relation.get("artist"):
                    about = f" ({who['disambiguation']})" if who.get("disambiguation") else ""
                    page = asked[parse(url["resource"]).key]
                    owners.setdefault(page, {})[who["id"]] = f"{who['name']}{about} https://musicbrainz.org/artist/{who['id']}"
    return owners


def _musicbrainz(artist: Artist, pages: list[Page]) -> tuple[dict[Page, bool], set[tuple[str, str]]]:
    """Finds the artist with these pages in MusicBrainz.

    Returns the pages that it links to them, and whether each is current. And the pages that it links to
    several artists: those identify none of them, so they are not among the first.
    """
    mbid = next((page.id for page in pages if page.platform == "musicbrainz"), None)
    if mbid is None:
        known = list(_owners(pages).values())
        if not known:
            return {}, set()
        common = set(known[0]).intersection(*known[1:])
        if not common:
            who = "; ".join(sorted({name for found in known for name in found.values()}))
            raise LinkError(f"according to MusicBrainz, these links belong to different artists: {who}")
        if len(common) > 1:
            choices = "; ".join(sorted(known[0][m] for m in common))
            raise LinkError(f"several artists share this page. Add the link of the one you mean: {choices}")
        mbid = common.pop()
    entry = web.look_up(f"{MUSICBRAINZ}/artist/{mbid}", {"inc": "url-rels+artist-rels+event-rels", "fmt": "json"})
    if entry is None:
        raise LinkError(f"MusicBrainz has no artist {mbid}")

    linked = {Page("musicbrainz", value): True for value in (entry["id"], mbid)}  # they differ if the entry was merged into another
    for relation in entry["relations"]:
        if relation["target-type"] == "url":
            with contextlib.suppress(LinkError):
                linked[parse(relation["url"]["resource"])] = not relation.get("ended")

    others: dict[str, str] = {}
    shared = set()
    for page, found in _owners([*pages, *linked]).items():
        if entry["id"] not in found:
            raise LinkError(f"according to MusicBrainz, these links belong to different artists: {page.link} to {'; '.join(found.values())}")
        if len(found) > 1:
            others |= found
            shared.add(page.key)
    artist.entry, artist.name, artist.ids["musicbrainz"] = entry, entry["name"], entry["id"]
    artist.others = sorted(who for m, who in others.items() if m != entry["id"])
    if re.search(r"\bA\.?I\b", entry.get("disambiguation") or ""):
        artist.notes.append(f'MusicBrainz describes this artist as "{entry["disambiguation"]}"')
    return {page: current for page, current in linked.items() if page.key not in shared}, shared


def _musicbrainz_recordings(artist: Artist, mbid: str) -> list[Recording]:
    """The first hundred recordings MusicBrainz has for an artist, with their ISRCs."""
    found = web.get(f"{MUSICBRAINZ}/recording", {"artist": mbid, "inc": "isrcs", "limit": MUSICBRAINZ_LIMIT, "fmt": "json"})
    if found["recording-count"] > MUSICBRAINZ_LIMIT:
        artist.missing.append(f"only {MUSICBRAINZ_LIMIT} of the {found['recording-count']} recordings in MusicBrainz were read")
    return [
        Recording(
            title=row["title"],
            released=known_date(row["first-release-date"]),
            seconds=row["length"] / 1000 if row.get("length") else None,
            isrcs=row.get("isrcs", []),
            pages=[f"musicbrainz {mbid}"],
        )
        for row in found["recordings"]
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
