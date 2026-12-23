"""Evidence from audio files, and one JSON file per artist that keeps it.

The record holds what a verdict rests on: the links, the listings, every recording that was seen on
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
from typing import Any

import numpy as np

from . import audio, credentials, resolve
from .resolve import Artist, LinkError, Recording, songs
from .rule import Decision, Finding

KEYS = ("spotify", "apple", "musicbrainz", "youtube", "deezer")  # the first ID known names the file


class Damaged(Exception):
    """A record that cannot be read."""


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
    def strength(self) -> int:
        """For comparing copies: could not be checked, shows nothing, shows a generator's mark."""
        return (None, False, True).index(self.generated)

    def summary(self) -> str:
        said = [self.result.summary() if self.result else f"could not be checked: {self.error}"]
        said += [self.label.summary()] if self.label else []
        said += [f"carries {self.tag}"] if self.tag else []
        return "; ".join(said)


def examine(path: Path, today: str) -> Evidence:
    """Read one file: tags, signed label, fingerprint."""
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

    A file that was checked before stays with its recording, whatever it is called now. What it showed
    then stays as well if it shows less now, as when the certificate behind its label has expired.
    """
    for r in recordings:
        for i, known in enumerate(r.copies):
            if known.sha256 == e.sha256:
                r.copies[i] = max(e, known, key=lambda copy: copy.strength)
                return True
    recording = resolve.find(recordings, e.title, e.seconds, e.isrc)
    if recording:
        recording.copies.append(e)
    return recording is not None


def finding(recording: Recording, sampled: bool) -> Finding:
    """What the copies of a recording show. The one that shows most counts."""
    best = max(recording.copies, key=lambda copy: copy.strength)
    look_at = []
    if best.generated and recording.older:
        look_at.append(f"a generator's mark, though dated {recording.released}. The date or the check is wrong")
    if best.generated and any(copy.generated is False for copy in recording.copies):
        look_at.append("one copy has a generator's mark and another has none. Compare them with what is published")
    if not best.generated:
        look_at += [replace(c, label=c.label and c.label.for_the_record()).summary() for c in recording.copies if c.tag or (c.label and c.label.says)]
    return Finding(recording, best.generated, best.summary(), sampled, "; ".join(look_at) or None)


# ---------- the record ----------


def build(artist: Artist, decision: Decision, today: str) -> dict[str, Any]:
    by_song = songs(artist.recordings)
    sample = artist.sample()
    return {
        "artist": artist.name,
        "verdict": decision.verdict.value,
        "because": decision.verdict.because,
        "investigated": today,
        "links": artist.links,
        "ids": artist.ids,
        "answers": {name: getattr(decision, name)._asdict() for name in ("generated", "disclosed", "page", "performer")},
        "for_a_person": decision.for_a_person,
        "listings": [asdict(x) for x in artist.listings],
        "releases": {
            "songs": len(by_song),
            "before_generators": sum(any(r.older for r in versions) for versions in by_song.values()),
            "recordings": len(artist.recordings),
            "first": artist.recordings[0].released if artist.recordings else None,
            "missing": artist.missing,
        },
        "audio_model": audio.model_version(),
        "recordings": [_row(r, r in sample) for r in artist.recordings],
    }


def _row(r: Recording, sampled: bool) -> dict[str, Any]:
    return {
        "title": r.title,
        "released": r.released,
        "seconds": r.seconds,
        "isrcs": r.isrcs,
        "link": r.link,
        "pages": r.pages,
        "sampled": sampled,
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


def _recording(row: dict[str, Any]) -> Recording:
    known = {name: row[name] for name in ("title", "released", "seconds", "isrcs", "link", "pages")}
    return Recording(**known, copies=[_evidence(row["title"], copy) for copy in row["copies"]])


def _evidence(title: str, copy: dict[str, Any]) -> Evidence:
    measured = None
    if stored := copy["measurement"]:
        rows = np.frombuffer(zlib.decompress(base64.b64decode(stored["rows"])), np.int8).reshape(-1, audio.WIDTH)
        measured = audio.Measurement(rows, stored["speeds"], copy["seconds"])
    label = credentials.Label(**copy["label"]) if copy["label"] else None
    return Evidence(title, copy["seconds"], sha256=copy["sha256"], checked=copy["checked"], measured=measured, label=label, tag=copy["tag"])


def new_path(folder: Path, ids: dict[str, str]) -> Path:
    platform = next(key for key in KEYS if key in ids)
    return folder / f"{platform}-{ids[platform]}.json"


def find(folder: Path, artist: Artist) -> Path | None:
    """The artist's record in this folder. Files with other names than a record's are passed over."""
    own = new_path(folder, artist.ids)
    if own.exists():
        return own
    found = [path for path in sorted(folder.glob("*-*.json")) if path.name.split("-")[0] in KEYS and artist.matches(_load(path)["ids"])]
    if len(found) > 1:
        names = " and ".join(path.name for path in found)
        raise LinkError(f"{names} have a page in common with this artist. Add a link that tells them apart, or keep only one if they are about the same artist")
    return found[0] if found else None


def _load(path: Path) -> dict[str, Any]:
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as e:
        raise Damaged(f"{path} is damaged: {e}") from e
    if not isinstance(record, dict) or [type(record.get(name)) for name in ("ids", "links", "recordings")] != [dict, list, list]:
        raise Damaged(f"{path} is not a record")
    return record


def read(path: Path) -> tuple[list[str], list[Recording]]:
    """The links in a record, and the recordings with the evidence from their copies."""
    record = _load(path)
    try:
        return record["links"], [_recording(row) for row in record["recordings"]]
    except (KeyError, TypeError, ValueError, zlib.error) as e:
        raise Damaged(f"{path} is damaged: {e!r}") from e


def text(record: dict[str, Any]) -> str:
    """As JSON, with one line per recording, so that a change is easy to see."""
    rows = [f"    {json.dumps(row, ensure_ascii=False)}" for row in record["recordings"]]
    out = json.dumps({**record, "recordings": []}, ensure_ascii=False, indent=2)
    if rows:
        out = out.removesuffix("[]\n}") + "[\n" + ",\n".join(rows) + "\n  ]\n}"
    return out + "\n"


def write(path: Path, record: dict[str, Any]) -> None:
    """Replaces the file in one step, so that a failure leaves the earlier record as it was."""
    path.parent.mkdir(parents=True, exist_ok=True)
    unfinished = path.with_suffix(".new")
    unfinished.write_text(text(record), encoding="utf-8")
    unfinished.replace(path)
