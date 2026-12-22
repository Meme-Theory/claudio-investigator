# ClAudio Investigator

A public index of music artists whose releases are AI-generated, kept entirely on GitHub: issues are the submissions, Actions run the investigations, and this repository holds the code, the data and the record of every decision.

The audio decides. Neural music generators leave a regular pattern in the sound they produce, and the audio check looks for it. Release dates, databases and listener counts can only raise suspicion, because a new human band looks the same there. The full design is in [`docs/SPEC.md`](docs/SPEC.md).

## Check a file

```bash
pip install -e ".[audio]"
python -m investigator.main check song.mp3 other.m4a
```

```
song.mp3: generator fingerprint found, closest to suno (score 9.1, bar 0.5)
other.m4a: no known fingerprint (score -3.8, bar 0.5)
```

It runs on your own machine, needs no API key and uploads nothing. A song takes about half a second. `--json` prints one JSON object per file.

**"No known fingerprint" does not mean a person made it.** The check knows nine generator families: ACE-Step, ElevenLabs, Lyria, MiniMax, Mureka, Riffusion, Sonauto, Suno and Udio. How well it does on each, and what gets past it, is in [`analysis/audio/README.md`](analysis/audio/README.md).

## What works today

| Part | State |
|---|---|
| Audio check on local files | works |
| Frozen test recordings, checked on every change | works |
| Metadata agent for an artist name (`manual-investigate.yml`) | in use until the steps below replace it. It hears no audio, so its verdict on a new act is a suspicion |
| From a link to an artist-level answer with audio, known lists and disclosures | next, see [`docs/SPEC.md`](docs/SPEC.md) |
| Submissions through the issue forms, quarterly re-checks | not yet |

## Setup for development

Python 3.12.

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev,audio]"    # add "analysis" to train the audio model
pytest
```

The metadata agent also needs API keys:

```bash
cp .env.example .env             # fill in the keys; the file says which are required
python -m investigator.main investigate "Artist Name"
```

## Repo layout

```
investigator/         the audio check, the metadata agent and its tools
scripts/              audio_set.py: add recordings, train the audio model, report results
analysis/audio/       the recordings behind the audio check, as measurements
analysis/             Soul Over AI data and statistics
data/                 investigations.jsonl, the record of agent runs
src/                  curated per-artist records ({slug}.json)
dist/                 generated artists.json (built, not edited)
docs/                 SPEC, METHODOLOGY, SIGNALS, CALIBRATION_NOTES
.github/workflows/    tests, manual-investigate, build-index, investigate, reinvestigate
tests/                pytest and fixtures
```

## Methodology

[`docs/METHODOLOGY.md`](docs/METHODOLOGY.md) explains for the public what the verdicts mean and how to contest one. The project follows [Soul Over AI](https://github.com/xoundbyte/soul-over-ai) in spirit and includes a copy of its data.

## License

- **Code** — MIT. See `LICENSE`.
- **Curated data** (`src/` and `dist/artists.json`) — Open Database License (ODbL) v1.0, with record contents under the Database Contents License (DbCL) v1.0. See `LICENSE-data`.

Downstream uses of the database must attribute as: *"Contains information from ClAudio Investigator, made available under the Open Database License (ODbL)."*
