"""The answer for somebody who submits an artist: a name, and maybe links and notes. meme-engine-web shows it.

It rests on public sources alone, because nobody submits audio this way. Whoever submits can be anyone. So
nothing they say counts, not even that two pages belong together. Only their links are used, and a verdict has
to hold for each of them.
"""

from __future__ import annotations

import contextlib
import logging
import re
import unicodedata
from collections.abc import Callable, Collection, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import cache
from itertools import islice
from typing import Any

from . import lists, report, web
from .pages import PLATFORMS, LinkError, Page, is_link, parse
from .recordings import letters
from .report import Section
from .resolve import Artist, candidates, reading, resolve
from .rule import Answer, decide

logger = logging.getLogger(__name__)

MOST = 5  # pages, and artists with the same name. Each takes a few seconds
TIME = 180  # seconds for all of them. meme-engine-web waits five minutes, and GitHub needs some of that
WITH_AUDIO = "https://github.com/Meme-Theory/claudio-investigator#investigate-an-artist"

# What people write in one way or the other: one space, apostrophe, full stop or hyphen, or ". " as in "Mr. Name"
ONE = re.compile(r"(?<![ '.-])(?:\. |[ '.-])(?![ '.-])")
# Other forms of these signs, and what reads like several of them. Not the ones that cannot be seen, or that turn the
# text around them, as some hyphens do
ALIKE = str.maketrans(
    {"\u2026": "..."}
    | dict.fromkeys("\u00a0\u3000", " ")
    | dict.fromkeys("\u2018\u2019`\u00b4\"\u201c\u201d", "'")
    | dict.fromkeys("\u2010\u2011", "-")
    | dict.fromkeys("\u2013\u2014", " - ")
)

Row = dict[str, str]


@dataclass
class Found:
    """What public sources say about whoever is behind one or more pages."""

    who: str
    says: str
    verdict: Answer | None = None  # None: there is none under the name that was submitted
    since: str | None = None  # see rule.Decision
    pages: Collection[Page] = ()  # theirs, or the one that leads to nobody
    evidence: list[Row] = field(default_factory=list)

    def __str__(self) -> str:
        return f"{self.who}: {self.says}."


def answer(name: str, links: Mapping[str, str], notes: str = "") -> dict[str, Any]:
    """In the form that docs/SPEC.md describes under "Contract with meme-engine-web". `links` has what was typed, by field."""
    pages, unusable, remarks = _submitted(links, notes)
    down: dict[str, str] = {}  # source -> why it could not be read
    with web.within(TIME):
        looked_up = _together(name, pages[:MOST], down)
        nobody = not any(x.verdict for x in looked_up)
        namesakes, more = _with_this_name(name, {page for x in looked_up for page in x.pages}, down) if nobody else ([], [])
    for source, why in down.items():
        logger.warning("%s could not be read: %s", source, why)

    found = [*looked_up, *(Found(page.link, f"not looked up, because {MOST} pages are the most") for page in pages[MOST:]), *unusable]
    values = {x.verdict.value if x.verdict else None for x in found}
    stands = len(values) == 1 and None not in values and not down

    text = ["Nothing shows that these pages belong to the same artist, so each was looked up by itself."] if len(looked_up) > 1 else []
    text += map(str, found)
    if nobody:
        text.append("A name alone gets no verdict, because artists share names. Submit it again with a link to the artist's page.")
        if namesakes:
            text += ["Found under this name:", *map(str, namesakes)]
    else:
        if len(values) > 1:
            text.append("A verdict has to hold for all of the links. Submit one of them alone to get its own.")
        text.append(f"No audio was checked. Whoever has files of the songs can do that: {WITH_AUDIO}")
    if down:
        more.append(f"{' and '.join(down)} could not be read, so there is no verdict. Submit this again later")
    text += (f"Please note: {remark}." for remark in [*remarks, *more])

    evidence = [row for x in found for row in ([_row(x.who, x.says, counted=x.verdict is not None)] if len(found) > 1 else []) + x.evidence]
    return {
        "artist": name,
        "verdict": {
            "verdict": values.pop() if stands else "unclear",
            "confidence": None,
            "markers": [],
            "evidence": evidence + [_row(x.who, x.says, counted=False) for x in namesakes],
            "reasoning": "\n".join(map(_one_line, text)),
        },
        "since": max((x.since for x in found if x.since), default=None) if stands else None,
        "budget": {"iterations": 0, "usd_spent": 0},  # there is no language model
        "completed_at": datetime.now(UTC).isoformat(),
    }


def _row(source: str, finding: str, counted: bool) -> Row:
    return {"source": _one_line(source), "finding": _one_line(finding), "weight": "counted" if counted else "not counted"}


def _one_line(text: str) -> str:
    """Names and titles can contain line breaks."""
    return " ".join(text.splitlines())


# ---------- what was submitted ----------


def _submitted(links: Mapping[str, str], notes: str) -> tuple[list[Page], list[Found], list[str]]:
    """The artist pages in the fields and in the notes, the fields with something else, and a remark on the notes.

    Nothing of the rest is repeated, or anybody could have this program say what they like.
    """
    pages, unusable, in_notes = [], [], []
    for name, link in links.items():
        if link := link.strip():
            try:
                pages.append(parse(link))
            except LinkError:
                unusable.append(Found(f"The link for {name}", f"this is not the address of an artist page on {', '.join(PLATFORMS)}"))
    for word in filter(is_link, re.split(r"""[\s<>()\[\]"',;|]+""", notes)):
        with contextlib.suppress(LinkError):
            in_notes.append(parse(word.rstrip(".:!?*")))
    remarks = ["only links to artist pages are taken from the notes, and there are none"] if notes.strip() and not in_notes else []
    return list(dict.fromkeys([*pages, *in_notes])), unusable, remarks


def _is(typed: str, called: str) -> bool:
    """Whether what was typed is this name. The verdict is shown under it, so it must not read as another one.

    Capitals make no difference, nor does ONE sign between two letters or at the ends. Accents on Latin letters and
    symbols of the name can be left out. But nothing else can be added, and no sign next to another: a symbol can stand
    for a letter, a character that nobody sees can turn the text around, a long gap can push the rest out of sight, and
    "Some - Name" reads as a song.
    """
    typed = typed.strip().removeprefix("\u200e")  # some programs put this mark in front of whatever is copied from them
    if typed == called.strip():
        return True
    said = ONE.sub("", _signs(typed.replace("  ", " ")))  # a page shows two spaces as one
    return any(_spelled(said) == _spelled(name) != "" and _is_part(said, name) for name in _written(called))


@cache
def _written(called: str) -> set[str]:
    """The signs of an artist's name, as it is, with plain letters instead of fancy ones, and without capitals."""
    forms = {called, unicodedata.normalize("NFKC", called)}
    return {_signs(form) for form in forms | {form.lower() for form in forms}}


@cache
def _signs(name: str) -> str:
    """A name in small letters, with each accent as a sign of its own.

    A capital "I" inside a word stays one, because it reads as a small "l". Unless all of the word is in capitals.
    """
    words = re.split("([ '.-])", name.translate(ALIKE))
    small = (word.lower() if word.isupper() else word[:1].lower() + "I".join(map(str.lower, word[1:].split("I"))) for word in words)
    return unicodedata.normalize("NFD", "".join(small))


@cache
def _spelled(signs: str) -> str:
    """The letters and numbers of a name. Without accents on Latin letters. In other scripts, an accent makes another letter."""
    return letters(re.sub("([a-z])[\u0300-\u036f]+", r"\1", signs))


def _is_part(some: str, whole: str) -> bool:
    """Whether the characters of one text are in the other, in the same order."""
    rest = iter(whole)
    return all(c in rest for c in some)


# ---------- what is known of them ----------


def _together(name: str, pages: list[Page], down: dict[str, str]) -> list[Found]:
    """The artist with these pages. If nothing shows that they are one artist's, whoever is behind each of them."""
    if len(pages) > 1:
        with contextlib.suppress(LinkError):
            artist = resolve([page.link for page in pages], unavailable=down)
            if not artist.to_compare and artist.somebody_elses.isdisjoint(pages):
                return [_about(name, artist)]
    return list(_each(name, pages, set(), down))


def _each(name: str, pages: list[Page], seen: set[Page], down: dict[str, str]) -> Iterator[Found]:
    """Whoever is behind each of these pages, once if they are behind several. `seen` are pages of those already named."""
    for page in pages:
        if page not in seen:
            try:
                found = _about(name, resolve([page.link], unavailable=down))
            except LinkError as e:
                found = Found(page.link, str(e), pages=[page])
            seen.update(found.pages)
            yield found


def _about(name: str, artist: Artist) -> Found:
    """What is known of an artist, with a verdict if the name is theirs."""
    decision = decide(artist, [])
    words = report.own_words(artist, decision)
    for failed in (w.line for w in words if w.failed):
        logger.warning(failed)
    evidence = [_row(w.source, w.line, counted=False) for w in words]

    links = " and ".join(page.link for page in artist.given if page in artist.pages) or min(artist.pages).link
    names = sorted((called for called, _ in artist.called), key=lambda called: not _is(name, called))
    if not artist.unavailable:
        if not names:
            return Found(links, "nothing is known about this page", pages=artist.pages, evidence=evidence)
        if not _is(name, names[0]):
            return Found(links, f"this is {names[0]}. Submit it under exactly that name", pages=artist.pages)
        if artist.listings and not any(_is(name, x.name) for x in artist.listings):
            listed = artist.listings[0]
            return Found(links, f"{listed.source} has this artist as {listed.name}. Submit it under exactly that name", pages=artist.pages)

    evidence = [*(_row(question, found, counted=True) for question, found in report.answers(decision)), *evidence]
    for section in [*report.sections(artist, decision), Section("The artist", report.about(artist))]:
        evidence += [_row(section.title, line, section.counted) for line in section.lines]
    says = f"{decision.verdict.value}, {decision.verdict.because}"
    if shared := [page.link for page in artist.given if page not in artist.pages]:
        says += f". Other artists share {' and '.join(shared)}, so nothing there counts"
    who = f"{names[0]} ({links}, {report.catalogue(artist)})" if names else links
    return Found(who, says, decision.verdict, decision.since, artist.pages, evidence)


def _with_this_name(name: str, seen: set[Page], down: dict[str, str]) -> tuple[list[Found], list[str]]:
    """Who else the lists and Apple Music have under this name, and what the submitter should know about the search."""
    sources: dict[str, Callable[[], list[tuple[str, Page]]]] = {
        "Soul Over AI": lambda: [(entry.name, entry.pages[0]) for entry in lists.soul_over_ai()],
        "loved.music": lambda: [(entry.name, entry.pages[0]) for entry in lists.loved_music()],
        "Apple Music": lambda: [(row["name"], parse(row["link"])) for row in candidates(name)],
    }
    entries: dict[str, list[tuple[str, Page]]] = {}
    for source, read in sources.items():
        if source not in down:
            with reading(source, down):
                entries[source] = read()
    pages = [page for some in entries.values() for called, page in some if _is(name, called)]
    found = list(islice(_each(name, pages, seen, down), MOST + 1))
    remarks = [f"more than {MOST} artists have this name"] if len(found) > MOST else []
    if not pages and not down:
        remarks.append("neither Apple Music's search nor the lists of AI artists have anyone with exactly this name")
    similar = [f"{called} {page.link}" for called, page in entries.get("Apple Music", ())[:MOST]]
    if not pages and similar:
        remarks.append(f"similar names on Apple Music: {', '.join(similar)}")
    return found[:MOST], remarks
