# ClAudio Investigator

Public index of AI-generated music artists. GitHub-native: issues are submissions, Actions run investigations, PRs to `src/*.json` are how entries land. The audio decides whether a recording was generated. Metadata and a language model support that decision and never make it.

**Spec of record:** `docs/SPEC.md`. Everything below is a quick-reference; the spec is authoritative when they conflict.

## Current state

- **Works:** the artist investigation from links and files (`claudio artist`), the same check on files alone (`claudio check`), the frozen recordings and release gates behind it (`analysis/audio/`, `tests.yml`), and the metadata agent behind `manual-investigate.yml`.
- **Next:** reading an artist's own disclosures, then `manual-investigate.yml` switches to the artist investigation. Details are in the spec.
- **Not implemented:** `investigate-from-issue`, `reinvestigate-all`. `investigate.yml` and `reinvestigate.yml` call them, so they fail when they run.
- The metadata agent (`agent.py`, `rubric.py`, `budget.py`, `tools/`) goes when the workflow switches. Until then, fix what breaks in it and don't extend it.

## Repo layout

```
investigator/         # Python package
  investigation.py    # one artist investigation: runs the steps below in order
  pages.py            # links to artist pages: one platform and one ID each
  recordings.py       # titles, dates, versions of a song, and which recording a file is a copy of
  resolve.py          # links -> the artist's pages and dated recordings
  lists.py            # published lists of AI artists
  web.py              # HTTP for resolve.py and lists.py, at the pace each service allows
  credentials.py      # signed labels and tags in a file; signers/ holds the certificates it accepts
  audio.py            # the audio check; audio_model.npz holds its weights and bars
  rule.py             # findings -> four answers and a verdict
  record.py           # evidence from files, and the JSON file per artist that keeps it
  agent.py, rubric.py, budget.py, schema.py   # the metadata agent
  tools/              # one file per API (itunes, musicbrainz, deezer, ...)
src/                  # curated per-artist records: one {slug}.json each
dist/                 # generated artists.json (don't hand-edit)
data/                 # investigations.jsonl — append-only run ledger (one JSON row per workflow run)
analysis/             # Soul Over AI clone and its EDA (eda.py, priors, calibration set)
  audio/              # frozen recordings behind the audio check, as measurements (no audio)
scripts/              # audio_set.py (add recordings, train, report), backfill_ledger.py
.github/workflows/    # manual-investigate / tests / build-index / investigate / reinvestigate
tests/                # pytest, fixtures for offline tool tests
docs/                 # SPEC.md, METHODOLOGY.md (public), SIGNALS.md (markers), CALIBRATION_NOTES.md
```

## Stack

- Python 3.12
- `anthropic` SDK (Haiku 4.5: `claude-haiku-4-5` alias, `claude-haiku-4-5-20251001` pinned)
- `pydantic` v2 for schema
- `requests` for HTTP, `python-dotenv` for local env
- `click` for CLI entry (`python -m investigator.main ...`)
- Artist investigation and audio check: PyAV, numpy, scipy, c2pa-python (extra `audio`). Training the audio model: scikit-learn (extra `analysis`)
- pytest for tests
- GitHub Actions for orchestration

## Key conventions

### Artist investigation

- **Look artists up by ID, never by name.** Where a source cannot tell which artist a page belongs to, ask for a better link. `Artist.is_meant` is the one test of whether an entry somewhere is this artist.
- **Use a page only if something ties it to the artist:** a source, songs in common, or a person who has compared the pages (`--same-artist`, or `ties` in the record). Never pass `--same-artist` on from a submission.
- **A documented performer never gets `ai` or `likely_ai`**, whatever the audio, a list or a quote says.
- **But it has to be the performer who makes the new songs.** AI acts use the names of artists who have stopped. After a silence of five years `rule.py` counts no shows or members, and old songs only if they are at least half of all. Otherwise the verdict is about the new songs alone: `since` in the record says from which day on.
- **An old date alone proves nothing.** `Recording.older` is the one test of whether a song is from before the generators.
- **The rule counts songs, not recordings.** `songs()` in `recordings.py` puts the versions of one together.
- **The order of the sample is fixed, and a skipped song never helps.** Whoever sends the files must not be able to choose the result.
- **The numbers in `rule.py` come from measurements in the spec.** Change both together, and measure first.
- **No verdict while a source cannot be read.** Wrap calls in `artist.reading(source)`, which notes the failure for the rule.
- **Keep to each source's terms.** The table is in the spec, the pace is in `web.py`. Spotify, YouTube and Deezer give an ID from the link and nothing else.
- **Submitters write tags and file names.** All a record gets from them is fixed words for known generators, never a title, a path, other free text or a sharing code.
- **No records of real artists in the repo** until the index opens. Tests use invented names.

### Audio check

- **"No known fingerprint" is never reported as "human".** The check knows the generators it was trained on.
- **Don't tune on the test half.** `scripts/audio_set.py report` and the gates in `tests/test_audio_set.py` use it. Choose settings by cross-validation on the training half, which `train` prints.
- **Don't lower a gate to get a change through.** Gates are in the spec.
- **`load`, `spectrum`, `speeds` and `features` in `audio.py` are frozen with the recordings.** `analysis/audio/*.npz` holds their output, so changing them means measuring every recording again, which needs the audio files. `inputs`, which scales those measurements for the model, can change freely: retrain afterwards.
- **No audio, usernames or prompts in the repo.** Measurements, IDs, dates and licences only.

### Metadata agent, ledger and records

- **Model:** Haiku 4.5 ONLY for investigation. No Opus, no Sonnet — the rubric is supposed to work cheap.
- **Prompt caching:** system prompt + tool schemas cached per investigation (they're stable).
- **Tool-use loop terminates on `submit_verdict`** (declared as a tool, but acts as a sentinel — see `investigator/agent.py`).
- **Budget is enforced before every API call**, not just at the end (`investigator/budget.py`).
- **Verdicts have five values:** `ai | likely_ai | unclear | likely_human | human`. No booleans.
- **One JSON file per artist** under `src/{slug}.json`. Slug = lowercase, hyphenated, ASCII.
- **Never edit `dist/artists.json` by hand** — it's built from `src/`.
- **Tool functions return plain dicts** (not Pydantic) — the agent serializes them as `tool_result` content.
- **Tests mock HTTP at the requests boundary** (`responses` library). Don't mock our own tool functions.
- **Quick-answer lookup:** before dispatching `manual-investigate.yml` for an artist, grep `data/investigations.jsonl` for the name. If there's a row with confidence ≥ 0.85 (or any verdict ≠ `unclear` from the latest rubric), prefer it over a fresh run. The ledger is the primary source for "did we check X?"; the workflow is what populates it.
- **Workflow has a built-in preflight skip.** The first step of `manual-investigate.yml` greps the ledger and exits-0 without running the agent when there's a confident-enough (≥ 0.85), recent-enough (< 90 days) verdict already on file. To force a re-investigation, either age out the existing row or delete it from `data/investigations.jsonl`. Thresholds are inline constants in the workflow's preflight step.
- **Ledger is dedup-on-write, validated, and regression-aware.** One row per artist — case-insensitive, whitespace-collapsed match. The new row is rejected (workflow step fails) if it's missing required fields, has an invalid verdict enum, or has out-of-range confidence. If the new verdict flips the AI↔human boundary against an existing row WITHOUT a confidence increase, the prior row is preserved as `previous_verdict` on the new row with a `regression_note` — the swap still happens (latest wins), but the history is auditable. Failed runs (agent didn't submit a verdict) are not logged at all.

## Env vars

Tools live in three tiers based on what's actually required to run them.
See `.env.example` for the full reference.

**Required for the minimum viable agent run** (Anthropic + the two tools
the user has tokens for as of 2026-05-17):
- `ANTHROPIC_API_KEY` — Claude API itself
- `YOUTUBE_API_KEY` — `get_youtube_channel`
- `GENIUS_TOKEN` — `get_genius_lyrics`

**No account needed** (these tools work out of the box):
- iTunes Search API — `lookup_itunes`
- MusicBrainz — `lookup_musicbrainz`. Set `MUSICBRAINZ_USER_AGENT` to a
  descriptive UA per their policy (default in `.env.example` is fine).

**Optional** (free dev accounts — agent adapts gracefully without them):
- `DISCOGS_TOKEN` — `lookup_discogs` (physical-release evidence is a strong human artifact path; without it we lose continuity-check (c)).
- `LASTFM_API_KEY` — `get_lastfm_artist` (listener counts, listener-history curve).

`claudio artist` and `claudio check` need no key. `claudio artist` sends `MUSICBRAINZ_USER_AGENT` if it is set.

**No Spotify tool:** the Web API requires the app owner to hold a Spotify Premium subscription. `popularity-follower-mismatch` runs on Deezer fans and Last.fm listeners, `suno-duration-cap` on Deezer top-track durations and YouTube video durations.

**Not implemented:** the vision tool (`analyze_album_art`). It stays unregistered in `tools/__init__.py::_MODULES`.

## Don'ts (project-specific traps)

- **Don't add paid APIs.** Apple Music ($99/yr), Amazon Music, SoundCloud — all explicitly out of scope. Stay free-tier. Spotify removed itself from the free tier in 2026 — same reason.
- **Don't silently swallow tool errors.** A real error (HTTP 403, auth failure, etc.) means a tool genuinely doesn't work for us — find the root cause and either fix the config or remove the tool from `tools/__init__.py::_MODULES`. Do NOT wrap raises in graceful-return decorators to clean up logs; that installs a permanent silent-failure mode.
- **Don't let metadata settle a verdict on the audio.** Being new, undocumented or prolific raises suspicion and nothing more.
- **Don't grow the marker set.** Markers belong to the metadata agent, which is on its way out.
- **Don't let the agent loop run unbounded.** `budget.py` enforces 12 iterations / 20k tokens / $0.50 — never relax these in code, only via deliberate config.
- **Don't auto-merge PRs below the configured threshold.** Default 0.90 confidence (open decision #1).

## Decisions

### Resolved 2026-05-17

- **License:** MIT for code, ODbL v1.0 for the curated data (record contents under DbCL v1.0). See `LICENSE` and `LICENSE-data`.
- **Slug collision:** First artist with a given name takes the bare slug; subsequent collisions get a `{slug}-{genre}-{country_code}` disambiguator (e.g. `echo`, then `echo-rap-us`). Numeric suffix is the last-resort fallback. Implemented in `investigator/github_io.py::slug_for`.
- **Anonymity:** Public attribution under the user's real GitHub account. No proxy/rotation. Drop "alt account" framing wherever you find it.
- **Removal flow:** Same issue tracker, `remove` label, agent re-investigates. Template at `.github/ISSUE_TEMPLATE/remove.yml`. `investigate.yml` triggers on both `investigate` and `remove`; `main.py::investigate-from-issue` routes by label.

### Resolved 2026-12-22

- **Record format:** our own, in the spec. Soul Over AI's schema has no place for evidence. IDs are kept per platform as there, so entries can be matched.
- **API response caching:** none in the artist investigation. One takes six to ten calls, and lists have to be current.

### Pending

1. **Auto-merge threshold** (default 0.90) — replaced by the rule in the spec when the workflow switches; until then it stays.
2. **Submission dedup window** (lean: short-circuit if existing entry <90d old) — settle once issues are wired up and real submissions come in.

## Running things

```bash
pip install -e ".[dev,audio]"
pytest

# An artist, from links and audio files; no key needed
python -m investigator.main artist LINK [FILE...] [--record FOLDER]

# Files alone; no key needed
python -m investigator.main check song.mp3 other.m4a

# Metadata agent; needs the keys above and spends API credit
python -m investigator.main investigate "Artist Name"

# Audio model: measure new recordings, retrain, see results on the test half (extra: analysis)
python scripts/audio_set.py add LISTING.csv NAME
python scripts/audio_set.py train
python scripts/audio_set.py unseen
python scripts/audio_set.py report

# Soul Over AI statistics
python analysis/eda.py
```

## Cost ceiling

Per agent investigation: $0.50 hard kill, 12 iterations, 20k tokens, 2 vision passes. Median expected $0.03–0.10 at Haiku 4.5 pricing.
