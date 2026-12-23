"""One investigation, from links and files to a record: resolve, known lists, files, rule.

Every step is described in docs/SPEC.md.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import record
from .record import Earlier, Evidence
from .recordings import GENERATORS_SINCE, Recording, songs
from .resolve import Artist, resolve
from .rule import Decision, Finding, decide

QUESTIONS = {
    "generated": "Was the audio generated?",
    "disclosed": "Is that disclosed?",
    "page": "Is this page the artist's own?",
    "performer": "Is there a real performer?",
}


@dataclass
class Investigation:
    artist: Artist
    findings: list[Finding]  # one per recording
    unmatched: list[Evidence]  # files that are no copy of the artist's recordings
    decision: Decision
    record: dict[str, Any]
    earlier: Earlier | None = None  # what the artist's record said before
    saved: Path | None = None
    not_saved: str | None = None  # why there is no record of this, though one was asked for

    @property
    def complete(self) -> bool:
        """Every source and every file could be read, and the record could be written."""
        checked = [*(f.generated for f in self.findings), *(e.generated for e in self.unmatched)]
        return not self.artist.unavailable and not self.not_saved and None not in checked

    def summary(self) -> str:
        """For whoever runs the command. Text from elsewhere never starts a line, because GitHub Actions obeys some that do."""
        artist, decision = self.artist, self.decision
        out = [f"Artist: {artist.name or 'name unknown'}"]
        out += [f"  - {page.link} ({because})" for page, because in artist.pages.items()]
        out += [f"  - {_catalogue(artist)}", "", f"{decision.verdict.value}: {decision.verdict.because}"]
        if self.earlier and self.earlier.verdict.value != decision.verdict.value:
            out.append(f"On {self.earlier.day} it was {self.earlier.verdict.value}: {self.earlier.verdict.because}")
        out.append("")
        out += [f"  {question:32s}{getattr(decision, name).value} ({getattr(decision, name).because})" for name, question in QUESTIONS.items()]

        def section(title: str, lines: list[str]) -> None:
            if lines:
                out.extend(["", title, *(f"  - {line}" for line in lines)])

        section("Could not be read. Run this again later", [f"{source}: {why}" for source, why in artist.unavailable.items()])
        section("Recordings checked", [f"{_line(f.recording)}: {f.shows}" for f in self.findings])
        broken = [e for e in self.unmatched if e.error and not e.seconds]
        nowhere = "Not counted, because no recording found for this artist has this title and length"
        section(nowhere, [f"{e.title}: {e.summary()}" for e in self.unmatched if e not in broken])
        section("Files that cannot be read", [f"{e.title}: {e.summary()}" for e in broken])
        section("Known lists", [f"{x.source}, since {x.since}: {x.says} ({x.link}, CC BY 4.0)" for x in artist.listings])
        if "spotify" not in artist.ids:
            section("Not looked up", ["loved.music lists artists by their Spotify page, and none is known to be this artist's"])
        section("For a person", decision.for_a_person)
        if decision.generated.value in ("not enough audio", "unclear", "some releases"):
            done = {f.recording for f in self.findings if f.generated is not None}
            section("Songs to check, in this order", [f"{_line(versions[0])}  {versions[0].link or ''}".rstrip() for versions in artist.sample() if done.isdisjoint(versions)])
        if self.saved:
            out += ["", f"Record: {self.saved}"]
        return "\n".join(" ".join(line.splitlines()) for line in out)


def _catalogue(artist: Artist) -> str:
    recordings, by_song = artist.recordings, songs(artist.recordings)
    if not recordings:
        out = "no list of recordings"
    else:
        out = "1 song" if len(by_song) == 1 else f"{len(by_song)} songs"
        if len(recordings) > len(by_song):
            out += f" in {len(recordings)} versions"
        if years := sorted(r.released[:4] for r in recordings if r.released):
            out += f" from {years[0]}" if years[0] == years[-1] else f" from {years[0]} to {years[-1]}"
        if older := sum(any(r.older for r in versions) for versions in by_song.values()):
            out += f", {older} of them from before {GENERATORS_SINCE}"
    return out + (f". There can be more: {'; '.join(artist.missing)}" if artist.missing else "")


def _line(r: Recording) -> str:
    length = f"{int(r.seconds // 60)}:{int(r.seconds % 60):02d}" if r.seconds else "?:??"
    doubt = " (date disputed by its ISRC)" if r.date_disputed else ""
    absent = " (not in the lists now)" if r.absent else ""
    return f"{r.released or 'no date':10s}  {length:>5s}  {r.title}{doubt}{absent}"


def run(links: list[str], files: list[Path], folder: Path | None = None, same_artist: bool = False) -> Investigation:
    """Builds on the artist's record in `folder`, if there is one, and keeps the result there.

    `same_artist` says that a person has compared the pages behind the links. Raises LinkError if they
    do not lead to one artist, and record.Unusable if the folder or a record in it cannot be read.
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

    unmatched = [e for e in (record.examine(file, today) for file in files) if not record.attach(artist.recordings, e)]
    findings = [record.finding(r) for r in artist.recordings if r.copies]
    decision = decide(artist, findings)
    result = Investigation(artist, findings, unmatched, decision, record.build(artist, decision, today), earlier)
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
