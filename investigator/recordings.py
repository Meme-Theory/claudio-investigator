"""Recordings: which are the same, which are versions of one song, and which one a file is a copy of."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from functools import cache
from typing import TYPE_CHECKING

from .pages import Page

if TYPE_CHECKING:
    from .record import Evidence

GENERATORS_SINCE = 2023  # no generator the audio check knows was available before
SAME_LENGTH = 3  # seconds. Copies differ in the silence at the ends


# ---------- titles ----------

# Words for another version of the same song, and numbers that make it another song: "(Part 2)"
VERSION = re.compile(r"\b(?:live|version|edit|(?:re)?mix(?:ed)?|remaster(?:ed)?|demo|acoustic|instrumental|karaoke|slowed|sped|extended|radio|take|session)s?\b")
NUMBERED = re.compile(r"\b\d{1,3}\b|\b[ivx]+$")


def _normal(title: str) -> str:
    """Lower case, without "(feat. Somebody)"."""
    title = unicodedata.normalize("NFKC", title).casefold()
    return re.sub(r"[(\[](?:feat|ft|featuring|with)\b[^)\]]*[)\]]", " ", title)


def _letters(title: str) -> str:
    """Letters and digits, with the signs that belong to letters in scripts such as Thai and Hindi. Not those of an emoji."""
    return "".join(c for c in title if unicodedata.category(c)[0] in "LMN" and not "\ufe00" <= c <= "\ufe0f")


@cache
def plain(title: str) -> str:
    """A title reduced to its letters and digits, or as it is if it has none."""
    return _letters(_normal(title)) or title


@cache
def song(title: str) -> str:
    """What the versions of a song have in common: its title without "(Radio Edit)", "[Slowed]" or " - Live"."""
    kept = re.sub(r"[(\[]([^)\]]*)[)\]]", lambda m: m[0] if NUMBERED.search(m[1]) and not VERSION.search(m[1]) else " ", _normal(title))
    head, *tails = kept.split(" - ")
    return _letters(" ".join([head, *(t for t in tails if not VERSION.search(t))])) or plain(title)


def _in_a_name(name: str) -> list[str]:
    """The titles that a file name such as "02 - Artist - Title (Official Audio)" can hold."""
    parts = re.split(r"\s*[-\u2013\u2014|]+\s*", name[:200].replace("_", " "))
    runs = [" - ".join(parts[i:j]) for i in range(len(parts)) for j in range(i + 1, len(parts) + 1)]
    return [*runs, *(re.sub(r"^\d+(?:[.)]\s*|\s+)", "", run) for run in runs)]


# ---------- dates ----------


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


# ---------- recordings ----------


@dataclass(eq=False)
class Recording:
    title: str
    released: str | None = None  # the earliest date any source gives: 2024, 2024-05 or 2024-05-17
    seconds: float | None = None
    isrcs: list[str] = field(default_factory=list)
    link: str | None = None  # where to hear it
    pages: list[Page] = field(default_factory=list)  # the artist's pages that list it
    absent: bool = False  # from a record, and in none of the lists that were read now
    late: bool = False  # Apple got the album and made the artist's page after the generators came, whatever the date says
    copies: list[Evidence] = field(default_factory=list)  # what the files of it showed

    @property
    def dated_before(self) -> bool:
        """It has a date from before the generators. Distributors let anyone enter one."""
        return bool(self.released and int(self.released[:4]) < GENERATORS_SINCE)

    @property
    def date_disputed(self) -> bool:
        """Such a date, though every ISRC was issued later. Without an ISRC: though Apple got it later."""
        issued = [year for code in self.isrcs if (year := isrc_year(code))]
        return self.dated_before and (min(issued) >= GENERATORS_SINCE if issued else self.late)

    @property
    def older(self) -> bool:
        """Released before any generator the audio check knows."""
        return self.dated_before and not self.date_disputed

    def as_long_as(self, seconds: float | None) -> bool:
        """The same length, as far as both are known."""
        return seconds is None or self.seconds is None or abs(seconds - self.seconds) <= SAME_LENGTH


def merge(found: Iterable[Recording]) -> list[Recording]:
    """One entry per recording, oldest first: albums, singles and catalogues repeat them."""
    merged: dict[str, list[Recording]] = {}
    for new in found:
        alike = merged.setdefault(plain(new.title), [])
        known = next((r for r in alike if r.as_long_as(new.seconds)), None)
        if known is None:
            alike.append(new)
            continue
        known.late = all(r.late for r in (known, new) if r.dated_before)  # one source that can be believed is enough
        # Of 2025 and 2025-03-01, the one that says more
        known.released = min(filter(None, (known.released, new.released)), key=lambda d: d.ljust(10, "9"), default=None)
        known.seconds = known.seconds or new.seconds
        known.isrcs = sorted({*known.isrcs, *new.isrcs})
        known.link = known.link or new.link
        known.pages = sorted({*known.pages, *new.pages})
        known.absent = known.absent and new.absent
        known.copies = [*known.copies, *new.copies]
    return sorted((r for alike in merged.values() for r in alike), key=lambda r: (r.released or "9999", r.title, r.seconds or 0))


def find(recordings: list[Recording], title: str, seconds: float | None, isrc: str | None) -> Recording | None:
    """The recording that a file is a copy of: the same ISRC, or the same title and length.

    `title` may be a file name such as "02 - Artist - Title". If the list does not have the version that
    it names, another one of the same length will do.
    """
    if isrc and (known := next((r for r in recordings if isrc in r.isrcs), None)):
        return known
    if seconds is None:
        return None
    parts = _in_a_name(title)
    titles, same_song = set(map(plain, parts)), {song(title), *map(song, parts)}

    def rank(r: Recording) -> int | None:
        """How well the title fits, best first."""
        if plain(r.title) == plain(title):
            return 0
        if r.seconds is None:
            return None  # with no length to compare, only the whole title will do
        return 1 if plain(r.title) in titles else 2 if song(r.title) in same_song else None

    matches = [(how, abs((r.seconds or seconds) - seconds), r) for r in recordings if r.as_long_as(seconds) and (how := rank(r)) is not None]
    return min(matches, key=lambda match: match[:2])[2] if matches else None


def songs(recordings: Iterable[Recording]) -> dict[str, list[Recording]]:
    """The recordings of each song."""
    found: dict[str, list[Recording]] = {}
    for r in recordings:
        found.setdefault(song(r.title), []).append(r)
    return found


def in_common(some: list[Recording], others: list[Recording]) -> int:
    """How many titles two lists share, each with the same length."""
    timed = [(plain(r.title), r) for r in others if r.seconds]
    return len({title for r in some if r.seconds for title, other in timed if title == plain(r.title) and other.as_long_as(r.seconds)})
