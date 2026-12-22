# Rewrite proposal: let the audio decide

**Status:** proposed 2026-12-22, not implemented. If accepted, this replaces `CLAUDIO_INVESTIGATOR_DEV_PLAN_1.md` as the spec of record.

## In short

The current system reads catalogue metadata and asks a language model to infer how the music was made. Metadata shows how new and how well documented an act is. That goes along with being AI, but a new band nobody has written up yet looks the same, and metadata says nothing about individual tracks. The sound does: neural generators leave regular peaks in the spectrum that a small linear model can find.

The dev plan chose "behavior over audio" and kept audio as a "tiebreaker, never primary evidence" (North Star and Phase 5). The measurements below say to turn that around:

- **An audio check** decides whether a recording was generated.
- **Metadata** decides only whose page and whose recording it is.
- **A language model** only reads disclosures and writes the explanation. It never sets a verdict or a confidence.

## What the current system decides

One rule, "first iTunes release in 2024 or later means AI", reproduces 34 of the 37 verdicts in `data/investigations.jsonl`. Here is that rule, and a stronger one that also uses MusicBrainz, on artists whose status is known:

| | First release 2024 or later | ...and no typed MusicBrainz entry |
|---|---|---|
| Artists who disclosed using AI, caught | 195 of 200 | 79 of 96 (random sample) |
| New human acts on a 2027 festival bill, wrongly flagged | 18 of 30 | 3 of 30 |
| Established human acts with a filmed live session, wrongly flagged | 1 of 302 | at most 1 of 302 |

Acts booked for a large festival are the well-documented end of new music, so expect the last column to do worse on unsigned acts.

Why it ended up there:

1. **It never saw a human example.** Phase 0 compared disclosed AI artists with undisclosed ones from the same AI-artist list, so its "lift" numbers measure disclosure. The planned human controls required a pre-2020 catalogue, a physical release and a concert history (`docs/CALIBRATION_NOTES.md`, tier 5). Those acts pass the date rule, so they would have hidden the problem. The set was never filled in, and the acceptance bar was never run.
2. **Its independent signals mostly restate one fact.** `2024-onwards`, `no-musicbrainz` and `popularity-follower-mismatch` all follow from being new and little known. The rubric puts them in three separate categories, and three categories is all it asks for before a confidence of 0.90. Nine of the ledger's 14 AI verdicts rest on exactly those three categories.
3. **Absence is used as proof.** An early release date can clear a recording. A recent one cannot convict it. The same goes for vinyl, press and MusicBrainz entries.
4. **A name is not an artist.** The unit of work is a name string. `investigator/tools/itunes.py:83` and `discogs.py:93` take the first search hit without checking its name.
5. **Rule B turns a shared name into a verdict.** `investigator/rubric.py:274` orders `ai` at 0.90, and the validator at `schema.py:90` rejects any human verdict. On that festival bill, 21 of 53 acts share their exact name with another artist on Apple or Deezer. Squatting on real artists' pages does happen, but it has to be judged recording by recording.
6. **Fixes were tuned on one case.** Eight rubric commits in 86 minutes on 2026-05-28 all chase the same track, which had been identified by ear. No tool in the system could hear it.
7. **One verdict answers four questions:** was the audio generated, was that disclosed, is the page the artist's own, and is the performer real.

## What the audio shows

Method, after [arXiv 2506.19108](https://arxiv.org/abs/2506.19108): average the spectrum over 30 seconds, subtract the local floor, keep 5-15 kHz, and give the remaining peaks to a logistic regression. Every clip first goes through the same AAC encoder, so the model cannot learn which codec a data set came in. The paper keeps up to 16 kHz. This stops at 15 kHz because Opus, the codec YouTube uses, leaves its own mark at 15.6 kHz: with it included, 18% of human clips scored above the bar after passing through Opus, against 4% without it.

```python
db    = mean over time of 10*log10(|rfft(frame)|**2)      # 44.1 kHz, 8192-point Hann, hop 4096
floor = moving_average(moving_minimum(db, 33), 33)
peaks = clip(db - floor, 0, 5)[5 kHz .. 15 kHz]           # then scaled so the highest peak is 1
score = weights @ peaks + intercept
```

Trained and tested on openly licensed audio only: generated songs from [ai-music-deduplicated](https://huggingface.co/datasets/ai-music/ai-music-deduplicated) and human recordings from the [Free Music Archive](https://huggingface.co/datasets/benjamin-paine/free-music-archive-small), all made before generators existed. The bar is set so that 1% of human training clips score above it.

| Clips | Number | Above the bar |
|---|---|---|
| Suno | 224 | 89% |
| Udio | 122 | 93% |
| Mureka | 182 | 98% |
| Riffusion | 138 | 89% |
| Sonauto | 120 | 68% |
| Human, 2011-2012 (cross-validated) | 528 | 0.9% |
| Human, 2015, artists never trained on | 525 | 0.8% |
| of those, electronic | 104 | 2.9% |
| Human, after Opus at 64 to 160 kbps | 175 | 4.0% (12% at 96 kbps) |

One 30-second clip takes a little over a second of CPU. There is no API cost. The prototype is one script plus its weights. It stays out of the repo until this plan is accepted, because `CLAUDE.md` holds audio work for a plan update.

### Known limits

- **It is easy to dodge on purpose, and that is unsolved.** Playing a track 0.5% faster cut detection from 92% to 3% (59 generated clips kept out of training). Trying many playback speeds and keeping the best score does not fix it: human clips also get more chances to match, the bar has to go up, and only 34% of the untouched clips are still caught.
- **Ordinary re-encoding matters much less.** On the same clips it caught 85% after MP3 at 128 kbps, 90% after Opus at 160 kbps, and 88% after a 2% tempo change that keeps the pitch. Opus at 96 kbps is the weak spot, with 4 of 60 human clips flagged, so low-bitrate rips need a listener.
- **It only knows the generators it has seen.** With one generator left out of training, it catches between 0% and 12% of that generator. A new model family stays invisible until examples of it are added.
- **A low score is not proof of a human.** It means "no known trace".
- **The bar depends on the music it was set on.** Set it again on recent commercial releases before launch. The human clips here are older and not representative.
- **Recent human electronic, hip-hop and heavily processed pop is barely tested.** It needs its own test set before launch: recent [complaints about false flags](https://www.digitalmusicnews.com/2026/11/04/ai-detector-false-positives/) from other detectors involve synth-heavy music.
- **It cannot tell which part was generated.** A human song with a generated vocal can score either way.

## Proposed design

```
link -> exact artist and recordings -> known lists -> credentials -> audio check per recording -> disclosures -> fixed rule -> record
```

| Step | What it does | Built from |
|---|---|---|
| Resolve | Turns a platform link into an artist ID and a list of recordings. A bare name returns candidates to choose from, never a verdict. | `tools/itunes.py`, `tools/musicbrainz.py`, rewritten around IDs |
| Known lists | Looks the ID up in Soul Over AI (vendored) and the [loved.music list](https://huggingface.co/datasets/VernonLovedMusic/loved-music-ai-artists) (CC BY 4.0, updated daily). Together they hold about 3,750 artists. Both are keyed by Spotify ID, which a Spotify link already contains, so no Spotify API is needed. | new, small |
| Credentials | Asks the generator's own checker about a submitted file. [Suno's](https://suno.com/suno-credentials) is free and has an API. It reads metadata attached to recent downloads, so a hit settles the question and a miss means nothing. EU rules now [require machine-readable marking](https://www.goodwinlaw.com/en/insights/publications/2026/08/alerts-technology-dpc-eu-ai-act-transparency-obligations-now-in-force), since 2 December 2026 also for generators that were already on the market, so expect more checkers like it. | new, small |
| Audio check | Scores up to 12 recordings spread across the release dates and keeps every score. | new, about 150 lines plus weights |
| Disclosures | A language model reads bios, descriptions and label text, and returns quotes with links. | `tools/genius.py`, `tools/youtube.py`, a short prompt |
| Rule | Turns the findings into the four answers below. Plain code with tests. | replaces `rubric.py` |
| Record | One JSON file per artist ID, with the submitted link, scores, dates and model version. | replaces the name-keyed ledger |

### Four answers instead of one verdict

| Question | Values | Decided by |
|---|---|---|
| Was the audio generated? | most releases, some releases, none found, unclear, not enough audio | audio check, with dates |
| Is that disclosed? | yes, partly, no | quoted text or platform label |
| Is this page one artist's own? | own, shared by name, mixed releases | IDs, labels, dates |
| Is there a real performer? | documented, unknown | live shows, credits, press; missing evidence means "unknown" |

### Rule for the first answer

1. A recording released before 2023 predates every generator this check knows, so it is clear unless its date is disputed.
2. "Most" needs at least three scored recordings and more than half above the bar.
3. "Some" needs at least two above the bar, and someone listens to them before it is published. The record lists them with their dates.
4. One recording above the bar goes to a listener. It never labels an artist.
5. Fewer than three scored recordings gives "not enough audio", unless the artist is on a known list or has disclosed. A single submitted file still gets an answer about that file.
6. If the audio shows nothing but the act is new, undocumented and prolific, the answer is "unclear" and it goes to a listener. Confirmed cases become training examples. This is how a new generator gets noticed, and it is the right job for the metadata checks: raising suspicion, never settling it.

`meme-engine-web` can keep its contract: the same workflow name, `Investigate: <artist>` run title, `verdict-{run_id}` artifact and five verdict values, derived from the first two answers.

## Evaluation comes first

Build the test set before the pipeline, freeze it, and run it on every change:

- **AI:** at least 40 recordings per generator and version, and the disclosed artists from the two lists.
- **Human:** acts whose first release is under two years old, from festival and venue line-ups, plus recent electronic, hip-hop and pop. Established acts only prove the easy case.
- **Hard cases:** real artists with other people's releases on their page, human songs with generated vocals, sped-up and slowed tracks, AI covers.

Release gates: no human artist labelled `most`; under 1% of human recordings above the bar, in every genre; at least 85% of recordings caught for each generator. The prototype does not pass yet: it catches 68% of Sonauto, and it flags 3 of 104 human electronic clips. Retrain when a generator ships a new version, or when the newest quarter's detection falls below the gate.

## Order of work

1. **Stop the damage.** Remove Rule B, its validator and the named-distributor constant. Withdraw the ledger rows whose only marker is `pooled-identity`.
2. **Freeze the test set** and record how the current rule scores on it.
3. **Audio check** as a command-line tool on local files, with the gates above in CI.
4. **Resolve, known lists, credentials and the rule**, with the new record format.
5. **Disclosure reader and write-up**, then switch the workflow over and delete `agent.py`, `rubric.py` and `budget.py`.
6. **Public index**, once the gates have held for one generator release, with a way to contest an entry.

If the current agent has to run in the meantime: `requirements.txt` leaves the Anthropic SDK unpinned, and the version it now installs rejects the `temperature` argument at `investigator/agent.py:177`, so every run fails. The tests pass because they mock the client. Pin the SDK or drop the argument, and add one test that checks the call against the real SDK signature.

## Keep

- The auditable, append-only record of every decision.
- The vendored Soul Over AI data, as known positives.
- `docs/ITTY_BITTY_LIVING_SPACE.md`. Its test, "whether the act exists as a social object outside the audio files", is the right one for the performer question.
- The page-squatting insight behind Rule B, applied per recording.
- The workflow contract with `meme-engine-web`.

## Decision needed: where the audio comes from

| Source | Position |
|---|---|
| A file the submitter supplies | Cleanest. The model is small enough to run in the browser, so the file need not leave their machine. (Without the AAC step it still catches 90%.) |
| Apple previews | [Terms](https://performance-partners.apple.com/search-api) allow streaming them to promote the music, and forbid saving or caching. Needs permission. |
| Deezer's own AI label | Public on album pages, but the [terms](https://www.deezer.com/legal/cgu) forbid automated collection. Link to the page for a manual look, or ask for a licence: Deezer [licenses its detector](https://www.thestar.com.my/tech/tech-news/2026/01/29/deezer-licenses-ai-music-detection-tool-to-french-royalty-agency-sacem-plans-wider-rollout). |
| Commercial detectors | Paid, which the project has ruled out, and you still need the right to send them the audio. |

Recommendation: start with submitter-supplied files and the known lists, and ask Apple and Deezer for permission before scanning whole catalogues.
