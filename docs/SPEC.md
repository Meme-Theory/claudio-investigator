# Specification

ClAudio Investigator is a public index of music artists whose releases are AI-generated. This is the spec of record. `README.md` says how to run things, and `analysis/audio/README.md` says how the audio check was built and how well it does.

## Principles

1. **The audio decides.** Whether a recording was generated is answered by the recording itself, or by the artist saying so. Recent release dates, missing database entries and low listener counts show that an act is new or little known. They can raise suspicion, never settle it. Measured: calling every act with a first release in 2024 or later AI catches 195 of 200 artists who disclosed using AI, and also 18 of the 30 new human acts on one festival bill.
2. **"Nothing found" is not "human".** The audio check knows the generators it was trained on, and no others.
3. **Unknown stays unknown.** Missing evidence is reported as missing. It counts for neither side.
4. **Every answer shows its evidence:** the recordings with their scores and dates, the quoted disclosure, the links.
5. **An artist is an ID, not a name.** Names are shared.
6. **Free and permitted sources only.** No paid APIs, and no automated collection where a service's terms forbid it.
7. **The repository is the product.** Code, data, tests and the record of every decision live here. Nothing else has to be kept running.

## What exists

| Part | State |
|---|---|
| Audio check on local files: `python -m investigator.main check FILE...` | works |
| Frozen recordings and release gates: `analysis/audio/`, run by `tests.yml` | works |
| Resolve, known lists, credentials, rule, record | next |
| Disclosures and write-up. Then `manual-investigate.yml` switches to the steps below, and `agent.py`, `rubric.py` and `budget.py` go | after that |
| Public index, with a way to contest an entry | when the gates have held through one new generator release |
| Metadata agent behind `manual-investigate.yml` | in use until the switch. It hears no audio, so its verdict on a new act is a suspicion |
| Issue forms and the quarterly re-check | the workflows exist, the commands they call do not |

## How an investigation works

```
link -> artist and recordings -> known lists -> credentials -> audio check -> disclosures -> rule -> record
```

| Step | What it does |
|---|---|
| Resolve | Turns a platform link into an artist ID and a list of recordings. A bare name returns candidates to choose from, never a verdict. |
| Known lists | Looks the ID up in Soul Over AI (vendored in `analysis/soul-over-ai/`) and the [loved.music list](https://huggingface.co/datasets/VernonLovedMusic/loved-music-ai-artists) (CC BY 4.0). Both use Spotify artist IDs, which a Spotify link contains, so no Spotify API is needed. |
| Credentials | Asks the generator's own checker about a submitted file, such as [Suno's](https://suno.com/suno-credentials). A hit settles the question. A miss means nothing. EU law now [requires generators to mark their output](https://www.goodwinlaw.com/en/insights/publications/2026/08/alerts-technology-dpc-eu-ai-act-transparency-obligations-now-in-force), so expect more checkers like it. |
| Audio check | Scores up to 12 recordings spread across the release dates and keeps every score. |
| Disclosures | A language model reads bios, descriptions and label text and returns quotes with links. It never sets a verdict or a confidence. Claude Haiku 4.5. |
| Rule | Turns the findings into the four answers below. Plain code with tests. |
| Record | One JSON file per artist ID, with the submitted link, scores, dates and model version. |

### Four answers

| Question | Values | Decided by |
|---|---|---|
| Was the audio generated? | most releases, some releases, none found, unclear, not enough audio | audio check, with dates |
| Is that disclosed? | yes, partly, no | quoted text or a platform's label |
| Is this page one artist's own? | own, shared by name, mixed releases | IDs, labels, dates |
| Is there a real performer? | documented, unknown | live shows, credits, press (`docs/ITTY_BITTY_LIVING_SPACE.md` lists what to look for) |

### Rule for "was the audio generated?"

1. A recording released before 2023 is clear unless its date is disputed. No generator the check knows existed then.
2. "Most" needs at least three scored recordings, with a fingerprint in more than half.
3. "Some" needs a fingerprint in at least two. Someone listens to them before it is published.
4. A single fingerprint goes to a listener. It never labels an artist.
5. Fewer than three scored recordings give "not enough audio", unless the artist is on a known list or has disclosed. A single submitted file still gets an answer about that file.
6. If the audio shows nothing but the act is new, undocumented and prolific, the answer is "unclear" and it goes to a listener. Confirmed cases become training examples. That is how a new generator gets noticed.

## The audio check

`investigator/audio.py` averages the spectrum of up to four minutes of a recording and measures three things that a neural generator's upsampling layers leave behind: faint steady lines, the regular spacing they repeat at, and a slow ripple across the band. A linear model with one class per generator turns them into a score. A score above the bar means a known fingerprint was found. It runs on a CPU in under a second per song, needs no API key and sends nothing anywhere.

It cannot tell which part of a recording was generated, and there are known ways past it. Other neural tools leave traces of the same kind: a voice lifted out of an old record with a stem splitter can pass for a generated one if the model never met that splitter. `analysis/audio/README.md` lists the limits with measurements.

### Release gates

The frozen recordings are split by artist. The model is trained on one half. The other half decides whether it may be used, and `tests/test_audio_set.py` checks it on every change:

- no human artist labelled "most"
- under 1% of human recordings with a fingerprint, in every genre
- a fingerprint in at least 85% of recordings by each generator

Settings are chosen by cross-validation on the training half, never on the test half. Retrain when a generator ships a new version, or when the newest quarter's recordings fall below a gate. The steps are in `analysis/audio/README.md`.

### Where the audio comes from

| Source | Position |
|---|---|
| A file the submitter supplies | The only source in use. |
| Apple previews | The [terms](https://performance-partners.apple.com/search-api) allow streaming them to promote the music and forbid saving or caching. Needs permission. |
| Deezer's AI label on album pages | The [terms](https://www.deezer.com/legal/cgu) forbid automated collection. Link to the page for a manual look, or ask for a licence. |

## Contract with meme-engine-web

`meme-engine-web` dispatches `manual-investigate.yml` and finds its run by the title `Investigate: <artist>`. It reads the artifact `verdict-{run_id}` and one of five verdicts: `ai`, `likely_ai`, `unclear`, `likely_human`, `human`. Keep all of these. After the switch, the first two answers determine the verdict.
