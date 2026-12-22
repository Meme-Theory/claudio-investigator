# Specification

ClAudio Investigator is a public index of music artists whose releases are AI-generated. This is the spec of record. `README.md` says how to run things, and `analysis/audio/README.md` says how the audio check was built and how well it does.

## Principles

1. **The audio decides.** Whether a recording was generated is answered by the recording itself, or by the artist saying so. Recent release dates, missing database entries and low listener counts show that an act is new or little known. They can raise suspicion, never settle it. Measured: calling every act with a first release in 2024 or later AI catches 195 of 200 artists who disclosed using AI, and also 18 of the 30 new human acts on one festival bill.
2. **"Nothing found" is not "human".** The audio check knows the generators it was trained on, and no others.
3. **Unknown stays unknown.** Missing evidence is reported as missing. It counts for neither side. While a source cannot be read, the verdict is `unclear`.
4. **Somebody else's word never makes a documented performer AI.** Lists have real performers on them, and other people's uploads end up on real artists' pages.
5. **Every answer shows its evidence:** the recordings with their scores and dates, the quoted disclosure, the links.
6. **An artist is an ID, not a name.** Names are shared.
7. **Free and permitted sources only.** No paid APIs, and no automated collection where a service's terms forbid it.
8. **The repository is the product.** Code, data, tests and the record of every decision live here. Nothing else has to be kept running.

## What exists

| Part | State |
|---|---|
| `python -m investigator.main artist LINK [FILE...]`: all steps below except the disclosures | works |
| `python -m investigator.main check FILE...`: label and fingerprint of files alone | works |
| Frozen recordings and release gates: `analysis/audio/`, run by `tests.yml` | works |
| Disclosures and write-up. Then `manual-investigate.yml` switches to the steps below, and `agent.py`, `rubric.py` and `budget.py` go | next |
| Public index, with a way to contest an entry | when the gates have held through one new generator release. No record made by these steps is in this repository before that |
| Metadata agent behind `manual-investigate.yml` | in use until the switch. It hears no audio, so its verdict on a new act is a suspicion |
| Issue forms and the quarterly re-check | the workflows exist, the commands they call do not |

## How an investigation works

```
links and files -> artist and recordings -> known lists -> label and fingerprint of each file -> disclosures -> rule -> record
```

| Step | What it does |
|---|---|
| Resolve, `resolve.py` | Turns links into one ID per platform and a dated list of recordings. A bare name returns candidates to choose from, never a verdict. |
| Known lists, `lists.py` | Looks the IDs up in two published lists of AI artists. |
| Credentials, `credentials.py` | Reads the signed label that some generators put into their files. |
| Audio check, `audio.py` | Looks for a generator's fingerprint in the sound. |
| Disclosures, not built | A language model reads bios, descriptions and label text and returns quotes with links. It never sets a verdict or a confidence. Claude Haiku 4.5. |
| Rule, `rule.py` | Turns the findings into four answers and a verdict. Plain code with tests. |
| Record, `record.py` | Keeps the evidence in one JSON file per artist. |

`investigation.py` runs them in this order. No step needs an API key, and no file leaves the machine.

### Artist and recordings

- Links to artist pages on Spotify, Apple Music, YouTube, Deezer and MusicBrainz are accepted, one per platform. MusicBrainz and Soul Over AI add the artist's other pages.
- A page that MusicBrainz links to several artists identifies none of them. The command then asks for the MusicBrainz link of the one who is meant.
- The recordings are up to 200 songs from Apple and up to 100 recordings from MusicBrainz. The same title with the same length, within three seconds, is one recording, and the earliest date that any source gives is its date.
- A date is disputed if it is from before 2023 but every ISRC of the recording was issued later. The year of issue is part of the code, so a backdated release shows.
- **The sample** is 12 recordings from 2023 or later, picked by a hash of the title. It is a random choice that is the same for everyone, so nobody can pick the recordings that speak for or against an artist.
- A file is a copy of a recording if it has the same ISRC, or a matching title and the same length within three seconds. Of several copies, the one that shows most counts. Other files are shown and not counted.
- Nothing proves that a submitted file is the released recording. Before an entry is published, someone compares the marked files with what the platforms play.
- Without a page on Apple Music or in MusicBrainz there is no list of recordings. The files are still checked, but only the submitter says whose they are, so they give no verdict on the artist.

### Known lists

| List | Read from | Looked up by |
|---|---|---|
| [Soul Over AI](https://github.com/xoundbyte/soul-over-ai), a closed project | the copy in `analysis/soul-over-ai/` | Spotify, Apple or YouTube ID |
| [loved.music](https://huggingface.co/datasets/VernonLovedMusic/loved-music-ai-artists), updated daily | the source, at every investigation, because entries go when a complaint is upheld | Spotify ID |

Both are licensed CC BY 4.0. Being on a list is somebody's assessment: it raises suspicion and says which recordings to check first. It answers "is that disclosed?" only where the list quotes the artist.

### Signed labels

Some generators put a signed C2PA label into the files they hand out. EU law now [requires generators to mark their output](https://www.goodwinlaw.com/en/insights/publications/2026/08/alerts-technology-dpc-eu-ai-act-transparency-obligations-now-in-force), so expect more of them. A label settles that a file was generated if all of this holds:

- the file has not been changed since it was signed
- the signature leads to a certificate in `investigator/signers/`, because anyone can make a certificate with any name on it
- the signer is a generator. Labelling services on the official list sign what their users tell them
- it says that a model created the file, not only a part of it

A label that falls short of this goes to a person, and so does an unsigned tag that points to a generator, such as the comment "made with suno". A file without a label shows nothing, because converting or editing a file drops it.

Suno signs with a root certificate of its own that is not in `signers/` yet, so its labels do not settle anything. Suno's [public checker](https://suno.com/suno-credentials) reads the same label, but Suno's [terms](https://suno.com/terms) let it keep what is uploaded there, so files are not sent to it.

### Four answers

| Question | Values | Decided by |
|---|---|---|
| Was the audio generated? | most releases, some releases, none found, unclear, not enough audio | labels and the audio check, with dates |
| Is that disclosed? | yes, partly, none found | quoted text |
| Is this page the artist's own? | own, shared by name, mixed releases, unknown | MusicBrainz, dates and the audio |
| Is there a real performer? | documented, unknown | five recordings from before 2023, or live shows or band memberships in MusicBrainz. `docs/ITTY_BITTY_LIVING_SPACE.md` lists what else a person can look for |

### Rule for "was the audio generated?"

A recording is marked if a copy of it carries a generator's own label or a known fingerprint.

1. A recording released before 2023 is clear unless its date is disputed. No generator the check knows existed then. If an artist has nothing newer, the answer is "none found". Marks in two or more such recordings give "unclear": the dates or the check must be wrong.
2. "Most releases" needs three checked recordings from the sample, or all of them if the artist has fewer from 2023 or later. At least two recordings must be marked. And the share of marks in the sample, applied to everything from 2023 or later, must come to more than half of all the artist's recordings.
3. "Some releases" needs two marked recordings, and a tenth of those checked so that false alarms do not add up. Someone listens to them before it is published.
4. Fewer marks than that give "unclear" and go to a listener. A single mark never labels an artist. Marks in files that match no list of recordings give "unclear" too.
5. Without marks, fewer than three checked recordings from the sample give "not enough audio". A single submitted file still gets an answer about that file.
6. If enough was checked and nothing found, but the artist is on a list or released 20 recordings within a year, the answer is "unclear" and it goes to a listener, unless a performer is documented. Confirmed cases become training examples. That is how a new generator gets noticed.
7. Otherwise "none found".

### Verdict

`meme-engine-web` reads one of five values. The first line that fits decides.

| Artist | Finding | Verdict |
|---|---|---|
| any | a source could not be read | `unclear`, and nothing is saved |
| five recordings or more from before 2023 | a mark or a disclosure | `unclear`. One value cannot say that some of the new releases are generated. The four answers do |
| | nothing found, documented in MusicBrainz, on no list | `human` |
| | anything else | `likely_human` |
| fewer | most releases | `ai` |
| | disclosed, and the audio does not contradict it | `ai` |
| | some releases; disclosed, though nothing was found in enough recordings; partly disclosed, unless nothing was found in enough recordings; on a list, unless the audio speaks against it | `likely_ai`, or `unclear` if a performer is documented |
| | no disclosure, nothing found, and either a performer is documented, or everything is from before 2023 and the artist is on no list | `likely_human` |
| | anything else | `unclear` |

The audio speaks against a list if recordings from the sample were checked and fewer than a tenth as many are marked. One clean recording is enough for that, because the check finds 96% of generated ones.

No evidence counts the wrong way round: a mark or a listing never moves the verdict towards `human`, and a clean recording or a live show never moves it towards `ai`, except where a third recording completes the minimum for "most releases". `tests/test_rule.py` checks this over every combination.

### Where the numbers come from

Computed with this code from Apple's song lists of 150 artists and the MusicBrainz entries of 202, in December 2026.

| Measure | Human, established | Human, new (the festival bill) | Listed as AI |
|---|---|---|---|
| five recordings or more from before 2023 | 45 of 45 | 3 of 30 | 0 of 75. The highest has 3 |
| everything from before 2023 | 8 of 45 | 0 of 30 | 0 of 75 |
| 20 recordings within a year, none from before 2023 | 0 of 45 | 0 of 30. The highest has 12 | 55 of 75 |
| live shows or band memberships, of those MusicBrainz knows | 31 of 36 | 7 of 17 | 6 of 149. All six have releases from before 2023 |

Two marks, because the check wrongly reports one human recording in 180, and none of the 62 human artists in its test half had more than one.

### Record

`--record FOLDER` keeps one JSON file per artist, named after a platform ID. It holds the links, the IDs, the four answers and the verdict with their reasons, the listings, the sample, and for every checked recording its date, score, label, tag, SHA-256 and measurement. A later run on the same artist builds on it. The measurement is about 1 kB, and with it the recording is scored again by the current model, so a retrained model can be applied without the audio.

The audio, its place on the submitter's computer, the free text in its tags, names in a label whose certificate is unknown, and codes in links that show who shared them are not kept. If there is no list of recordings, a file goes by its title tag, or by its name if it has none.

## The audio check

`investigator/audio.py` averages the spectrum of up to four minutes of a recording and measures three things that a neural generator's upsampling layers leave behind: faint steady lines, the regular spacing they repeat at, and a slow ripple across the band. A linear model with one class per generator turns them into a score. A score above the bar means a known fingerprint was found. It runs on a CPU in under a second per song, needs no API key and sends nothing anywhere.

It cannot tell which part of a recording was generated, and there are known ways past it. Other neural tools leave traces of the same kind: a voice lifted out of an old record with a stem splitter can pass for a generated one if the model never met that splitter. `analysis/audio/README.md` lists the limits with measurements.

### Release gates

The frozen recordings are split by artist. The model is trained on one half. The other half decides whether it may be used, and `tests/test_audio_set.py` checks it on every change:

- no human artist labelled "most"
- under 1% of human recordings with a fingerprint, in every genre
- a fingerprint in at least 85% of recordings by each generator

Settings are chosen by cross-validation on the training half, never on the test half. Retrain when a generator ships a new version, or when the newest quarter's recordings fall below a gate. The steps are in `analysis/audio/README.md`.

## Sources and their terms

| Source | Used for | Position |
|---|---|---|
| Files the submitter supplies | audio | The only audio in use. |
| [Apple's lookup service](https://performance-partners.apple.com/search-api) | titles, dates, lengths, links | Allowed, at about 20 calls a minute. |
| Apple previews | not used | The same terms allow streaming them to promote the music and forbid saving or caching. Needs permission. |
| [MusicBrainz](https://musicbrainz.org/doc/MusicBrainz_API) | other pages, recordings, ISRCs, live shows, members | Core data is CC0. One call a second, and every program has to say who it is. |
| Soul Over AI, loved.music | listings | CC BY 4.0. Named and linked wherever an entry is shown. |
| Spotify, YouTube and Deezer links | the ID in the address, nothing else | [YouTube](https://developers.google.com/youtube/terms/developer-policies) limits how long its data may be kept to 30 days, and [Deezer](https://developers.deezer.com/termsofuse) forbids building a database from its API. |
| Deezer's AI label on album pages | not used | The [terms](https://www.deezer.com/legal/cgu) forbid automated collection. Link to the page for a manual look, or ask for a licence. |

## Contract with meme-engine-web

`meme-engine-web` dispatches `manual-investigate.yml` and finds its run by the title `Investigate: <artist>`. It reads the artifact `verdict-{run_id}` and one of five verdicts: `ai`, `likely_ai`, `unclear`, `likely_human`, `human`. Keep all of these. After the switch, the verdict comes from the table above.
