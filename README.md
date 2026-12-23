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

It runs on your own machine, needs no API key and uploads nothing. A song takes about half a second. `--json` prints one JSON object per file. Some generators also sign their files, and the check reads that label too.

**"No known fingerprint" does not mean a person made it.** The check knows nine generator families: ACE-Step, ElevenLabs, Lyria, MiniMax, Mureka, Riffusion, Sonauto, Suno and Udio. How well it does on each, and what gets past it, is in [`analysis/audio/README.md`](analysis/audio/README.md).

## Investigate an artist

```bash
python -m investigator.main artist LINK [FILE...]
```

`LINK` is the artist's page on Spotify, Apple Music, YouTube, Deezer or MusicBrainz. Without files, the command says which songs to check. They are chosen at random, and in the same order for everyone, so start at the top. With files of the first three:

```
Artist: Example Artist
  - https://open.spotify.com/artist/0ExampleArtist00000001 (given)
  - https://music.apple.com/us/artist/1234567890 (MusicBrainz)
  - https://musicbrainz.org/artist/0e7a4a5c-1111-4111-8111-111111111111 (MusicBrainz)
  - 6 songs from 2024 to 2025

ai: most releases are generated

  Was the audio generated?        most releases (a generator's mark in 3 of 3 songs checked)
  Is that disclosed?              none found (no statement by the artist in the sources read)
  Is this page the artist's own?  own (MusicBrainz has no other artist there)
  Is there a real performer?      unknown (no live shows, band memberships or body of older work found)

Recordings checked
  - 2024-11-15   3:12  Slow River: generator fingerprint found, closest to suno (score 7.2, bar 0.5)
  - 2025-02-07   2:48  Glass Houses: generator fingerprint found, closest to suno (score 8.5, bar 0.5)
  - 2025-06-20   3:31  Northern Line: generator fingerprint found, closest to suno (score 8.4, bar 0.5)

For a person
  - Listen, and compare the files with what is published: Slow River, Glass Houses, Northern Line

To read. If the artist speaks of using AI there, add it with --says
  - read the bio on https://open.spotify.com/artist/0ExampleArtist00000001
```

It asks Apple, MusicBrainz and two published lists of AI artists about the links, needs no API key, and uploads no audio. You can give links on several platforms. If nothing shows that they belong to the same artist, the command stops, so that nobody is judged by somebody else's songs. Once you have compared the pages yourself, confirm it with `--same-artist`. `--record FOLDER` keeps the evidence in a JSON file and builds on it the next time.

If the artist speaks of using AI on one of the pages to read, or elsewhere, pass on their words, with "yes" if AI makes the music and "partly" if it has a part in it or they leave that open:

```bash
python -m investigator.main artist LINK [FILE...] --says partly "AI-assisted vocals" https://example.com/interview
```

The rule behind the verdict, with the measurements behind its numbers, is in [`docs/SPEC.md`](docs/SPEC.md).

## What works today

| Part | State |
|---|---|
| Audio check on local files | works |
| Artist investigation from links and files | works on your own machine |
| Answers from public sources about an artist that somebody submits (`manual-investigate.yml`) | works. It hears no audio, so most new acts come back as `unclear` |
| Frozen test recordings, checked on every change | works |
| Submissions through the issue forms, quarterly re-checks | not yet |

## Setup for development

Python 3.12.

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev,audio]"    # add "analysis" to train the audio model
pytest
```

Nothing needs an API key. [`.env.example`](.env.example) lists two optional settings.

## Repo layout

```
investigator/         the artist investigation and the audio check
scripts/              audio_set.py: add recordings, train the audio model, report results
analysis/audio/       the recordings behind the audio check, as measurements
analysis/             a copy of Soul Over AI's data, the reading of its quotes, and statistics
data/                 investigations.jsonl, verdicts from metadata alone, May to July 2026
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

Data by others, each under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/):

- [Soul Over AI](https://souloverai.com), a list of AI artists: a copy in `analysis/soul-over-ai/`. In `analysis/`, what the quotes in it mean, and statistics.
- [loved.music AI artists](https://huggingface.co/datasets/VernonLovedMusic/loved-music-ai-artists), a list by the team of loved.music: read at every investigation, no copy here.
- The [C2PA trust lists](https://github.com/c2pa-org/conformance-public): unchanged copies in `investigator/signers/`.

The recordings behind the audio check come from several datasets. [`analysis/audio/README.md`](analysis/audio/README.md) names each with its licence.
