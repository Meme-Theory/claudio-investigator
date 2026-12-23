# analysis/

- `audio/`: the recordings behind the audio check, as measurements. It has its own [README](audio/README.md).
- `soul-over-ai/`: a copy of [Soul Over AI](https://github.com/xoundbyte/soul-over-ai), a closed project, at the commit in `COMMIT.txt`. The artist investigation looks artists up in it.
- `soul-over-ai-quotes.json`: what the quotes in it say about using AI. The investigation uses this too.
- `eda.py`: statistics on the list. It writes `marker_priors.json`, how often its editors gave each marker, with and without a disclosure, and `calibration_set.json`, a sample of 200 entries in four tiers. `../docs/CALIBRATION_NOTES.md` has the findings.

## Reading the quotes

`soul-over-ai-quotes.json` has the ID of every entry whose notes quote words that name AI, 293 of 1,375, and what the artist says there about how the sound is made:

| Value | Entries | Meaning |
|---|---|---|
| `"yes"` | 115 | AI makes the music or the songs. Or they call themselves an AI band, artist or singer, or their music AI music. Suno and Udio make complete songs, so naming one of them as the maker of the music is enough. |
| `"partly"` | 167 | AI has a part in the sound, or is used for the music without saying how much: only the voice, some of the songs, "AI-assisted", "a blend of human creativity and AI". Also if it is said only of an album, of some songs or videos, or of the label. |
| `null` | 11 | Nothing about the sound: only lyrics, pictures or videos, or AI in general. Or the words are not the artist's own. |

In doubt it is the weaker one.

A language model read them, twice. The second pass had this guide and not the first one's results. They agreed on 271 of the 293, and where they did not, the weaker value stands. Eleven were lowered afterwards: eight are about an album or some of the songs or videos, one is about the label, and in two the words are mostly somebody else's. If you read a quote differently, change its value in a pull request. `tests/test_lists.py` checks that no quote is without one.

The list's own field, `disclosure`, is a poor guide to this:

| `disclosure` | Entries | With such a quote | `"yes"` | `"partly"` | `null` |
|---|---|---|---|---|---|
| confirmed | 215 | 154 | 59 | 89 | 6 |
| partial | 180 | 89 | 28 | 59 | 2 |
| full | 21 | 19 | 11 | 7 | 1 |
| none | 959 | 31 | 17 | 12 | 2 |

## Strata for `calibration_set.json`

- **Tier 1 (50):** SOA entries with `disclosure ∈ {confirmed, full}` — the list says that the artist discloses it
- **Tier 2 (50):** SOA entries with `disclosure == partial` — likely positives with some uncertainty
- **Tier 3 (50):** SOA entries with `disclosure == none` AND 3+ markers — strong community signal, unverified
- **Tier 4 (50):** SOA entries with `disclosure == none` AND 0–1 markers — genuinely ambiguous
- **Tier 5 (50):** Human controls — picker's choice from your own listening, must satisfy ALL of:
  - present in MusicBrainz (has an MBID)
  - has Discogs physical release (vinyl, CD, or cassette pressing)
  - has concert history (Songkick / Bandsintown listings or documented tours)
  - pre-2020 catalog start (earliest release ≥ 5 years old)

## Populating tier 5 — `human_controls.json`

Copy `human_controls.template.json` to `human_controls.json` and replace the
example entries with your 50 picks. The template has three worked examples
showing the expected fields; the criteria above all four must hold for each
entry.

**Field reference:**

| Field | Required | How to find it |
|---|---|---|
| `id` | yes | a lowercase-hyphenated slug for the artist (any unique identifier works) |
| `name` | yes | display name as it appears in MusicBrainz |
| `spotify` | recommended | the 22-char ID from `open.spotify.com/artist/{id}` |
| `apple` | optional | the numeric ID from `music.apple.com/.../artist/{name}/{id}` |
| `youtube` | optional | the channel ID (`UC...`) from `youtube.com/channel/{id}` |
| `note` | recommended | one-line note citing your evidence for the four criteria (MBID, a Discogs release, a tour year, a debut year) |

**Picking strategy:**

- Use your own listening.
- Mix genres deliberately. 50 indie-rock artists would over-fit the
  calibration to one sound; pick across rock, hip-hop, electronic, jazz, folk,
  classical, world, etc.
- Mix eras. Some legacy artists (Aretha Franklin, Joni Mitchell) and some
  contemporary (Bon Iver, Phoebe Bridgers) — diversity helps catch
  failures that correlate with age of catalog.
- Easy bar to clear: anyone with a Wikipedia page, a Bandcamp with vinyl, and
  documented tours will satisfy all four. If you're unsure about an artist,
  pick someone else.

Once `human_controls.json` exists, re-run `python analysis/eda.py` and the
tier-5 entries will be appended to `calibration_set.json` automatically.

## `marker_priors.json` schema

```jsonc
{
  "generated_at": "2026-05-17T...",
  "corpus_size": 1375,
  "markers": {
    "ai-visuals": {
      "raw_freq": 0.42,
      "freq_when_disclosed": 0.81,
      "freq_when_undisclosed": 0.35,
      "lift": 2.31
    },
    // ...one per marker observed in SOA...
  },
  "cooccurrence": {
    "ai-visuals|anonymous": 0.67,
    // ...upper-triangular pairs...
  },
  "platform_coverage": {
    "spotify": 0.95,
    "youtube": 0.62,
    // ...for disclosed-AI entries only...
  }
}
```

## Reproducibility

- Vendor SOA at a specific commit (`analysis/soul-over-ai/COMMIT.txt`) so re-running EDA later produces identical priors.
- `eda.py` should be idempotent: re-running with no code change produces byte-identical `marker_priors.json` and `calibration_set.json`.
