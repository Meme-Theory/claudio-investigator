"""One investigation, from links and files to a record: resolve, known lists, files, rule.

Every step is described in docs/SPEC.md.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import record
from .resolve import GENERATORS_SINCE, Artist, Recording, parse, resolve, songs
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
    unmatched: list[record.Evidence]  # files that are no copy of the artist's recordings
    decision: Decision
    record: dict[str, Any]
    saved: Path | None = None

    @property
    def complete(self) -> bool:
        """Every source and every file could be read."""
        return not self.artist.unavailable and None not in [*(f.generated for f in self.findings), *(e.generated for e in self.unmatched)]

    def summary(self) -> str:
        artist, decision = self.artist, self.decision
        out = [artist.name or "Name unknown", f"  {', '.join(f'{k} {v}' for k, v in artist.ids.items())}", f"  {_catalogue(artist)}", ""]
        out += [f"{decision.verdict.value}: {decision.verdict.because}", ""]
        out += [f"  {question:32s}{getattr(decision, name).value} ({getattr(decision, name).because})" for name, question in QUESTIONS.items()]

        def section(title: str, lines: list[str]) -> None:
            if lines:
                out.extend(["", title, *(f"  {line}" for line in lines)])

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
        if decision.generated.value in ("not enough audio", "unclear"):
            done = [f.recording for f in self.findings if f.generated is not None]
            section("Recordings to check, chosen at random", [f"{_line(r)}  {r.link or ''}".rstrip() for r in artist.sample() if r not in done])
        if self.saved:
            out += ["", f"Record: {self.saved}"]
        return "\n".join(out)


def _catalogue(artist: Artist) -> str:
    recordings, number = artist.recordings, len(songs(artist.recordings))
    if not recordings:
        return "No list of recordings. Apple Music has one, if a link there is known to be the artist's"
    out = "1 song" if number == 1 else f"{number} songs"
    if len(recordings) > number:
        out += f" in {len(recordings)} versions"
    if years := sorted(r.released[:4] for r in recordings if r.released):
        out += f" from {years[0]}" if years[0] == years[-1] else f" from {years[0]} to {years[-1]}"
    if older := sum(any(r.older for r in versions) for versions in songs(recordings).values()):
        out += f", {older} of them from before {GENERATORS_SINCE}"
    return out + "".join(f". There can be more: {why}" for why in artist.missing)


def _line(r: Recording) -> str:
    length = f"{int(r.seconds // 60)}:{int(r.seconds % 60):02d}" if r.seconds else "?:??"
    return f"{r.released or 'no date':10s}  {length:>5s}  {r.title}"


def run(links: list[str], files: list[Path], folder: Path | None = None) -> Investigation:
    """Builds on the artist's record in `folder`, if there is one, and keeps the result there.

    Raises LinkError if the links do not lead to one artist, and record.Damaged if a record cannot be read.
    """
    today = datetime.now(UTC).date().isoformat()
    artist = resolve(links)
    path = record.find(folder, artist) if folder else None
    if path:
        artist = _build_on(path, links, artist)

    unmatched = [e for e in (record.examine(file, today) for file in files) if not record.attach(artist.recordings, e)]
    sample = artist.sample()
    findings = [record.finding(r, r in sample) for r in artist.recordings if r.copies]
    decision = decide(artist, findings)
    result = Investigation(artist, findings, unmatched, decision, record.build(artist, decision, today))
    if folder and not artist.unavailable:
        result.saved = path or record.new_path(folder, artist.ids)
        record.write(result.saved, result.record)
    return result


def _build_on(path: Path, links: list[str], artist: Artist) -> Artist:
    """The artist with the links, recordings and evidence that the record has."""
    earlier, recordings = record.read(path)
    if any(parse(link).key not in artist.pages for link in earlier):
        artist = resolve(links, known=[*artist.links, *earlier])
    known = {parse(link).key: link for link in (*earlier, *artist.links)}
    artist.links = [link for page, link in known.items() if page in artist.pages]
    artist.remember(recordings)
    return artist
