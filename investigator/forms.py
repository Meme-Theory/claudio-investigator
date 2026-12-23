"""What the program uses of each service's answers. An answer in another form counts as a source that cannot be read: see web.py.

Whatever the program can do without is optional, and can be null.
"""

from __future__ import annotations

from typing import Annotated, Literal, NotRequired, TypedDict

from pydantic import Field

# ---------- Apple ----------

AppleID = Annotated[int, Field(gt=0, lt=10**18)]


class AppleRow(TypedDict, total=False):
    """An artist or a song, as `wrapperType` says. Or an album, because albums have numbers of the same kind."""

    wrapperType: str | None
    artistId: AppleID | None
    artistName: str | None
    primaryGenreName: str | None
    trackName: str | None
    trackTimeMillis: int | None
    trackViewUrl: str | None
    releaseDate: str | None
    collectionId: int | None


class Apple(TypedDict):
    results: list[AppleRow]


# ---------- MusicBrainz ----------

MusicBrainzID = Annotated[str, Field(pattern=r"^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$")]


class Somebody(TypedDict):
    id: MusicBrainzID


class Named(Somebody):
    name: str
    disambiguation: NotRequired[str | None]


class Dates(TypedDict, total=False):
    begin: str | None
    end: str | None


class Address(TypedDict):
    resource: str


Event = TypedDict("Event", {"id": str, "life-span": NotRequired[Dates | None]})

# What an artist or an address is linked to, and as what
ToAddress = TypedDict("ToAddress", {"target-type": Literal["url"], "url": Address})
ToEvent = TypedDict("ToEvent", {"target-type": Literal["event"], "type": str, "event": Event})
ToArtist = TypedDict(
    "ToArtist",
    {"target-type": Literal["artist"], "type": str, "artist": Named, "begin": NotRequired[str | None], "end": NotRequired[str | None]},
)
Relation = Annotated[ToAddress | ToEvent | ToArtist, Field(discriminator="target-type")]


class Entry(Named):
    """An artist."""

    relations: list[Relation]


class Owned(Address):
    """The address of a page, and the artists that it belongs to."""

    relations: list[ToArtist]


class SeveralOwned(TypedDict):
    urls: list[Owned]


class Credit(TypedDict):
    artist: Somebody


MusicBrainzRow = TypedDict(
    "MusicBrainzRow",
    {
        "title": str,
        "first-release-date": NotRequired[str | None],
        "length": NotRequired[int | None],
        "isrcs": NotRequired[list[str] | None],
        "artist-credit": list[Credit],
    },
)
MusicBrainzRecordings = TypedDict("MusicBrainzRecordings", {"recording-count": int, "recordings": list[MusicBrainzRow]})


# ---------- loved.music ----------


class Track(TypedDict, total=False):
    title: str | None
    isrc: str | None
    releaseDate: str | None


class SpotifyPage(TypedDict, total=False):
    artistId: str | None


class Act(TypedDict, total=False):
    name: str | None
    spotify: SpotifyPage | None
    verifiedAt: str | None
    tracks: list[Track] | None


class LovedMusic(TypedDict):
    artists: list[Act]


# ---------- YouTube ----------


class Snippet(TypedDict):
    description: str


class Channel(TypedDict):
    snippet: Snippet


class Channels(TypedDict, total=False):
    items: list[Channel]
