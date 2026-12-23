# ClAudio Investigator

Public index of AI-generated music artists. GitHub-native: issues are submissions, Actions run investigations, PRs to `src/*.json` are how entries land. The audio decides whether a recording was generated. Metadata supports that decision and never makes it.

**Spec of record:** `docs/SPEC.md`. Everything below is a quick-reference; the spec is authoritative when they conflict.

## Current state

- **Works:** the artist investigation from links and files (`claudio artist`), the audio check on files alone (`claudio check`), the answer for somebody who submits an artist (`claudio investigate`, run by `manual-investigate.yml`), and the frozen recordings and release gates behind the audio check (`analysis/audio/`, `tests.yml`).
- **Not implemented:** `investigate-from-issue`, `reinvestigate-all`. `investigate.yml` and `reinvestigate.yml` call them, so they fail when they run.
- **The index opens** when the gates have held through one new generator release. Until then `src/` stays empty.

## Repo layout

```
investigator/         # Python package
  investigation.py    # one artist investigation: runs the steps below in order
  submission.py       # the answer for somebody who submits an artist: the same steps without files
  pages.py            # links to artist pages: one platform and one ID each
  recordings.py       # titles, dates, versions of a song, and which recording a file is a copy of
  resolve.py          # links -> the artist's pages and dated recordings
  lists.py            # published lists of AI artists
  web.py              # HTTP, at the pace that each service allows
  forms.py            # what the program uses of each service's answers
  credentials.py      # signed labels and tags in a file; signers/ holds the certificates it accepts
  audio.py            # the audio check; audio_model.npz holds its weights and bars
  statements.py       # what the artist says about using AI, and where to read it
  rule.py             # findings -> four answers and a verdict
  report.py           # how an investigation is shown, on the command line and on the web page
  record.py           # evidence from files, and the JSON file per artist that keeps it
  github_io.py, schema.py   # drafts for the issue workflow; only `slug_for` is implemented
src/                  # curated per-artist records: one {slug}.json each
dist/                 # generated artists.json (don't hand-edit)
data/                 # investigations.jsonl: what a language model made of metadata, May to July 2026
analysis/             # Soul Over AI: a clone, the reading of its quotes, statistics
  audio/              # frozen recordings behind the audio check, as measurements (no audio)
scripts/              # audio_set.py (add recordings, train, report); backfill_ledger.py would overwrite the ledger
.github/workflows/    # manual-investigate / tests / build-index / investigate / reinvestigate
tests/                # pytest
docs/                 # SPEC.md, METHODOLOGY.md (public); SIGNALS.md and CALIBRATION_NOTES.md are about the ledger's markers
```

## Stack

- Python 3.12
- `pydantic` v2 for the record, and for the form of what each service answers
- `requests` for HTTP, `python-dotenv` for local env
- `click` for CLI entry (`python -m investigator.main ...`)
- Files: PyAV, numpy, scipy, c2pa-python (extra `audio`). Training the audio model: scikit-learn (extra `analysis`)
- pytest, `responses` and PyYAML for tests
- GitHub Actions for orchestration

## Key conventions

### Artist investigation

- **Look artists up by ID, never by name.** Where a source cannot tell which artist a page belongs to, ask for a better link. `Artist.is_meant` is the one test of whether an entry in MusicBrainz is this artist, and `Artist.is_listed` for a list of AI artists, which also has to have one of their names.
- **Use a page only if something ties it to the artist:** a source, songs in common, or a person who has compared the pages (`--same-artist`, or `ties` in the record). Songs never tie two Spotify pages to each other. `Artist.to_compare` has what still needs a person. Never pass `--same-artist` on from a submission.
- **A documented performer never gets `ai` or `likely_ai`**, whatever the audio, a list or a quote says.
- **But it has to be the performer who makes the new songs.** AI acts use the names of artists who have stopped. After a silence of five years `rule.py` counts no shows or members, and old songs only if they are at least half of all. Otherwise the verdict is about the new songs alone: `since` in the record says from which day on.
- **An old date alone proves nothing.** `Recording.older` is the one test of whether a song is from before the generators.
- **The rule counts songs, not recordings.** `songs()` in `recordings.py` puts the versions of one together.
- **The order of the sample is fixed, and a skipped song never helps.** Whoever sends the files must not be able to choose the result.
- **The numbers in `rule.py` come from measurements in the spec.** Change both together, and measure first.
- **No verdict while a source cannot be read.** Wrap calls in `artist.reading(source)`, which notes the failure for the rule. Describe what you use of an answer in `forms.py`, so that an answer in another form counts as a failure too.
- **Keep to each source's terms.** The table is in the spec, the pace is in `web.py`. Spotify and Deezer give an ID from the link and nothing else.
- **What an artist says counts once somebody has read it:** `--says`, or `analysis/soul-over-ai-quotes.json` with the guide in `analysis/README.md`. Don't let a program judge what YouTube's API returns, because YouTube forbids it. Nothing of it goes into a record.
- **No language model runs in an investigation.** If one is ever added, it quotes and never judges, and it is Haiku: this is supposed to work cheap.
- **Submitters write tags and file names.** All a record gets from them is fixed words for known generators, never a title, a path, other free text or a sharing code.
- **No records of real artists in the repo** until the index opens. Tests use invented names, and fake HTTP at the requests boundary (`responses` library) and the clock in `web.py`. Don't mock our own functions.

### Submissions

- **Whoever submits can be anyone.** Only their links count. `--same-artist`, `--says` and their own words don't.
- **A name alone gets no verdict**, and neither does the page of an artist with another name than the one submitted.
- **A verdict has to hold for every link that was submitted**, also for one that nobody knows or that is no artist page, and only if every source could be read. Otherwise the answer is `unclear`.
- **Of what they type, the answer repeats the name and artist pages, cut down to platform and ID.** It is public, and anything else would look like our own words.
- **The verdict is shown under the name they typed**, so that must not read as another one than the artist's. `_is` in `submission.py` is the test.
- **`manual-investigate.yml` has no secrets and a read-only token**, because strangers start it. The script reads what they type from `$GITHUB_EVENT_PATH`. Never put it into a script, nor into `env`, which the public log shows. The workflow commits nothing.
- **`meme-engine-web` reads the answer.** The contract is in the spec, and tests check our side. Change it on both sides together.

### Audio check

- **"No known fingerprint" is never reported as "human".** The check knows the generators it was trained on.
- **Don't tune on the test half.** `scripts/audio_set.py report` and the gates in `tests/test_audio_set.py` use it. Choose settings by cross-validation on the training half, which `train` prints.
- **Don't lower a gate to get a change through.** Gates are in the spec.
- **`load`, `spectrum`, `speeds` and `features` in `audio.py` are frozen with the recordings.** `analysis/audio/*.npz` holds their output, so changing them means measuring every recording again, which needs the audio files. `inputs`, which scales those measurements for the model, can change freely: retrain afterwards.
- **No audio, usernames or prompts in the repo.** Measurements, IDs, dates and licences only.

### Index and ledger

- **Verdicts have five values:** `ai | likely_ai | unclear | likely_human | human`. No booleans.
- **One JSON file per artist** under `src/{slug}.json`. Slug = lowercase, hyphenated, ASCII.
- **Never edit `dist/artists.json` by hand** — it's built from `src/`.
- **`data/investigations.jsonl` is closed.** Its verdicts come from metadata alone, so an `ai` there is a suspicion. To find out about an artist, run an investigation: it costs nothing.

## Env vars

None is required. `.env.example` describes both.

- `MUSICBRAINZ_USER_AGENT` — how the program introduces itself, to every source.
- `YOUTUBE_API_KEY` — `claudio artist` then shows what a channel says about itself. Not for a workflow: whoever shows YouTube's data to others needs a privacy policy that visitors agree to.

## Don'ts (project-specific traps)

- **Don't add paid APIs.** Apple Music ($99/yr), Amazon Music, SoundCloud — all explicitly out of scope. Stay free-tier. Spotify removed itself from the free tier in 2026 — same reason.
- **Don't silently swallow errors.** A real error (HTTP 403, auth failure, etc.) means a source genuinely doesn't work for us — find the root cause. Do NOT wrap raises in graceful-return decorators to clean up logs; that installs a permanent silent-failure mode.
- **Don't let metadata settle a verdict on the audio.** Being new, undocumented or prolific raises suspicion and nothing more.
- **Don't merge an entry that no person has checked.** They compare the marked files with what the platforms play.

## Decisions

### Resolved 2026-05-17

- **License:** MIT for code, ODbL v1.0 for the curated data (record contents under DbCL v1.0). See `LICENSE` and `LICENSE-data`.
- **Slug collision:** First artist with a given name takes the bare slug; subsequent collisions get a `{slug}-{genre}-{country_code}` disambiguator (e.g. `echo`, then `echo-rap-us`). Numeric suffix is the last-resort fallback. Implemented in `investigator/github_io.py::slug_for`.
- **Anonymity:** Public attribution under the user's real GitHub account. No proxy/rotation. Drop "alt account" framing wherever you find it.
- **Removal flow:** Same issue tracker, `remove` label, the artist is investigated again. Template at `.github/ISSUE_TEMPLATE/remove.yml`. `investigate.yml` triggers on both `investigate` and `remove`; `main.py::investigate-from-issue` routes by label.

### Resolved 2026-12-22

- **Record format:** our own, in the spec. Soul Over AI's schema has no place for evidence. IDs are kept per platform as there, so entries can be matched.
- **API response caching:** none in the artist investigation. One takes six to ten calls, and lists have to be current.

### Pending

1. **Submission dedup window** (lean: short-circuit if existing entry <90d old) — settle once issues are wired up and real submissions come in.

## Running things

```bash
pip install -e ".[dev,audio]"
pytest

# An artist, from links and audio files; no key needed
python -m investigator.main artist LINK [FILE...] [--says yes|partly QUOTE LINK] [--record FOLDER]

# Files alone; no key needed
python -m investigator.main check song.mp3 other.m4a

# What somebody gets who submits an artist; no key needed
python -m investigator.main investigate "Artist Name" --spotify-url LINK

# Audio model: measure new recordings, retrain, see results on the test half (extra: analysis)
python scripts/audio_set.py add LISTING.csv NAME
python scripts/audio_set.py train
python scripts/audio_set.py unseen
python scripts/audio_set.py report

# Soul Over AI statistics
python analysis/eda.py
```
