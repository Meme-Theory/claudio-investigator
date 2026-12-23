"""The rule: from findings to four answers and a verdict. Plain code, no network, no language model.

It counts songs: a song in three versions counts once, however many of them were checked.
docs/SPEC.md states the rule in words and gives the measurements behind the numbers.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import NamedTuple

from .recordings import GENERATORS_SINCE, Recording, plain, song, songs
from .resolve import Artist

SAMPLED = 3  # songs of the sample that have to be checked before the audio speaks for an artist
GAPS = 0.1  # of the sample that may be skipped, counted from its start
MARKED = 2  # songs with a generator's mark it takes to say anything about an artist
FALSE_ALARM = 18 / 3_219  # how often the check finds a fingerprint in a human recording
BY_CHANCE = 0.01  # marks outside the sample count if false alarms explain them less often than this
BODY_OF_WORK = 5  # songs from before the generators
PROLIFIC = 20  # songs within a year by an artist who has none from before the generators


@dataclass
class Finding:
    """What the submitted copies of a recording showed."""

    recording: Recording
    generated: bool | None  # True: a fingerprint, or the generator's own label. None: could not be checked
    shows: str  # in words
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
    older = {name for name, versions in everything.items() if any(r.older for r in versions)}
    newer = [versions for name, versions in everything.items() if name not in older]
    body_of_work = len(older) >= BODY_OF_WORK
    documents = _documents(artist)
    listings = artist.listings
    listed_on = " and ".join(x.source for x in listings)

    # A mark in one version marks the song
    heard: dict[str, bool] = {}
    for f in findings:
        if f.generated is not None:
            name = song(f.recording.title)
            heard[name] = heard.get(name, False) or f.generated
    checked = heard.keys() - older
    marked = {name for name in checked if heard[name]}
    impossible = {name for name in heard.keys() & older if heard[name]}

    # The sample in its order, with None for a song that was skipped. The submitter may know why, so it counts
    # against whatever the others show
    sample = [heard.get(song(versions[0].title)) for versions in artist.sample()]
    needed = min(SAMPLED, len(sample)) or SAMPLED
    starts = [sample[:length] for length in range(1, len(sample) + 1)]
    enough = any(start.count(None) < GAPS * len(start) for start in starts[needed - 1 :])
    clean = enough and not marked
    against_lists = any(len(marked) + start.count(None) < GAPS * len(start) for start in starts)
    past = bool(older) and not newer and not artist.missing  # there is nothing to check
    rate = 0 if older else most_in_a_year(newer)
    doubtful = not body_of_work and not documents and (bool(listings) or rate >= PROLIFIC)

    # ---------- was the audio generated? ----------
    count = f"a generator's mark in {len(marked)} of {_songs(len(checked))} checked"
    in_sample = sample.count(True)
    share = 0.0
    if in_sample:
        # The sample speaks for the songs that came out since 2023. The older ones are clear
        share = max((start.count(True) / len(start) for start in starts[needed - 1 :]), default=0.0)
        share = min(share, in_sample / (len(sample) - sample.count(None))) * len(newer) / len(everything)
    if in_sample >= MARKED and share > 0.5:
        generated = Answer("most releases", count)
    elif in_sample >= MARKED or (len(marked) >= MARKED and by_chance(len(marked), sum(map(len, newer))) < BY_CHANCE):
        generated = Answer("some releases", count)
    elif marked:
        generated = Answer("unclear", f"{count}, which can be a false alarm")
    elif len(impossible) >= MARKED:
        generated = Answer("unclear", f"a generator's mark in {_songs(len(impossible))} that first came out before {GENERATORS_SINCE}")
    elif past:
        generated = Answer("none found", f"everything was released before {GENERATORS_SINCE}")
    elif not artist.recordings:
        generated = Answer("not enough audio", "no list of the artist's recordings to choose from")
    elif not sample:
        generated = Answer("not enough audio", f"no song from {GENERATORS_SINCE} or later to check")
    elif not enough:
        which = f"the first {needed} songs of the sample" if len(sample) > needed else _songs(needed)
        generated = Answer("not enough audio", f"{needed - sample[:needed].count(None)} of {which} checked")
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
    elif several and (body_of_work or documents):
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

        suspicion = _suspicion()
        if suspicion and documents:
            return Answer("unclear", f"{suspicion.because}, but there is a documented performer")
        if suspicion:
            return suspicion
        if generated.value == "none found" and disclosed.value == "none found" and (documents or (past and not listings)):
            return Answer("likely_human", "a documented performer, and no known fingerprint" if documents else generated.because)
        if generated.value == "unclear":
            return Answer("unclear", generated.because)
        if past:
            return Answer("unclear", f"{generated.because}, but the artist is on {listed_on}")
        if clean:
            return Answer("unclear", "no known fingerprint, which does not prove that a person made the recordings")
        return Answer("unclear", "nothing settles it")

    def _suspicion() -> Answer | None:
        """What speaks for "ai" or "likely_ai"."""
        if generated.value == "most releases":
            return Answer("ai", "most releases are generated")
        if disclosed.value == "yes" and not clean and not past:
            return Answer("ai", "the artist says so")
        if generated.value == "some releases":
            return Answer("likely_ai", "some releases are generated")
        if disclosed.value == "yes":
            return Answer("likely_ai", "the artist says so, though " + (generated.because if past else "no known fingerprint was found"))
        if disclosed.value == "partly" and not clean and not past:
            return Answer("likely_ai", "the artist says that AI was used")
        if listings and generated.value != "none found" and not against_lists:
            return Answer("likely_ai", f"on the word of {listed_on}" + (f", and {count}" if marked else " alone"))
        return None

    # ---------- what is left for a person ----------
    def titles(names: set[str]) -> str:
        return ", ".join(dict.fromkeys(f.recording.title for f in findings if f.generated and song(f.recording.title) in names))

    todo = [*artist.notes, *(f"{f.recording.title}: {f.look_at}" for f in findings if f.look_at)]
    if marked:
        todo.append(f"Listen, and compare the files with what is published: {titles(marked)}")
    if impossible:
        todo.append(f"A generator's mark in songs that first came out before {GENERATORS_SINCE}. Find out whether the date, the file or the check is wrong: {titles(impossible)}")
    if disputed := [r.title for r in artist.recordings if r.date_disputed]:
        todo.append(f"Dated before {GENERATORS_SINCE}, but with ISRCs from later, so they count as new: {', '.join(disputed)}")
    if page.value == "mixed releases":
        todo.append("Find out who released the generated recordings. Other people's uploads can end up on an artist's page")
    if doubtful and clean:
        todo.append("Listen: this may be a generator the check does not know")
    done = {plain(f.recording.title) for f in findings if f.generated is not None}
    for x in listings:
        if objected := [r["title"] for r in x.recordings if plain(r["title"]) not in done]:
            todo.append(f"Check the recordings that {x.source} objects to: {', '.join(objected[:5])}")

    return Decision(verdict(), generated, disclosed, page, performer, todo)


def _songs(number: int) -> str:
    return f"{number} song" if number == 1 else f"{number} songs"


def by_chance(marks: int, recordings: int) -> float:
    """How likely it is that at least this many of an artist's recordings are false alarms, if a person made them all."""
    exactly, fewer = (1 - FALSE_ALARM) ** recordings, 0.0
    for number in range(marks):
        fewer += exactly
        exactly *= (recordings - number) / (number + 1) * FALSE_ALARM / (1 - FALSE_ALARM)
    return 1 - fewer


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
