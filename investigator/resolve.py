"""From links to an artist: the pages that are theirs, and a dated list of recordings.

An artist is an ID, not a name, because names are shared. MusicBrainz and the lists of AI artists know
which pages on different platforms belong to one artist, and songs that two pages have in common show it
too. Where nothing does, a person has to compare the pages. So nobody is judged by somebody else's
recordings. The recordings come from Apple's lookup service and from MusicBrainz.
"""

from __future__ import annotations

import contextlib
import re
from collections.abc import Collection, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from hashlib import sha256
from itertools import batched, combinations
from typing import NamedTuple

from . import forms, lists, web
from .pages import LinkError, Page, parse
from .recordings import GENERATORS_SINCE, Recording, in_common, known_date, merge, plain, songs
from .statements import Statement

APPLE = "https://itunes.apple.com"
MUSICBRAINZ = "https://musicbrainz.org/ws/2"
APPLE_LIMIT, MUSICBRAINZ_LIMIT = 200, 100  # what one call returns at most
STORE = "us"  # Apple's store that is always asked, whatever the link says
LATE = 1_665_000_000  # Apple numbers its pages and albums as they come in. This is about where it was in January 2023

SAMPLE = 12  # songs
SHORTEST = 15  # seconds. The audio check takes nothing shorter
IN_COMMON = 3  # recordings that two pages have to share to be taken for the same artist's
MANY = 10  # artists on one page. More of them are not all looked at, because each takes a few seconds, nor all named

PERSON = "a person compared the pages"


@contextlib.contextmanager
def reading(source: str, unavailable: dict[str, str]) -> Iterator[None]:
    """Notes why a source cannot be reached, and goes on without it."""
    try:
        yield
    except OSError as e:  # requests' exceptions are OSErrors too
        unavailable[source] = str(e)


class Tie(NamedTuple):
    """Pages that belong to one artist, and what shows it."""

    because: str
    pages: list[Page]

    @property
    def lasting(self) -> bool:
        """Whether a record keeps it. MusicBrainz and Soul Over AI are asked again each time, because they can be corrected."""
        return self.because not in ("MusicBrainz", "Soul Over AI")

    @property
    def by_songs(self) -> bool:
        """Whether all that shows it is songs that both pages have. No source has them together, and nobody has compared them."""
        return self.because in ("songs in common", "loved.music")


@dataclass
class Artist:
    given: list[Page] = field(default_factory=list)  # the links
    names: dict[Page, str] = field(default_factory=dict)  # what Apple and MusicBrainz call the owners of pages
    ties: list[Tie] = field(default_factory=list)
    left_out: set[Page] = field(default_factory=set)  # shared with others, or somebody else's, as MusicBrainz has it
    somebody_elses: set[Page] = field(default_factory=set)  # those of them that it does not have for this artist at all
    recordings: list[Recording] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)  # why there may be more recordings
    entry: forms.Entry | None = None  # the artist in MusicBrainz
    others: list[str] = field(default_factory=list)  # who else MusicBrainz has on the artist's pages
    listings: list[lists.Listing] = field(default_factory=list)  # in lists of AI artists
    statements: list[Statement] = field(default_factory=list)  # what a person has read
    notes: list[str] = field(default_factory=list)  # for a person to look at
    unavailable: dict[str, str] = field(default_factory=dict)  # source -> why it could not be read

    def reading(self, source: str) -> contextlib.AbstractContextManager[None]:
        return reading(source, self.unavailable)

    @property
    def pages(self) -> dict[Page, str]:
        """The artist's pages, each with what shows that it is theirs."""
        entry = [Page("musicbrainz", self.entry["id"])] if self.entry else []  # even if every link is a page it shares
        return dict(sorted(self.reach([*self.given, *entry]).items()))

    @property
    def ids(self) -> dict[str, str]:
        """The first page on each platform."""
        entry = {"musicbrainz": self.entry["id"]} if self.entry else {}  # not one that was merged into it
        return _first(self.pages) | entry

    @property
    def ids_since_the_silence(self) -> dict[str, str]:
        """The same, if somebody else may be using the name since then: see rule.py.

        Only the pages with new songs, and what is tied to those. The MusicBrainz entry ties nothing here, because
        it can be the earlier artist's.
        """

        def others(pages: Iterable[Page]) -> list[Page]:
            return [page for page in pages if page.platform != "musicbrainz"]

        new = others({page for r in self.recordings if not r.older for page in r.pages})
        ties = [Tie(tie.because, others(tie.pages)) for tie in self.ties if tie.because != "MusicBrainz"]
        return _first(sorted(self.reach(new, ties), key=lambda page: (page not in new, page)))

    @property
    def to_compare(self) -> list[Page]:
        """Pages that nothing shows to be one artist's: the first link and those that are not tied to it, or else two Spotify pages.

        Not links that MusicBrainz has for somebody else, because they are not used. One that it has for several
        artists can be tied to another page, but it ties no others to each other. And songs do not make one artist
        of two Spotify pages, because Apple puts artists with the same name on one page.
        """
        links = [page for page in self.given if page not in self.somebody_elses]
        if first := [page for page in links if page not in self.left_out][:1]:
            tied = self.reach(first)
            tied |= {page: tie.because for tie in self.ties if not tied.keys().isdisjoint(tie.pages) for page in tie.pages}
            if apart := [page for page in links if page not in tied]:
                return first + apart
        spotify = [page for page in self.pages if page.platform == "spotify"]
        same = self.reach(spotify[:1], [tie for tie in self.ties if not tie.by_songs])
        others = [page for page in spotify if page not in same]
        return spotify[:1] + others if others else []

    @property
    def called(self) -> list[tuple[str, str]]:
        """The artist's names, each with where they are called that: on their pages, then in the lists."""
        on_pages = [(self.names[page], page.link) for page in self.pages if page in self.names]
        return on_pages + sorted((x.name, x.source) for x in self.listings)

    @property
    def name(self) -> str | None:
        return next((name for name, _ in self.called), None)

    def reach(self, start: Iterable[Page], ties: Iterable[Tie] | None = None) -> dict[Page, str]:
        """These pages and all that are tied to them, by any tie or only by these."""
        found = {page: "given" if page in self.given else "MusicBrainz" for page in start if page not in self.left_out}
        ties = [Tie(tie.because, [page for page in tie.pages if page not in self.left_out]) for tie in (self.ties if ties is None else ties)]
        before = -1
        while len(found) > before:
            before = len(found)
            for tie in ties:
                if any(page in found for page in tie.pages):
                    for page in tie.pages:
                        found.setdefault(page, tie.because)
        return found

    def tie(self, because: str, pages: Iterable[Page]) -> None:
        tie = Tie(because, list(dict.fromkeys(pages)))
        if tie not in self.ties:
            self.ties.append(tie)

    def is_meant(self, names: Iterable[str], pages: Iterable[Page]) -> bool:
        """Whether an entry somewhere means this artist: the same Spotify page. Without one to compare, another page and the same name.

        Another page alone is not enough, because the artists of a label share a YouTube channel.
        """
        mine, listed = set(self.pages), set(pages)
        ours, theirs = ({page for page in some if page.platform == "spotify"} for some in (mine, listed))
        if ours and theirs:
            return bool(ours & theirs)
        return bool(mine & listed) and (not self.called or self.is_called(*names))

    def is_listed(self, entry: lists.Listing) -> bool:
        """Whether an entry on a list is about this artist: `is_meant`, unless their pages all have another name. Then the list can be wrong."""
        names = {plain(self.names[page]) for page in self.pages if page in self.names}
        return self.is_meant([entry.name], entry.pages) and (not names or plain(entry.name) in names)

    def is_called(self, *names: str) -> bool:
        return not {plain(name) for name in names}.isdisjoint(plain(name) for name, _ in self.called)

    def remember(self, earlier: list[Recording]) -> None:
        """Adds what a record has: evidence, and recordings that are no longer in the lists.

        Not those from pages that are no longer known to be the artist's. The earliest date ever seen
        counts, because older songs protect a performer.
        """
        redated = [
            r.title
            for r in self.recordings
            if not r.older and any(e.older and plain(e.title) == plain(r.title) and e.as_long_as(r.seconds) for e in earlier)
        ]
        if redated:
            self.notes.append(f"Dated before {GENERATORS_SINCE} in the record, but not on the pages now: {', '.join(redated)}. Find out which is right")
        for r in earlier:
            r.absent = not self.unavailable
        self.recordings = merge([*self.recordings, *earlier])
        if self.unavailable:
            return  # nobody can say which pages are the artist's

        pages = self.pages
        lost = [r for r in self.recordings if not any(page in pages for page in r.pages)]
        if lost:
            where = " and ".join(sorted({page.link for r in lost for page in r.pages}))
            checked = ", ".join(r.title for r in lost if r.copies) or "none of them"
            self.notes.append(f"Taken out of the record: {len(lost)} from {where}, which nothing ties to this artist any more. Checked before: {checked}")
        self.recordings = [r for r in self.recordings if r not in lost]
        for r in self.recordings:
            r.pages = [page for page in r.pages if page in pages]

    def heed(self, statements: Iterable[Statement]) -> None:
        """Adds what a person has read, unless it is on a page that is not known to be this artist's.

        The last reading of a quote counts, wherever it was found: the same words do not mean two things.
        """
        read = {}
        for s in statements:
            if s.page is None or s.page in self.pages:
                read[re.sub(r"\W+", "", s.quote).casefold() or s.quote] = s
            elif not self.unavailable:
                self.notes.append(f'Neither counted nor kept: "{s.quote}" on {s.link}, because nothing ties that page to this artist')
        self.statements = list(read.values())

    def sample(self, size: int = SAMPLE) -> list[list[Recording]]:
        """The songs to check, in this order: a random one, but the same for everyone who asks.

        Each with its versions, the one to look for first. Songs that are easy to find come first. Those
        from before the generators are left out, and so are those that nobody can get hold of.
        """
        chosen = []
        for name, versions in songs(self.recordings).items():
            if any(r.older for r in versions):
                continue
            there = [r for r in versions if not r.absent and (r.seconds is None or r.seconds >= SHORTEST)]
            if there or any(copy.generated is not None for r in versions for copy in r.copies):
                chosen.append((min(map(_hard_to_find, versions)), sha256(name.encode()).digest(), _best_first(there or versions)))
        return [versions for *_, versions in sorted(chosen, key=lambda song: song[:2])[:size]]


def _first(pages: Iterable[Page]) -> dict[str, str]:
    """The ID of the first page on each platform."""
    ids: dict[str, str] = {}
    for page in pages:
        ids.setdefault(page.platform, page.id)
    return ids


def _hard_to_find(r: Recording) -> int:
    """0: in the store that everyone gets the songs of. 1: in another one. 2: nobody knows where."""
    return 0 if f".com/{STORE}/" in (r.link or "") else 1 if r.link else 2


def _best_first(versions: list[Recording]) -> list[Recording]:
    """The first release of a song that is easy to find, before remixes and other versions."""
    return sorted(versions, key=lambda r: (_hard_to_find(r), r.released or "9999", len(r.title), r.title))


def resolve(links: Iterable[str], known: Iterable[Tie] = (), same_artist: bool = False, unavailable: dict[str, str] | None = None) -> Artist:
    """The artist behind these links. Raises LinkError if they do not lead to one.

    `known` ties are from records. `same_artist` says that a person has compared the pages behind the links.
    `unavailable` has the sources that could not be read a moment ago. They are not asked again, and others are added.
    """
    artist = Artist(list(dict.fromkeys(sorted(map(parse, links)))), ties=list(known), unavailable={} if unavailable is None else unavailable)
    if same_artist:
        artist.tie(PERSON, artist.given)

    found: dict[Page, _List] = {}
    owners = _Owners()
    before = None
    while (artist.pages, artist.called) != before:  # each of them can add a page or a name that another one knows
        before = artist.pages, artist.called
        _read_apple(artist, found, artist.pages)
        if "MusicBrainz" not in artist.unavailable:
            with artist.reading("MusicBrainz"):
                _musicbrainz(artist, owners, found)
        if "Soul Over AI" not in artist.unavailable:
            with artist.reading("Soul Over AI"):
                _soul_over_ai(artist, found)
    if artist.entry and "MusicBrainz" not in artist.unavailable:
        with artist.reading("MusicBrainz"):
            found[Page("musicbrainz", artist.entry["id"])] = _musicbrainz_recordings(artist.entry["id"])
    pages = artist.pages
    read = {page: found[page] for page in pages if page in found}  # Apple's titles before MusicBrainz'

    for one, other in combinations(read, 2):
        if other not in artist.reach([one]) and in_common(read[one].recordings, read[other].recordings) >= IN_COMMON:
            artist.tie("songs in common", [one, other])
    if "loved.music" not in artist.unavailable:
        with artist.reading("loved.music"):
            _loved_music(artist, read)
    if not artist.unavailable:
        _compare(artist)
    artist.notes += _doubts(artist, owners)

    artist.recordings = merge(r for some in read.values() for r in some.recordings)
    artist.missing = list(dict.fromkeys(some.missing for some in read.values() if some.missing))
    if not any(page.platform == "apple" for page in pages):
        artist.missing.append("no page on Apple Music is known to be this artist's")
    return artist


def _compare(artist: Artist) -> None:
    """Raises LinkError if nothing shows that the links are one artist's."""
    if pages := artist.to_compare:
        raise LinkError(
            f"nothing shows that {' and '.join(page.link for page in pages)} belong to the same artist. Compare them. "
            "If they do, give them with --same-artist. If not, give one of them, or if a record ties them, take that out of it"
        )


def _doubts(artist: Artist, owners: _Owners) -> Iterator[str]:
    """What a person has to find out about the pages: whose they are where the sources disagree."""
    for page in sorted(artist.somebody_elses):
        yield f"{page.link} was not used, because MusicBrainz has it as a page of {_some(owners[page].values(), ' and ')}"
    if artist.entry and (about := re.search(r".*\bA\.?I\b.*", artist.entry.get("disambiguation") or "")):
        yield f'MusicBrainz describes this artist as "{about[0]}"'

    pages = {*artist.pages, *artist.left_out}
    for entry in lists.soul_over_ai() if "Soul Over AI" not in artist.unavailable else ():
        if entry not in artist.listings and any(page in pages for page in entry.pages):
            yield _close(entry, pages)
        for page in entry.pages if entry in artist.listings else ():
            if not _fits(artist, page, entry.name):
                yield f"Soul Over AI has {page.link} as a page of {entry.name}, but Apple Music calls that artist {artist.names[page]}. Find out which is right"
    if len({plain(name) for name, _ in artist.called}) > 1:
        names = "; ".join(f"{name} ({where})" for name, where in artist.called)
        yield f"Not the same name everywhere: {names}. Find out whether that is one artist"


def _some(names: Iterable[str], between: str) -> str:
    """The first of these names. A label's channel can have a hundred artists."""
    names = list(names)
    return between.join(names[:MANY]) + (f"{between}{len(names) - MANY} more" if len(names) > MANY else "")


# ---------- the lists ----------


def _soul_over_ai(artist: Artist, found: dict[Page, _List]) -> None:
    """The artist's entry in this list, and the pages it has for them.

    Not a page that Apple has under another name, or that MusicBrainz has for an artist who is not the one in the list.
    """
    entries = [entry for entry in lists.soul_over_ai() if artist.is_listed(entry)]
    if len(entries) > 1 and not any(page.platform == "spotify" for page in artist.pages):
        choices = _some((f"{entry.name} {entry.pages[0].link}" for entry in entries), "; ")
        raise LinkError(f"several artists share this page. Add the link of the one you mean: {choices}")
    entered = Artist(_pages(artist.entry), artist.names) if artist.entry else Artist()
    for entry in entries:
        if entry not in artist.listings:
            artist.listings.append(entry)
            _read_apple(artist, found, entry.pages)
            theirs = {} if entered.is_meant([entry.name], entry.pages) else entered.pages
            artist.tie("Soul Over AI", [page for page in entry.pages if page not in theirs and _fits(artist, page, entry.name)])


def _close(entry: lists.Listing, pages: Collection[Page]) -> str:
    """For a person: an entry with one of these pages that is not known to be about this artist."""
    shared = [page.link for page in entry.pages if page in pages]
    who = " ".join([entry.name, *(page.link for page in entry.pages[:1] if page.link not in shared)])
    return f"{entry.source} has {' and '.join(shared)} as a page of {who}. Find out whether that is this artist"


def _fits(artist: Artist, page: Page, name: str) -> bool:
    """Whether Apple has the page under this name, as far as that is known."""
    return plain(artist.names.get(page, name)) == plain(name)


def _loved_music(artist: Artist, read: dict[Page, _List]) -> None:
    """The artist's entries in this list, by their Spotify pages.

    If nothing else ties such a page to the others, the name does, which `is_listed` compares, together with a
    song that has the same title and the same date or ISRC.
    """
    theirs = [page for page in artist.pages if page.platform == "spotify"]
    if not theirs:
        return  # it is a large file
    entries = [entry for entry in lists.loved_music() if entry.pages[0] in theirs]
    artist.notes += [_close(entry, theirs) for entry in entries if not artist.is_listed(entry)]
    for entry in filter(artist.is_listed, entries):
        artist.listings.append(entry)
        (spotify,) = entry.pages
        named = {(plain(track["title"]), track[key]) for track in entry.recordings for key in ("isrc", "released")}
        for page, some in read.items():
            here = {(plain(r.title), key) for r in some.recordings for key in (r.released, *r.isrcs) if key and len(key) >= len("2024-05-17")}
            if named & here and page not in artist.reach([spotify]):
                artist.tie("loved.music", [spotify, page])


# ---------- Apple ----------


class _List(NamedTuple):
    """The recordings on a page."""

    recordings: list[Recording]
    missing: str | None = None  # why there may be more


def _is_out(released: str | None) -> bool:
    """Whether something with this date is out. What has no date never came out, or not yet."""
    return released is not None and released <= datetime.now(UTC).date().isoformat()


def _read_apple(artist: Artist, found: dict[Page, _List], pages: Iterable[Page]) -> None:
    """Adds the songs on those of the pages that are Apple's, and who they are by."""
    for page in pages:
        if page.platform == "apple" and page not in found and "Apple Music" not in artist.unavailable:
            with artist.reading("Apple Music"):
                name, found[page] = _apple(page)
                if name:
                    artist.names[page] = name


def _apple(page: Page) -> tuple[str | None, _List]:
    """The name and the songs on an Apple page, in the store that everyone gets and in the link's.

    Each store can have songs that others lack. And of an artist with more than Apple gives out, each gives
    out different ones: if only the link's store counted, whoever chose it would choose the sample.
    """
    name, recordings, missing = None, [], None
    stores = list(dict.fromkeys((STORE, page.store)))
    for store in stores:
        query = {"id": page.id, "entity": "song", "limit": APPLE_LIMIT, "country": store}
        # A link can name a store that does not exist. Apple's site shows the American one then
        answer = web.look_up(f"{APPLE}/lookup", query, forms.Apple, nothing=() if store == STORE else (400,))
        rows = answer["results"] if answer else []
        owner = next((row for row in rows if row.get("wrapperType") == "artist" and row.get("artistName")), None)
        if owner is None:
            continue
        name = name or owner["artistName"]
        tracks = [row for row in rows if row.get("wrapperType") == "track" and row.get("trackName")]
        recordings += [
            Recording(
                title=row["trackName"],
                released=known_date((row.get("releaseDate") or "")[:10]),
                seconds=row["trackTimeMillis"] / 1000 if row.get("trackTimeMillis") else None,
                link=(row.get("trackViewUrl") or "").removesuffix("&uo=4") or None,
                pages=[page],
                late=min(int(page.id), row.get("collectionId") or 0) >= LATE,
            )
            for row in tracks
            if row.get("artistId") == owner.get("artistId")  # not songs that only feature the artist
        ]
        if len(tracks) >= APPLE_LIMIT:
            missing = f"Apple gives out {APPLE_LIMIT} songs at most"
    if name is None:
        missing = f"Apple has no artist {page.id} in its {' or '.join(stores)} store"
    return name, _List([r for r in recordings if _is_out(r.released)], missing)


# ---------- MusicBrainz ----------

# MusicBrainz keeps Apple links as they were copied: with a country, and on either host. These are the usual countries
APPLE_STORES = [
    "us", "gb", "ca", "au", "nz", "ie", "de", "at", "ch", "fr", "be", "nl", "it", "es", "pt", "se", "no", "dk", "fi", "pl",
    "il", "za", "ng", "in", "my", "jp", "kr", "br", "mx",
]  # fmt: skip


def _addresses(page: Page) -> list[str]:
    """The forms in which MusicBrainz may have this page."""
    if page.platform == "apple":
        countries = [*(f"/{store}" for store in dict.fromkeys((page.store, *APPLE_STORES))), ""]
        return [f"https://{host}.apple.com{country}/artist/{prefix}{page.id}" for host, prefix in (("music", ""), ("itunes", "id")) for country in countries]
    if page.platform == "youtube":
        spelled = dict.fromkeys((page.link, Page(*str(page).split(" ", 1)).link))  # a handle as it was given, and in small letters
        return [link.replace("//www.", f"//{host}.") for link in spelled for host in ("www", "music")]
    return [page.link]


class _Owners(dict[Page, dict[str, str]]):
    """The MusicBrainz artists that each page belongs to, as ID -> who that is. Every page is asked for once."""

    def __init__(self) -> None:
        super().__init__()
        self.entries: dict[str, forms.Entry] = {}
        self.names: dict[str, str] = {}

    def ask(self, pages: Iterable[Page]) -> None:
        new = [page for page in dict.fromkeys(pages) if page not in self]
        self.update({page: {} for page in new})
        addresses: dict[str, None] = {}
        for page in new:
            if page.platform != "musicbrainz":
                addresses |= dict.fromkeys(_addresses(page))
            elif entry := web.look_up(f"{MUSICBRAINZ}/artist/{page.id}", {"inc": "url-rels+artist-rels+event-rels", "fmt": "json"}, forms.Entry, (400, 404)):
                self.entries[page.id] = self.entries[entry["id"]] = entry  # another ID than the page's, if the entry was merged into that one
                self._add(page, entry)
        for some in batched(addresses, 60):  # more would make the address of the call too long
            query = [*(("resource", address) for address in some), ("inc", "artist-rels"), ("fmt", "json")]
            answer = web.look_up(f"{MUSICBRAINZ}/url", query, forms.SeveralOwned | forms.Owned) or {"urls": []}
            for url in answer.get("urls", [answer]):
                for relation in url["relations"]:
                    self._add(parse(url["resource"]), relation["artist"])

    def _add(self, page: Page, who: forms.Named) -> None:
        self.names[who["id"]] = who["name"]
        about = f" ({who['disambiguation']})" if who.get("disambiguation") else ""
        self[page][who["id"]] = f"{who['name']}{about} https://musicbrainz.org/artist/{who['id']}"

    def entry(self, mbid: str) -> forms.Entry:
        """The entry of an artist whom MusicBrainz has on a page."""
        self.ask([Page("musicbrainz", mbid)])
        if mbid not in self.entries:
            raise web.Unreadable(f"it has artist {mbid} on a page, but no entry of theirs")
        return self.entries[mbid]


def _musicbrainz(artist: Artist, owners: _Owners, found: dict[Page, _List]) -> None:
    """Finds the artist in MusicBrainz, adds the pages it has for them, and leaves out those that it has for somebody else.

    A page that it has for several artists identifies none of them.
    """
    artist.left_out, artist.somebody_elses = set(), set()  # who somebody else is can change once the artist is found
    owners.ask(artist.pages)
    if artist.entry is None and (mbid := _find(artist, owners, found)):
        artist.entry = entry = owners.entry(mbid)
        artist.names[Page("musicbrainz", entry["id"])] = entry["name"]
        earlier = [old for old in owners if old.platform == "musicbrainz" and entry["id"] in owners[old]]
        artist.tie("MusicBrainz", [*earlier, *_pages(entry)])
        owners.ask(artist.pages)
    own = artist.entry["id"] if artist.entry else ""
    others = {page: {who for mbid, who in owners[page].items() if mbid != own} for page in artist.pages}
    artist.left_out = {page for page in others if others[page]}
    artist.somebody_elses = {page for page in artist.left_out if own not in owners[page]}
    shared = [page for page in others if own in owners[page] and page.platform != "youtube"]  # the artists of a label can share a channel
    artist.others = sorted({who for page in shared for who in others[page]})


def _pages(entry: forms.Entry) -> list[Page]:
    """The pages that MusicBrainz has for an artist, its own first."""
    pages = [Page("musicbrainz", entry["id"])]
    for relation in entry["relations"]:
        if relation["target-type"] == "url":
            with contextlib.suppress(LinkError):
                pages.append(parse(relation["url"]["resource"]))
    return pages


def _find(artist: Artist, owners: _Owners, found: dict[Page, _List]) -> str | None:
    """The artist's MusicBrainz ID: by the links, by the pages that are tied to them for good, or by those that a list has."""
    if gone := [page.id for page in artist.given if page.platform == "musicbrainz" and not owners[page]]:
        raise LinkError(f"MusicBrainz has no artist {gone[0]}")
    given = [page for page in artist.given if owners[page]]
    if given and not _shared(owners, given):
        who = "; ".join(f"{page.link} to {_some(owners[page].values(), ' and ')}" for page in given)
        raise LinkError(f"according to MusicBrainz, these links belong to different artists: {who}")
    for pages in (given, artist.reach(artist.given, [tie for tie in artist.ties if tie.lasting])):
        if len(shared := _shared(owners, pages)) == 1:
            return shared.pop()
    if given and given == artist.given:
        choices = _some(sorted(owners[given[0]][mbid] for mbid in _shared(owners, given)), "; ")
        raise LinkError(f"several artists share this page. Add the link of the one you mean: {choices}")
    if not artist.called:
        return None  # a list may know the name
    listed = sorted({mbid for page in artist.pages for mbid in owners[page]})
    if len(listed) > MANY:
        theirs = {mbid for page in artist.pages if page.platform == "spotify" for mbid in owners[page]}
        listed = [mbid for mbid in listed if mbid in theirs or artist.is_called(owners.names[mbid])]
    meant = []
    for mbid in listed:
        entry = owners.entry(mbid)
        pages = _pages(entry)
        _read_apple(artist, found, pages)
        if artist.is_meant([entry["name"], *(artist.names[page] for page in pages if page in artist.names)], pages):
            meant.append(mbid)
    return meant[0] if len(meant) == 1 else None


def _shared(owners: _Owners, pages: Iterable[Page]) -> set[str]:
    """Who has all of these pages, except for those that MusicBrainz does not know."""
    known = [set(owners[page]) for page in pages if owners[page]]
    return set.intersection(*known) if known else set()


def _musicbrainz_recordings(mbid: str) -> _List:
    """The first hundred recordings MusicBrainz has for an artist, with their ISRCs. Not those on which they are a guest."""
    query = {"artist": mbid, "inc": "isrcs+artist-credits", "limit": MUSICBRAINZ_LIMIT, "fmt": "json"}
    answer = web.get(f"{MUSICBRAINZ}/recording", query, form=forms.MusicBrainzRecordings)
    recordings = [
        Recording(
            title=row["title"],
            released=known_date(row.get("first-release-date")),
            seconds=row["length"] / 1000 if row.get("length") else None,
            isrcs=sorted(row.get("isrcs") or []),
            pages=[Page("musicbrainz", mbid)],
        )
        for row in answer["recordings"]
        if [credit["artist"]["id"] for credit in row["artist-credit"]][:1] == [mbid]
    ]
    total = answer["recording-count"]
    cut_off = f"only {MUSICBRAINZ_LIMIT} of the {total} recordings in MusicBrainz were read" if total > MUSICBRAINZ_LIMIT else None
    return _List([r for r in recordings if _is_out(r.released)], cut_off)


# ---------- names ----------


def candidates(name: str) -> list[dict[str, str]]:
    """Artists with this or a similar name on Apple. A name is shared, so someone has to pick one."""
    rows = web.get(f"{APPLE}/search", {"term": name, "entity": "musicArtist", "limit": 10}, form=forms.Apple)["results"]
    return [
        {"name": row["artistName"], "genre": row.get("primaryGenreName") or "", "link": Page("apple", str(row["artistId"])).link}
        for row in rows
        if row.get("artistName") and row.get("artistId")
    ]
