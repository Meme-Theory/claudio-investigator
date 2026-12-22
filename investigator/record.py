"""Evidence from audio files, and one JSON file per artist that keeps it.

The record holds what a verdict rests on: the links, the listings, and for each recording its date,
the score, the generator's label if it had one, and the measurement behind the score. With the
measurement a recording can be judged again after the model is retrained. The audio is not kept.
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

from . import audio, credentials
from .lists import Listing
from .resolve import Artist, Recording
from .rule import Decision, Finding

KEYS = ("spotify", "apple", "musicbrainz", "youtube", "deezer")  # the first ID known names the file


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
    sampled: bool = False  # was one of the recordings chosen at random when it was checked

    @cached_property
    def result(self) -> audio.Result | None:
        """The score, by the current model."""
        return audio.judge(self.measured) if self.measured else None

    @property
    def generated(self) -> bool | None:
        if self.label and self.label.settles:
            return True
        return self.result.found if self.result else None

    def summary(self) -> str:
        said = [self.result.summary() if self.result else f"could not be checked: {self.error}"]
        said += [self.label.summary()] if self.label else []
        said += [f"carries {self.tag}"] if self.tag else []
        return "; ".join(said)

    def finding(self, recording: Recording, sampled: bool) -> Finding:
        look_at = None
        if self.generated and recording.older:
            look_at = f"a generator's mark, though dated {recording.released}. The date or the check is wrong"
        elif not self.generated and (self.tag or (self.label and self.label.says)):
            look_at = replace(self, label=self.label and self.label.for_the_record()).summary()
        return Finding(recording, self.generated, self.summary(), sampled, look_at)


def examine(path: Path, today: str) -> Evidence:
    """Read one file: tags, signed label, fingerprint."""
    try:
        with path.open("rb") as f:
            digest = hashlib.file_digest(f, "sha256").hexdigest()
    except OSError as e:
        return Evidence(path.stem, error=f"cannot read this file: {e.strerror}")
    tags = credentials.tags(path)
    found = Evidence(tags.title or path.stem, tags.seconds, tags.isrc, digest, today, label=credentials.label(path), tag=tags.generator)
    try:
        return replace(found, measured=audio.listen(path))
    except audio.AudioError as e:
        return replace(found, error=str(e))


# ---------- the record ----------


def build(links: list[str], artist: Artist, listings: list[Listing], checked: list[tuple[Evidence, Finding]], decision: Decision, today: str) -> dict[str, Any]:
    answers = {name: getattr(decision, name)._asdict() for name in ("generated", "disclosed", "page", "performer")}
    return {
        "artist": artist.name,
        "verdict": decision.verdict.value,
        "because": decision.verdict.because,
        "investigated": today,
        "links": links,
        "ids": artist.ids,
        "answers": answers,
        "for_a_person": decision.for_a_person,
        "listings": [asdict(x) for x in listings],
        "releases": {
            "known": len(artist.recordings),
            "before_generators": sum(r.older for r in artist.recordings),
            "first": artist.recordings[0].released if artist.recordings else None,
        },
        "sample": [{"title": r.title, "released": r.released, "link": r.link} for r in artist.sample()],
        "audio_model": audio.model_version(),
        "recordings": [_row(e, f) for e, f in checked if f.generated is not None],
    }


def _row(e: Evidence, f: Finding) -> dict[str, Any]:
    result = e.result
    return {
        **asdict(f.recording),
        "sampled": f.sampled,
        "generated": f.generated,
        "score": round(result.score, 2) if result else None,
        "bar": round(result.bar, 2) if result else None,
        "closest_to": result.generator if result else None,
        "speed": round(result.speed, 4) if result and result.speed else None,
        "label": asdict(e.label.for_the_record()) if e.label else None,
        "tag": e.tag,
        "checked": e.checked,
        "sha256": e.sha256,
        "measurement": _packed(e.measured) if e.measured else None,
    }


def _packed(measured: audio.Measurement) -> dict[str, Any]:
    return {"speeds": measured.speeds, "rows": base64.b64encode(zlib.compress(measured.rows.tobytes(), 9)).decode()}


def evidence(record: dict[str, Any]) -> list[Evidence]:
    """The evidence that a record holds."""
    found = []
    for row in record["recordings"]:
        measured = None
        if stored := row["measurement"]:
            rows = np.frombuffer(zlib.decompress(base64.b64decode(stored["rows"])), np.int8).reshape(-1, audio.WIDTH)
            measured = audio.Measurement(rows, stored["speeds"], row["seconds"])
        label = credentials.Label(**row["label"]) if row["label"] else None
        isrc = next(iter(row["isrcs"]), None)
        found.append(Evidence(row["title"], row["seconds"], isrc, row["sha256"], row["checked"], measured, None, label, row["tag"], row["sampled"]))
    return found


def recordings(record: dict[str, Any]) -> list[Recording]:
    """The recordings in a record that were on the artist's pages, also if they have been taken down since."""
    names = Recording.__dataclass_fields__
    return [Recording(**{name: row[name] for name in names}) for row in record["recordings"] if not row["claimed"]]


def find(folder: Path, ids: dict[str, str]) -> Path | None:
    """The record of the artist with one of these IDs. Files that are no such record are passed over."""
    for path in sorted(folder.glob("*.json")):
        if read(path).get("ids", {}).items() & ids.items():
            return path
    return None


def read(path: Path) -> dict[str, Any]:
    record: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return record


def write(path: Path, record: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def new_path(folder: Path, ids: dict[str, str]) -> Path:
    platform = next(key for key in KEYS if key in ids)
    return folder / f"{platform}-{ids[platform]}.json"
