"""The rule: from findings to four answers and a verdict. Plain code, no network, no language model.

It counts songs: a song in three versions counts once, however many of them were checked.
docs/SPEC.md states the rule in words and gives the measurements behind the numbers.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import NamedTuple

from .resolve import GENERATORS_SINCE, Artist, Recording, plain, songs

SAMPLED = 3  # songs chosen at random that have to be checked before the audio speaks for an artist
MARKED = 2  # songs with a generator's mark it takes to say anything about an artist ...
MARKED_SHARE = 0.1  # ... and their share of those checked, so that false alarms do not add up
BODY_OF_WORK = 5  # songs from before the generators
PROLIFIC = 20  # songs within a year by an artist who has none from before the generators


@dataclass
class Finding:
    """What the submitted copies of a recording showed."""

    recording: Recording
    generated: bool | None  # True: a fingerprint, or the generator's own label. None: could not be checked
    shows: str  # in words
    sampled: bool = False  # chosen at random, not by the submitter
    look_at: str | None = None  # something that only a person can judge


class Answer(NamedTuple):
    value: str
    because: str


@dataclass
class Decision:
    verdict: Answer
    generated: Answer
    disclosed: Answer
    page: Answer
    performer: Answer
    for_a_person: list[str] = field(default_factory=list)


def decide(artist: Artist, findings: list[Finding]) -> Decision:
    everything = songs(artist.recordings)
    older = [song for song, versions in everything.items() if any(r.older for r in versions)]
    newer = [versions for versions in everything.values() if not all(r.older for r in versions)]
    body_of_work = len(older) >= BODY_OF_WORK
    documents = _documents(artist)
    listings = artist.listings
    listed_on = " and ".join(x.source for x in listings)

    heard = [f for f in findings if f.generated is not None]
    checked = songs(f.recording for f in heard if not f.recording.older)
    marked = songs(f.recording for f in heard if not f.recording.older and f.generated)
    impossible = songs(f.recording for f in heard if f.recording.older and f.generated)
    sampled = [f for f in heard if f.sampled]
    needed = min(SAMPLED, len(newer)) or SAMPLED
    enough = len(sampled) >= needed
    clean = enough and not marked
    past = bool(older) and not newer  # there is nothing to check
    against_lists = len(marked) < MARKED_SHARE * len(sampled)  # part of the sample was checked and is clean
    rate = 0 if older else most_in_a_year(newer)
    doubtful = not body_of_work and not documents and (bool(listings) or rate >= PROLIFIC)

    # ---------- was the audio generated? ----------
    count = f"a generator's mark in {len(marked)} of {_songs(len(checked))} checked"
    # The sample speaks for the songs that came out since 2023. The older ones are clear
    share = sum(f.generated is True for f in sampled) / len(sampled) * (1 - len(older) / len(everything)) if sampled else 0.0
    if enough and share > 0.5 and len(marked) >= MARKED:
        generated = Answer("most releases", count)
    elif len(marked) >= max(MARKED, MARKED_SHARE * len(checked)):
        generated = Answer("some releases", count)
    elif marked:
        generated = Answer("unclear", f"{count}, which can be a false alarm")
    elif len(impossible) >= MARKED:
        generated = Answer("unclear", f"a generator's mark in {_songs(len(impossible))} dated before {GENERATORS_SINCE}: the dates or the check must be wrong")
    elif past:
        generated = Answer("none found", f"everything was released before {GENERATORS_SINCE}")
    elif not artist.recordings:
        generated = Answer("not enough audio", "no list of the artist's recordings to choose from")
    elif not enough:
        generated = Answer("not enough audio", f"{len(sampled)} of the {_songs(needed)} needed")
    elif doubtful:
        doubt = f"the artist is on {listed_on}" if listings else f"{_songs(rate)} came out within a year"
        generated = Answer("unclear", f"no known fingerprint in {_songs(len(checked))}, but {doubt}")
    else:
        generated = Answer("none found", f"no known fingerprint in {_songs(len(checked))}")
    several = generated.value in ("most releases", "some releases")

    # ---------- is that disclosed? ----------
    disclosed = next(
        (Answer(x.disclosed, f"{x.source}: {x.says}") for value in ("yes", "partly") for x in listings if x.disclosed == value),
        Answer("none found", "no statement by the artist in the sources read"),
    )

    # ---------- whose page is it? ----------
    if artist.others:
        page = Answer("shared", f"MusicBrainz also has there: {'; '.join(artist.others)}")
    elif several and (body_of_work or (documents and generated.value == "some releases")):
        page = Answer("mixed releases", "generated recordings on the page of a documented performer")
    elif artist.entry:
        page = Answer("own", "MusicBrainz has no other artist there")
    else:
        page = Answer("unknown", "no source says whose page this is")

    # ---------- is there a performer? ----------
    signs = [f"{_songs(len(older))} from before {GENERATORS_SINCE}", *documents] if body_of_work else documents
    performer = Answer("documented", ", ".join(signs)) if signs else Answer("unknown", "no live shows, band memberships or body of older work found")

    # ---------- the verdict: one of the five values that meme-engine-web reads ----------
    def verdict() -> Answer:
        if artist.unavailable:
            return Answer("unclear", f"{' and '.join(artist.unavailable)} could not be read, so a verdict could be wrong")
        if body_of_work:
            # Somebody made the older songs. One value cannot say "and some of the new ones are generated"
            if generated.value not in ("none found", "not enough audio") or disclosed.value != "none found":
                return Answer("unclear", f"a body of work from before {GENERATORS_SINCE}, and signs of generated releases")
            if generated.value == "none found" and documents and not listings:
                return Answer("human", f"a documented performer with a body of work from before {GENERATORS_SINCE}")
            return Answer("likely_human", f"a body of work from before {GENERATORS_SINCE}")
        if generated.value == "most releases":
            return Answer("ai", "most releases are generated")
        if disclosed.value == "yes" and not clean and not past:
            return Answer("ai", "the artist says so")
        if generated.value == "some releases":
            reason = "some releases are generated"
        elif disclosed.value == "yes":
            reason = "the artist says so, though " + (generated.because if past else "no known fingerprint was found")
        elif disclosed.value == "partly" and not clean and not past:
            reason = "the artist says that AI had a part in it"
        elif listings and generated.value != "none found" and not against_lists:
            reason = f"on the word of {listed_on}" + (f", and {count}" if marked else " alone")
        elif generated.value == "none found" and disclosed.value == "none found" and (documents or (past and not listings)):
            return Answer("likely_human", "a documented performer, and no known fingerprint" if documents else generated.because)
        elif generated.value == "unclear":
            return Answer("unclear", generated.because)
        elif past:
            return Answer("unclear", f"{generated.because}, but the artist is on {listed_on}")
        elif clean:
            return Answer("unclear", "no known fingerprint, which does not prove that a person made the recordings")
        else:
            return Answer("unclear", "nothing settles it")
        return Answer("unclear", f"{reason}, but there is a documented performer") if documents else Answer("likely_ai", reason)

    # ---------- what is left for a person ----------
    todo = [*artist.notes, *(f"{f.recording.title}: {f.look_at}" for f in findings if f.look_at)]
    if marked:
        titles = dict.fromkeys(r.title for versions in marked.values() for r in versions)
        todo.append(f"Listen, and compare the files with what is published: {', '.join(titles)}")
    if page.value == "mixed releases":
        todo.append("Find out who released the generated recordings. Other people's uploads can end up on an artist's page")
    if doubtful and clean:
        todo.append("Listen: this may be a generator the check does not know")
    done = {plain(f.recording.title) for f in heard}
    for x in listings:
        if objected := [r["title"] for r in x.recordings if plain(r["title"]) not in done]:
            todo.append(f"Check the recordings that {x.source} objects to: {', '.join(objected[:5])}")

    return Decision(verdict(), generated, disclosed, page, performer, todo)


def _songs(number: int) -> str:
    return f"{number} song" if number == 1 else f"{number} songs"


def most_in_a_year(by_song: Iterable[list[Recording]]) -> int:
    """The most songs that came out within any twelve months, by the first date of each."""
    dates = ([r.released for r in versions if r.released and len(r.released) == 10] for versions in by_song)
    days = sorted(date.fromisoformat(min(found)) for found in dates if found)
    most = start = 0
    for last, day in enumerate(days):
        while day - days[start] >= timedelta(days=365):
            start += 1
        most = max(most, last - start + 1)
    return most


def _documents(artist: Artist) -> list[str]:
    """Signs of a performer in the MusicBrainz entry. It repeats a member for every instrument and period."""
    relations = (artist.entry or {}).get("relations", [])
    shows = {r["event"]["id"] for r in relations if r["target-type"] == "event"}
    bands = {r["artist"]["id"] for r in relations if r["type"] == "member of band"}
    return [f"{what} in MusicBrainz ({len(found)})" for what, found in (("live shows", shows), ("band memberships", bands)) if found]
