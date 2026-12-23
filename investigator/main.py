"""CLI entry point for ClAudio Investigator.

Subcommands:
  - check               Look for a generator's fingerprint in audio files. Local, no API key.
  - artist              From links and audio files to a verdict on an artist. No API key.
  - investigate         Phase 2 — full agent investigation, prints verdict JSON.
  - investigate-from-issue   Phase 3 — read ISSUE_BODY env, post comment + PR.
  - reinvestigate-all   Phase 4 — quarterly cron entry point.

Invoke as `python -m investigator.main <subcommand>` or via the `claudio`
console script defined in pyproject.toml.
"""

from __future__ import annotations

import json
import logging
import sys
from dataclasses import asdict
from pathlib import Path

import click

logger = logging.getLogger(__name__)


@click.group()
@click.option("-v", "--verbose", is_flag=True, help="Enable debug logging.")
def cli(verbose: bool) -> None:
    """ClAudio Investigator command line."""
    # Load .env if present so local CLI invocations get the same env GitHub
    # Actions would. Silently no-op if python-dotenv isn't installed or
    # there's no .env file in the cwd.
    try:
        from dotenv import load_dotenv

        load_dotenv()
    except ImportError:
        pass
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    if not verbose:  # another try after a busy signal is routine. The last one's failure is reported
        logging.getLogger("urllib3").setLevel(logging.ERROR)


NEEDS_AUDIO = 'is not installed. Run: pip install -e ".[audio]"'


@cli.command()
@click.argument("files", nargs=-1, required=True, type=click.Path(path_type=Path))
@click.option("--json", "as_json", is_flag=True, help="One JSON object per file.")
def check(files: tuple[Path, ...], as_json: bool) -> None:
    """Look for the fingerprint of a known AI music generator in audio FILES.

    Also reads the signed label that some generators put into their files. Runs on this machine: no
    API key, and nothing is uploaded. "None found" does not prove that a person made the recording.
    Exits with status 1 if a file could not be checked.
    """
    try:
        from . import record
    except ModuleNotFoundError as e:
        raise click.ClickException(f"{e.name} {NEEDS_AUDIO}") from e

    failed = False
    for path in files:
        found = record.examine(path, today="")
        failed |= found.generated is None
        if as_json:
            row = asdict(found.result) if found.result else {"error": found.error}
            row |= {"label": asdict(found.label) if found.label else None, "tag": found.tag}
            click.echo(json.dumps({"file": str(path), **row}))
        else:
            click.echo(f"{click.format_filename(path)}: {found.summary()}")
    if failed:
        sys.exit(1)


@cli.command()
@click.argument("sources", nargs=-1, required=True, metavar="LINK... [FILE...]")
@click.option("--same-artist", is_flag=True, help="You have compared the pages behind the links, and they are the same artist's.")
@click.option("--record", "folder", type=click.Path(file_okay=False, path_type=Path), help="Keep the artist's record in this folder, and build on what is there.")
@click.option("--json", "as_json", is_flag=True, help="Print the record instead of a summary.")
def artist(sources: tuple[str, ...], same_artist: bool, folder: Path | None, as_json: bool) -> None:
    """Find out whether an artist's releases are AI-generated.

    Give a LINK to the artist's page on Apple Music, Spotify, YouTube, Deezer or MusicBrainz, and
    audio FILES of their recordings. Without files, the command says which songs to check. With a
    name instead of a link, it lists the artists who have that name.

    Needs no API key and uploads nothing. Exits with status 1 if a source or a file could not be read.
    """
    from .pages import LinkError, is_link
    from .resolve import candidates

    links = [s for s in sources if is_link(s)]
    files = [Path(s) for s in sources if not is_link(s)]
    if not links:
        if any(file.is_file() for file in files):
            raise click.UsageError("add a link to the artist's page, or use `check` for files alone")
        name = " ".join(sources)
        try:
            found = candidates(name)
        except OSError as e:  # requests' exceptions are OSErrors
            raise click.ClickException(f"Apple Music cannot be read: {e}") from e
        click.echo("Which one? Run this again with a link:" if found else f"Apple Music has nobody called {name}.")
        for row in found:
            click.echo(f"  - {row['name']:30s}  {row['genre']:20s}  {row['link']}")
        return
    if missing := [click.format_filename(file) for file in files if not file.is_file()]:
        raise click.UsageError(f"no such file: {', '.join(missing)}")

    try:
        from . import investigation, record
    except ModuleNotFoundError as e:
        raise click.ClickException(f"{e.name} {NEEDS_AUDIO}") from e
    try:
        result = investigation.run(links, files, folder, same_artist)
    except LinkError as e:
        raise click.UsageError(str(e)) from e
    except record.Unusable as e:
        raise click.ClickException(str(e)) from e
    click.echo(record.text(result.record) if as_json else result.summary())
    if as_json and result.unmatched:
        click.echo(f"Not counted, because no recording has this title and length: {', '.join(e.title for e in result.unmatched)}", err=True)
    if result.not_saved:
        click.echo(f"Not saved: {result.not_saved}", err=True)
    if not result.complete:
        sys.exit(1)


@cli.command()
@click.argument("artist_name")
@click.option("--spotify-url", default=None)
@click.option("--youtube-url", default=None)
@click.option("--apple-url", default=None)
@click.option("--notes", default=None, help="Submitter notes / hints.")
@click.option(
    "--transcript/--no-transcript",
    default=False,
    help="Include the full per-turn transcript in the output (verbose).",
)
def investigate(
    artist_name: str,
    spotify_url: str | None,
    youtube_url: str | None,
    apple_url: str | None,
    notes: str | None,
    transcript: bool,
) -> None:
    """Phase 2 — full investigation. Prints a Verdict JSON to stdout."""
    from .agent import investigate as run_investigation

    hints = {
        k: v
        for k, v in {
            "spotify_url": spotify_url,
            "youtube_url": youtube_url,
            "apple_url": apple_url,
            "submitter_notes": notes,
        }.items()
        if v
    }
    result = run_investigation(artist_name, hints)
    payload: dict = {
        "artist": artist_name,
        "verdict": result.verdict.model_dump() if result.verdict else None,
        "terminated_by": result.terminated_by,
        "budget": result.budget.summary(),
        "model": result.model,
        "completed_at": result.completed_at.isoformat(),
    }
    if result.error:
        payload["error"] = result.error
    if transcript:
        payload["transcript"] = result.transcript
    click.echo(json.dumps(payload, indent=2, default=str))


@cli.command("investigate-from-issue")
def investigate_from_issue() -> None:
    """Phase 3 — read ISSUE_BODY / ISSUE_NUMBER from env, run, post results.

    Designed to run inside `.github/workflows/investigate.yml`. Routes by label:
      - `investigate` label → fresh investigation of a newly submitted artist.
      - `remove` label → re-investigate an existing entry; demote / remove
        only if signals have shifted below `likely_ai`.

    Side effects in both cases:
      - Posts a comment with the verdict + evidence on the originating issue.
      - Opens a PR against `src/{slug}.json` if confidence ≥ AUTO_MERGE_THRESHOLD
        (or, for removals, a PR deleting the file if the new verdict demotes).
      - Applies labels: 'needs-review' or 'low-confidence' as appropriate.
    """
    raise NotImplementedError("Phase 3 — implement against github_io.")


@cli.command("reinvestigate-all")
@click.option("--limit", type=int, default=None, help="Cap entries for one run.")
def reinvestigate_all(limit: int | None) -> None:
    """Phase 4 — walk src/*.json and re-investigate each entry.

    Verdicts can shift over time as platforms reveal more data (or wipe it).
    Triggered by `.github/workflows/reinvestigate.yml` on cron.
    """
    raise NotImplementedError("Phase 4 — implement after Phase 3 settles.")


def main() -> None:
    """Entry point so `python -m investigator.main` works."""
    cli(prog_name="claudio")


if __name__ == "__main__":
    sys.exit(main())
