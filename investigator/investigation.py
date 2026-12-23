"""One investigation, from links and files to a record: resolve, known lists, files, statements, rule.

Every step is described in docs/SPEC.md.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import record, report
from .record import Earlier, Evidence
from .report import Section
from .resolve import Artist, resolve
from .rule import Decision, Finding, decide
from .statements import Statement, Words


@dataclass
class Investigation:
    artist: Artist
    findings: list[Finding]  # one per recording
    unmatched: list[Evidence]  # files that are no copy of the artist's recordings
    decision: Decision
    record: dict[str, Any]
    earlier: Earlier | None = None  # what the artist's record said before
    words: list[Words] = field(default_factory=list)  # for a person to read, and in no record
    saved: Path | None = None
    not_saved: str | None = None  # why there is no record of this, though one was asked for

    @property
    def complete(self) -> bool:
        """Every source and every file could be read, and the record could be written."""
        checked = [*(f.generated for f in self.findings), *(e.generated for e in self.unmatched)]
        return not self.artist.unavailable and not self.not_saved and None not in checked and not any(w.failed for w in self.words)

    def summary(self) -> str:
        """For whoever runs the command. Text from elsewhere never starts a line, because GitHub Actions obeys some that do."""
        artist, decision = self.artist, self.decision
        out = [f"Artist: {artist.name or 'name unknown'}", *(f"  - {line}" for line in report.about(artist))]
        out += ["", f"{decision.verdict.value}: {decision.verdict.because}"]
        if self.earlier and self.earlier.verdict.value != decision.verdict.value:
            out.append(f"On {self.earlier.day} it was {self.earlier.verdict.value}: {self.earlier.verdict.because}")
        out += ["", *(f"  {question:32s}{answer}" for question, answer in report.answers(decision))]

        broken = [e for e in self.unmatched if e.error and not e.seconds]
        nowhere = "Not counted, because no recording found for this artist has this title and length"
        files = [
            Section("Recordings checked", [f"{report.line(f.recording)}: {f.shows}" for f in self.findings]),
            Section(nowhere, [f"{e.title}: {e.summary()}" for e in self.unmatched if e not in broken]),
            Section("Files that cannot be read", [f"{e.title}: {e.summary()}" for e in broken]),
        ]
        sections = report.sections(artist, decision, files, {f.recording for f in self.findings if f.generated is not None})
        if self.words:
            sections.append(Section("To read. If the artist speaks of using AI there, add it with --says", [w.line for w in self.words]))
        for section in sections:
            out += ["", section.title, *(f"  - {line}" for line in section.lines)]
        if self.saved:
            out += ["", f"Record: {self.saved}"]
        return "\n".join(" ".join(line.splitlines()) for line in out)


def run(links: list[str], files: list[Path], folder: Path | None = None, same_artist: bool = False, statements: Iterable[Statement] = ()) -> Investigation:
    """Builds on the artist's record in `folder`, if there is one, and keeps the result there.

    `same_artist` says that a person has compared the pages behind the links, and `statements` are what a
    person has read. Raises LinkError if the links do not lead to one artist, and record.Unusable if the
    folder or a record in it cannot be read.
    """
    today = datetime.now(UTC).date().isoformat()
    records = record.load(folder) if folder else {}
    artist = resolve(links, [tie for known in records.values() for tie in known.ties], same_artist)
    path = record.find_record(records, artist)
    earlier = record.read(path) if path else None
    if earlier:
        if earlier.name and not artist.name:
            artist.names[next(iter(artist.pages))] = earlier.name
        artist.remember(earlier.recordings)
    artist.heed([*(earlier.statements if earlier else ()), *statements])

    unmatched = [e for e in (record.examine(file, today) for file in files) if not record.attach(artist.recordings, e)]
    findings = [record.finding(r) for r in artist.recordings if r.copies]
    decision = decide(artist, findings)
    result = Investigation(artist, findings, unmatched, decision, record.build(artist, decision, today), earlier, report.own_words(artist, decision))
    if folder and artist.unavailable:
        result.not_saved = "a source could not be read"
    elif folder:
        path = path or record.new_path(folder, artist)
        try:
            record.write(path, result.record)
            result.saved = path
        except OSError as e:
            result.not_saved = f"{path}: {e.strerror or e}"
    return result
