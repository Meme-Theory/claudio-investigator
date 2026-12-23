"""What is shown of an investigation, on the command line and on the page of meme-engine-web."""

from __future__ import annotations

from collections.abc import Collection, Iterable
from typing import NamedTuple

from .recordings import GENERATORS_SINCE, Recording, songs
from .resolve import Artist
from .rule import Decision
from .statements import Words, to_read

QUESTIONS = {
    "generated": "Was the audio generated?",
    "disclosed": "Is that disclosed?",
    "page": "Is this page the artist's own?",
    "performer": "Is there a real performer?",
}


class Section(NamedTuple):
    title: str
    lines: list[str]
    counted: bool = False  # whether the verdict rests on it


def about(artist: Artist) -> list[str]:
    """The artist's pages, each with what shows that it is theirs, and which recordings are known."""
    more = f". There can be more: {'; '.join(artist.missing)}" if artist.missing else ""
    return [*(f"{page.link} ({because})" for page, because in artist.pages.items()), catalogue(artist) + more]


def catalogue(artist: Artist) -> str:
    recordings, by_song = artist.recordings, songs(artist.recordings)
    if not recordings:
        return "no list of recordings"
    out = "1 song" if len(by_song) == 1 else f"{len(by_song)} songs"
    if len(recordings) > len(by_song):
        out += f" in {len(recordings)} versions"
    if years := sorted(r.released[:4] for r in recordings if r.released):
        out += f" from {years[0]}" if years[0] == years[-1] else f" from {years[0]} to {years[-1]}"
    if older := sum(any(r.older for r in versions) for versions in by_song.values()):
        out += f", {older} of them from before {GENERATORS_SINCE}"
    return out


def answers(decision: Decision) -> list[tuple[str, str]]:
    found = [(question, getattr(decision, name)) for name, question in QUESTIONS.items()]
    return [(question, f"{answer.value} ({answer.because})") for question, answer in found]


def sections(artist: Artist, decision: Decision, files: Iterable[Section] = (), checked: Collection[Recording] = ()) -> list[Section]:
    """Everything else there is to say. `files` is about the files, and `checked` are the recordings that need no other copy."""
    found = [
        Section("Could not be read. Run this again later", [f"{source}: {why}" for source, why in artist.unavailable.items()]),
        *files,
        Section("Known lists", [f"{x.source}, since {x.since}: {x.says} ({x.link}, CC BY 4.0)" for x in artist.listings], counted=True),
    ]
    if "spotify" not in artist.ids:
        found.append(Section("Not looked up", ["loved.music lists artists by their Spotify page, and none is known to be this artist's"]))
    found.append(Section("For a person", decision.for_a_person))
    if decision.generated.value in ("not enough audio", "unclear", "some releases"):
        open_ones = [versions[0] for versions in artist.sample() if not any(r in checked for r in versions)]
        found.append(Section("Songs to check, in this order", [f"{line(r)}  {r.link or ''}".rstrip() for r in open_ones]))
    return [section for section in found if section.lines]


def own_words(artist: Artist, decision: Decision) -> list[Words]:
    """What the artist's pages say about them, if it is open whether they use AI and nothing documents a performer."""
    return to_read(artist.pages) if decision.disclosed.value == "none found" and decision.performer.value != "documented" else []


def line(r: Recording) -> str:
    length = f"{int(r.seconds // 60)}:{int(r.seconds % 60):02d}" if r.seconds else "?:??"
    doubt = " (date disputed)" if r.date_disputed else ""
    absent = " (not in the lists now)" if r.absent else ""
    return f"{r.released or 'no date':10s}  {length:>5s}  {r.title}{doubt}{absent}"
