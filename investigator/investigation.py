"""One investigation, from links and files to a record: resolve, known lists, files, rule.

Every step is described in docs/SPEC.md.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import lists, record
from .resolve import GENERATORS_SINCE, Artist, Recording, find, merge, parse, resolve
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
    listings: list[lists.Listing]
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
        out = [artist.name or "Name unknown", f"  {', '.join(f'{k} {v}' for k, v in artist.ids.items())}", f"  {_catalogue(artist.recordings)}", ""]
        out += [f"{decision.verdict.value}: {decision.verdict.because}", ""]
        out += [f"  {question:32s}{getattr(decision, name).value} ({getattr(decision, name).because})" for name, question in QUESTIONS.items()]

        def section(title: str, lines: list[str]) -> None:
            if lines:
                out.extend(["", title, *(f"  {line}" for line in lines)])

        section("Could not be read. Run this again later", [f"{source}: {why}" for source, why in artist.unavailable.items()])
        section("Recordings checked", [f"{_line(f.recording)}: {f.shows}" for f in self.findings])
        broken = [e for e in self.unmatched if e.error and not e.seconds]
        section("Not counted, because the artist's pages have nothing with this title and length", [f"{e.title}: {e.summary()}" for e in self.unmatched if e not in broken])
        section("Files that cannot be read", [f"{e.title}: {e.summary()}" for e in broken])
        section("Known lists", [f"{x.source}, since {x.since}: {x.says} ({x.link}, CC BY 4.0)" for x in self.listings])
        if "spotify" not in artist.ids:
            section("Not looked up", ["loved.music lists artists by their Spotify page. Add that link"])
        section("For a person", decision.for_a_person)
        if decision.generated.value == "not enough audio":
            done = [f.recording for f in self.findings]
            section("Recordings to check, chosen at random", [f"{_line(r)}  {r.link or ''}".rstrip() for r in artist.sample() if r not in done])
        if self.saved:
            out += ["", f"Record: {self.saved}"]
        return "\n".join(out)


def _catalogue(recordings: list[Recording]) -> str:
    years = sorted(r.released[:4] for r in recordings if r.released)
    if not years:
        return "No list of recordings. A link to the artist on Apple Music would give one"
    older = sum(r.older for r in recordings)
    period = years[0] if years[0] == years[-1] else f"{years[0]} to {years[-1]}"
    number = "1 recording" if len(recordings) == 1 else f"{len(recordings)} recordings"
    return f"{number} from {period}" + (f", {older} of them from before {GENERATORS_SINCE}" if older else "")


def _line(r: Recording) -> str:
    length = f"{int(r.seconds // 60)}:{int(r.seconds % 60):02d}" if r.seconds else "?:??"
    return f"{r.released or 'no date':10s}  {length:>5s}  {r.title}"


def run(links: list[str], files: list[Path], folder: Path | None = None) -> Investigation:
    """Builds on the artist's record in `folder`, if there is one, and keeps the result there.

    Raises LinkError if the links do not lead to one artist.
    """
    today = datetime.now(UTC).date().isoformat()
    links = list(dict.fromkeys(parse(link).link for link in links))
    artist = resolve(links)
    path = record.find(folder, artist.ids) if folder else None
    evidence: dict[str, record.Evidence] = {}
    if path:
        earlier = record.read(path)
        if more := [link for link in earlier["links"] if link not in links]:
            links = [*more, *links]
            artist = resolve(links)
        artist.recordings = merge([*artist.recordings, *record.recordings(earlier)])
        evidence = {e.sha256: e for e in record.evidence(earlier)}

    listings = []
    for source, look_up in {"Soul Over AI": lists.soul_over_ai, "loved.music": lists.loved_music}.items():
        with artist.reading(source):
            if listing := look_up(artist.ids):
                listings.append(listing)

    for file in files:
        e = record.examine(file, today)
        key = e.sha256 or e.title
        evidence[key] = replace(e, sampled=key in evidence and evidence[key].sampled)

    # Without a list of recordings there is only the submitter's word that the files are by this artist
    known = artist.recordings or merge([Recording(e.title, seconds=e.seconds, isrcs=[e.isrc] if e.isrc else [], claimed=True) for e in evidence.values()])
    sample = artist.sample()
    checked: dict[int, tuple[record.Evidence, Finding]] = {}
    unmatched = []
    for e in evidence.values():
        recording = find(known, e.title, e.seconds, e.isrc)
        if recording is None:
            unmatched.append(e)
            continue
        finding = e.finding(recording, sampled=e.sampled or recording in sample)
        strength = (None, False, True).index  # of several copies, the one that shows most counts
        if id(recording) not in checked or strength(finding.generated) > strength(checked[id(recording)][1].generated):
            checked[id(recording)] = (e, finding)

    findings = [finding for _, finding in checked.values()]
    decision = decide(artist, listings, findings)
    result = Investigation(artist, listings, findings, unmatched, decision, record.build(links, artist, listings, list(checked.values()), decision, today))
    if folder and not artist.unavailable:
        result.saved = path or record.new_path(folder, artist.ids)
        record.write(result.saved, result.record)
    return result
