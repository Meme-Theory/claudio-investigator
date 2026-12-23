"""Evidence from audio files, and one JSON file per artist that keeps it.

The record holds what a verdict rests on: the pages, the listings, every recording that was seen on
the artist's pages, and for each copy that was checked the score, the generator's label if it had one,
and the measurement behind the score. With the measurement a recording can be judged again after the
model is retrained. The audio is not kept.
"""

from __future__ import annotations

import base64
import hashlib
import json
import zlib
from dataclasses import asdict, dataclass, replace
from functools import cached_property
from pathlib import Path
from typing import Annotated, Any

import numpy as np
from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    FiniteFloat,
    ValidationError,
    model_validator,
)

from . import audio, credentials
from .pages import LinkError, Page, parse
from .recordings import Recording, find, known_date, song, songs
from .resolve import Artist, Tie
from .rule import Answer, Decision, Finding
from .statements import Statement


class Unusable(Exception):
    """A record or a folder that cannot be read."""


# ---------- evidence ----------


@dataclass(frozen=True)
class Evidence:
    """What was read from one file."""

    title: str  # from the tags, else the file name
    seconds: float | None = None
    isrc: str | None = None
    sha256: str = ""
    checked: str = ""  # the day
    measured: audio.Measurement | None = None
    error: str | None = None  # why there is no measurement
    label: credentials.Label | None = None
    tag: str | None = None  # an unsigned tag that points to a generator

    @cached_property
    def result(self) -> audio.Result | None:
        """The score, by the current model."""
        return audio.judge(self.measured) if self.measured else None

    @property
    def generated(self) -> bool | None:
        if self.label and self.label.settles:
            return True
        return self.result.found if self.result else None

    @property
    def strength(self) -> tuple[int, bool]:
        """For comparing copies: could not be checked, shows nothing, shows a generator's mark. A label outlasts a model."""
        return (None, False, True).index(self.generated), bool(self.label and self.label.settles)

    def summary(self) -> str:
        said = [self.result.summary() if self.result else f"could not be checked: {self.error}"]
        said += [self.label.summary()] if self.label else []
        said += [f"carries {self.tag}"] if self.tag else []
        return "; ".join(said)


def examine(path: Path, today: str) -> Evidence:
    """Read one file: tags, signed label, fingerprint."""
    path = path.absolute()  # or "2:27.mp3" would look like an address
    name = credentials.one_line(path.stem)
    try:
        with path.open("rb") as f:
            digest = hashlib.file_digest(f, "sha256").hexdigest()
    except OSError as e:
        return Evidence(name, error=f"cannot read this file: {e.strerror}")
    tags = credentials.tags(path)
    found = Evidence(tags.title or name, tags.seconds, tags.isrc, digest, today, label=credentials.label(path), tag=tags.generator)
    try:
        return replace(found, measured=audio.listen(path))
    except audio.AudioError as e:
        return replace(found, error=str(e))


def attach(recordings: list[Recording], e: Evidence) -> bool:
    """Adds the evidence to the recording that the file is a copy of. Returns whether there is one.

    A file that was checked before stays with its recording if its name says nothing else. What it showed
    then stays as well if it shows less now, as when the certificate behind its label has expired.
    """
    recording = find(recordings, e.title, e.seconds, e.isrc)
    for r in recordings:
        for known in [copy for copy in r.copies if copy.sha256 == e.sha256]:
            r.copies.remove(known)
            recording = recording or r
            e = max(e, known, key=lambda copy: copy.strength)
    if recording:
        recording.copies.append(e)
    return recording is not None


def finding(recording: Recording) -> Finding:
    """What the copies of a recording show. The one that shows most counts."""
    best = max(recording.copies, key=lambda copy: copy.strength)
    look_at = []
    if best.generated and any(copy.generated is False for copy in recording.copies):
        look_at.append("one copy has a generator's mark and another has none. Compare them with what is published")
    if not best.generated:
        look_at += [replace(c, label=c.label and c.label.for_the_record()).summary() for c in recording.copies if c.tag or (c.label and c.label.says)]
    return Finding(recording, best.generated, best.summary(), "; ".join(look_at) or None)


# ---------- writing a record ----------


def build(artist: Artist, decision: Decision, today: str) -> dict[str, Any]:
    by_song = songs(artist.recordings)
    place = {song(versions[0].title): number for number, versions in enumerate(artist.sample(), 1)}
    pages = artist.pages
    return {
        "artist": artist.name,
        "verdict": decision.verdict.value,
        "because": decision.verdict.because,
        "since": decision.since,  # if the verdict is only about the songs from that day on
        "investigated": today,
        "ids": artist.ids_since_the_silence if decision.since else artist.ids,
        "pages": {page.link: because for page, because in pages.items()},
        "ties": [
            {"because": tie.because, "pages": [page.link for page in tie.pages]}
            for tie in artist.ties
            if tie.lasting and any(page in pages for page in tie.pages)
        ],
        "answers": {name: getattr(decision, name)._asdict() for name in ("generated", "disclosed", "page", "performer")},
        "for_a_person": decision.for_a_person,
        "listings": [asdict(x) for x in artist.listings],
        "statements": [asdict(x) for x in artist.statements],
        "releases": {
            "songs": len(by_song),
            "before_generators": sum(any(r.older for r in versions) for versions in by_song.values()),
            "recordings": len(artist.recordings),
            "first": artist.recordings[0].released if artist.recordings else None,
            "missing": artist.missing,
        },
        "audio_model": audio.model_version(),
        "recordings": [_row(r, place.get(song(r.title))) for r in artist.recordings],
    }


def _row(r: Recording, sample: int | None) -> dict[str, Any]:
    return {
        "title": r.title,
        "released": r.released,
        "date_disputed": r.date_disputed,
        "seconds": r.seconds,
        "isrcs": r.isrcs,
        "link": r.link,
        "pages": [page.link for page in r.pages],
        "absent": r.absent,  # from the lists that were read this time
        "sample": sample,  # the song's place in it
        "copies": [_copy(e) for e in r.copies if e.generated is not None],
    }


def _copy(e: Evidence) -> dict[str, Any]:
    result = e.result
    measured = e.measured and {"speeds": e.measured.speeds, "rows": base64.b64encode(zlib.compress(e.measured.rows.tobytes(), 9)).decode()}
    return {
        "generated": e.generated,
        "score": round(result.score, 2) if result else None,
        "bar": round(result.bar, 2) if result else None,
        "closest_to": result.generator if result else None,
        "speed": round(result.speed, 4) if result and result.speed else None,
        "label": asdict(e.label.for_the_record()) if e.label else None,
        "tag": e.tag,
        "checked": e.checked,
        "sha256": e.sha256,
        "seconds": e.seconds,
        "measurement": measured,
    }


def new_path(folder: Path, artist: Artist) -> Path:
    """The file name for a new record: the artist's first page."""
    page = min(artist.pages)
    return folder / f"{str(page).replace(' ', '-', 1)}.json"


def text(record: dict[str, Any]) -> str:
    """As JSON, with one line per recording, so that a change is easy to see."""
    rows = [f"    {json.dumps(row, ensure_ascii=False)}" for row in record["recordings"]]
    out = json.dumps({**record, "recordings": []}, ensure_ascii=False, indent=2)
    if rows:
        out = out.removesuffix("[]\n}") + "[\n" + ",\n".join(rows) + "\n  ]\n}"
    return out + "\n"


def write(path: Path, record: dict[str, Any]) -> None:
    """Replaces the file in one step, so that a failure leaves the earlier record as it was."""
    unfinished = path.with_suffix(".new")
    unfinished.write_text(text(record), encoding="utf-8")
    unfinished.replace(path)


# ---------- reading records: what a later run takes from them ----------


def _page(link: Any) -> Page:
    if not isinstance(link, str):
        raise ValueError(f"{link!r} is not a link")
    return parse(link)


def _date(text: str) -> str:
    if known_date(text) != text:
        raise ValueError(f"{text!r} is not a date")
    return text


def _rows(text: Any) -> np.ndarray:
    try:
        return np.frombuffer(zlib.decompress(base64.b64decode(text)), np.int8).reshape(-1, audio.WIDTH)
    except (TypeError, zlib.error) as e:
        raise ValueError(str(e)) from e


_Link = Annotated[Page, BeforeValidator(_page)]


class _Tie(BaseModel):
    because: str
    pages: list[_Link]


class _Measurement(BaseModel):
    speeds: list[FiniteFloat]
    rows: Annotated[Any, BeforeValidator(_rows)]

    @model_validator(mode="after")
    def _match(self) -> _Measurement:
        if not self.speeds or len(self.speeds) != len(self.rows):
            raise ValueError("there has to be a row for every speed")
        return self


class _Copy(BaseModel):
    label: credentials.Label | None
    tag: str | None
    checked: str
    sha256: str
    seconds: FiniteFloat | None
    measurement: _Measurement | None


class _Recording(BaseModel):
    title: str
    released: Annotated[str, AfterValidator(_date)] | None
    date_disputed: bool
    seconds: FiniteFloat | None
    isrcs: list[str]
    link: str | None
    pages: list[_Link]
    copies: list[_Copy]


class _Pages(BaseModel):
    pages: dict[_Link, str]
    ties: list[_Tie]


class _Record(_Pages):
    artist: str | None
    verdict: str
    because: str
    investigated: str
    statements: list[Statement] = []
    recordings: list[_Recording]


@dataclass
class Known:
    """What every run reads of all records, to find the artist's."""

    page: Page  # the one that names the file
    pages: list[Page]
    ties: list[Tie]


@dataclass
class Earlier:
    name: str | None
    verdict: Answer
    day: str
    statements: list[Statement]
    recordings: list[Recording]


def _read[T: BaseModel](kind: type[T], path: Path) -> T:
    try:
        return kind.model_validate_json(path.read_bytes())
    except OSError as e:
        raise Unusable(f"{path} cannot be read: {e.strerror}") from e
    except ValidationError as e:
        first = e.errors()[0]
        raise Unusable(f"{path} is damaged: {'.'.join(map(str, first['loc']))} {first['msg'].removeprefix('Value error, ')}") from e


def load(folder: Path) -> dict[Path, Known]:
    """The records in a folder, which is made if need be. Files with other names than a record's are passed over."""
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise Unusable(f"{folder} cannot be used: {e.strerror}") from e
    found = {}
    for path in sorted(folder.glob("*-*.json")):
        platform, _, value = path.stem.partition("-")
        try:
            page = parse(Page(platform, value).link)
        except (KeyError, LinkError):
            continue
        record = _read(_Pages, path)
        found[path] = Known(page, list(record.pages), [Tie(tie.because, tie.pages) for tie in record.ties])
    return found


def find_record(records: dict[Path, Known], artist: Artist) -> Path | None:
    """The artist's record: the page that names it is theirs, or else its MusicBrainz entry and no other Spotify page."""
    pages = artist.pages

    def is_theirs(known: Known) -> bool:
        spotify = [page for page in known.pages if page.platform == "spotify"]
        entry = any(page in pages for page in known.pages if page.platform == "musicbrainz")
        return known.page in pages or (entry and (not spotify or any(page in pages for page in spotify)))

    found = [path for path, known in records.items() if is_theirs(known)]
    if len(found) > 1:
        names = " and ".join(path.name for path in found)
        raise LinkError(f"{names} are about the same artist now. Keep one of them, with what you need from the other")
    return found[0] if found else None


def read(path: Path) -> Earlier:
    record = _read(_Record, path)
    recordings = [
        # If its ISRCs are what disputes the date, they are here too
        Recording(r.title, r.released, r.seconds, r.isrcs, r.link, r.pages, late=r.date_disputed, copies=[_evidence(r.title, copy) for copy in r.copies])
        for r in record.recordings
    ]
    return Earlier(record.artist, Answer(record.verdict, record.because), record.investigated, record.statements, recordings)


def _evidence(title: str, copy: _Copy) -> Evidence:
    stored = copy.measurement
    measured = audio.Measurement(stored.rows, stored.speeds, copy.seconds or 0.0) if stored else None
    return Evidence(title, copy.seconds, sha256=copy.sha256, checked=copy.checked, measured=measured, label=copy.label, tag=copy.tag)
