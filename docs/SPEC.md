# Specification

ClAudio Investigator is a public index of music artists whose releases are AI-generated. This is the spec of record. `README.md` says how to run things, and `analysis/audio/README.md` says how the audio check was built and how well it does.

## Principles

1. **The audio decides.** Whether a recording was generated is answered by the recording itself, or by the artist saying so. Recent release dates, missing database entries and low listener counts show that an act is new or little known. They can raise suspicion, never settle it. Measured: calling every act with a first release in 2024 or later AI catches 195 of 200 artists who disclosed using AI, and also 18 of the 30 new human acts on one festival bill.
2. **"Nothing found" is not "human".** The audio check knows the generators it was trained on, and no others.
3. **Unknown stays unknown.** Missing evidence is reported as missing. It counts for neither side. While a source cannot be read, the verdict is `unclear`.
4. **A documented performer is never called AI.** Lists have real performers on them, and other people's uploads end up on real artists' pages. The verdict is then `unclear`, and the answers say what was found. But it has to be the performer who releases the new songs. Some AI acts use the name of an artist who has stopped, and that artist's past does not count for them.
5. **Every answer shows its evidence:** the recordings with their scores and dates, the quoted disclosure, the links.
6. **An artist is an ID, not a name.** Names are shared, and used again after an artist has stopped.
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
| Resolve, `resolve.py` | Turns links into the artist's pages and a dated list of recordings. A bare name returns candidates to choose from, never a verdict. |
| Known lists, `lists.py` | Looks the artist up in two published lists of AI artists. |
| Credentials, `credentials.py` | Reads the signed label that some generators put into their files. |
| Audio check, `audio.py` | Looks for a generator's fingerprint in the sound. |
| Disclosures, not built | A language model reads bios, descriptions and label text and returns quotes with links. It never sets a verdict or a confidence. Claude Haiku 4.5. |
| Rule, `rule.py` | Turns the findings into four answers and a verdict. Plain code with tests. |
| Record, `record.py` | Keeps the evidence in one JSON file per artist. |

`investigation.py` runs them in this order. No step needs an API key, and no file leaves the machine.

### Whose pages

The command takes links to artist pages on Spotify, Apple Music, YouTube, Deezer and MusicBrainz. **A page counts only if something ties it to the artist**, so that nobody is judged by somebody else's recordings:

| What ties two pages | Kept in the record |
|---|---|
| MusicBrainz or Soul Over AI has both in one entry | no. They are asked at every run, because entries get corrected |
| both list three recordings with the same titles and lengths | yes |
| loved.music has the Spotify page under the artist's name, with a song that is on the other page with the same title and the same date or ISRC | yes |
| someone compared them, and says so with `--same-artist` or in the record | yes |

- If nothing ties the links to each other, the command stops and asks for the comparison. The order of the links makes no difference.
- `--same-artist` is for maintainers. A workflow never takes a submitter's word for it.
- The artist's entry in MusicBrainz is the one that has the links. An entry on a list is the artist's if it has the same Spotify page. Without two Spotify pages to compare, it takes another page in common and the same name. Another page alone is not enough: the artists of a label share a YouTube channel, and Apple puts artists with the same name on one page.
- Sources write names differently, sometimes in another script. Every name that Apple, MusicBrainz or a list has for the artist counts as theirs.
- Not everything in a list's entry is used. Left out are pages that Apple has under another name, and pages that MusicBrainz has for an artist who is not the one on the list. Otherwise the channel of a label could connect two of its artists.
- A page that MusicBrainz has for several artists identifies none of them. A page that it has for somebody else is not used, whoever tied it. If no link is left, the command asks which artist is meant.
- The output names what a person has to settle: entries that only come close, names that differ, and pages on which the sources disagree.

### Which recordings

- Apple gives out up to 200 songs from a page, and MusicBrainz up to 100 recordings of an artist. If there can be more, the result says so. Songs that are not out yet do not count, and neither do those on which the artist is a guest.
- The American Apple store is always read, whatever the link says. Of an artist with more than 200 songs, each store gives out different ones, so a submitter could otherwise choose the sample by choosing the store. If the link is to another store, that one is read as well, because it can have older songs that the American one lacks.
- The same title with the same length, within three seconds, is one recording. The earliest date that any source gives is its date.
- **Versions of a song count once.** "Radio Edit", "Slowed" and "Live" are the same song, "Part 2" is another one.
- **Old dates.** Distributors let anyone enter one. A date from before 2023 is disputed if every ISRC of the recording was issued later: the year of issue is part of the code. Without an ISRC, it is disputed if Apple got the album and made the artist's page later. Apple numbers both in the order they come in. A late album on an older page shows nothing, because artists take their catalogue from one distributor to another. A song that has only disputed dates counts as a new one.
- **The sample** is 12 songs without a version from before 2023, in an order that comes from a hash of the title. That is a random choice, and the same for everyone. Songs in the American store come first, and songs without any link last. Those under 15 seconds are left out, because the audio check does not take them.
- A file is a copy of a recording if it has the same ISRC, or if its title or file name fits and its length is the same within three seconds. Of several copies, the one that shows most counts, and if they disagree, a person compares them with what is published. Other files are shown and not counted.
- Without a page on Apple Music or in MusicBrainz there is no list of recordings. The files are still checked, but only the submitter says whose they are, so they give no verdict on the artist.

### Known lists

| List | Read from | Looked up by |
|---|---|---|
| [Soul Over AI](https://github.com/xoundbyte/soul-over-ai), a closed project | the copy in `analysis/soul-over-ai/` | Spotify, Apple or YouTube ID |
| [loved.music](https://huggingface.co/datasets/VernonLovedMusic/loved-music-ai-artists), updated daily | the source, at every investigation, because entries go when a complaint is upheld | Spotify ID |

Both are licensed CC BY 4.0. Being on a list is somebody's assessment: it raises suspicion and says which recordings to check first.

A list answers "is that disclosed?" only if it quotes the artist with words that name AI. Of the 416 entries of Soul Over AI that claim a disclosure, 262 do. The others quote nothing, or words such as "virtual artist" that could mean anything. The 19 that it calls "full" count as "yes". The 243 that it calls "confirmed" or "partial" count as "partly", because about a quarter of the quotes behind "confirmed" speak only of help with the lyrics, the voice or the cover.

### Signed labels

Some generators put a signed C2PA label into the files they hand out. EU law now [requires generators to mark their output](https://www.goodwinlaw.com/en/insights/publications/2026/08/alerts-technology-dpc-eu-ai-act-transparency-obligations-now-in-force), so expect more of them. A label settles that a file was generated if all of this holds:

- the file has not been changed since it was signed
- the signature leads to a certificate in `investigator/signers/`, because anyone can make a certificate with any name on it
- the certificate is still valid, or a trusted date on the signature shows that it was valid then
- the signer is a generator. Labelling services on the official list sign what their users tell them
- the file is a recording. A label on a film or a picture says nothing about the sound in it
- it says that a model created the file, not only a part of it

A label that falls short of this goes to a person, and so does an unsigned tag that points to a generator, such as the comment "made with suno". A file without a label shows nothing, because converting or editing a file drops it.

Suno signs with a root certificate of its own that is not in `signers/` yet, so its labels do not settle anything. Suno's [public checker](https://suno.com/suno-credentials) reads the same label, but Suno's [terms](https://suno.com/terms) let it keep what is uploaded there, so files are not sent to it.

### Four answers

| Question | Values | Decided by |
|---|---|---|
| Was the audio generated? | most releases, some releases, none found, unclear, not enough audio | labels and the audio check, with dates |
| Is that disclosed? | yes, partly, none found | quoted text |
| Is this page the artist's own? | own, shared, mixed releases, unknown | MusicBrainz, dates and the audio |
| Is there a real performer? | documented, unknown | five songs from before 2023, or live shows or band memberships in MusicBrainz, unless they can be another artist's: see the next section. `docs/ITTY_BITTY_LIVING_SPACE.md` lists what else a person can look for |

### Names that somebody else uses now

Some AI acts use the name of an artist who has stopped. Platforms that go by the name put both on one page, and people add the new releases to the earlier artist's entry in MusicBrainz. Old songs, shows and members then say nothing about who makes the new songs.

The sign of this is **a silence: five years or more, around the start of 2023, in which nothing is known of the artist.** It lasts from the last sign before 2023 to the first release after that.

- A sign is a release (unless its date is disputed), a live show, or the start or end of a band membership.
- Where a date is only a year or a month, the silence is taken to be as short as it can have been.
- A live show or a membership with a date from 2023 or later rules it out: there is a performer now. Concerts in the artist's honour and the like do not count as shows.

After a silence, shows and memberships document nobody, whether they have a date or not. What the old songs are worth depends on how many there are:

| Songs from before 2023 | What the verdict is about |
|---|---|
| five or more, and at least half of all | The whole page, which still is mostly the earlier artist's. It is never `ai` or `likely_ai`. |
| fewer | Only the songs since the silence, and it says so. Shares of marked songs are counted among those. |

Someone then has to find out whether it is still the same artist: by the members, the label and the style, and by whether the artist's own website or accounts announce the new songs. An artist who comes back after a long break looks the same here.

### Rule for "was the audio generated?"

All numbers are songs. A song is marked if a copy of one of its versions carries a generator's own label or a known fingerprint. A song with a version from before 2023 counts as one from before 2023. If the verdict is only about the songs since a silence, all of this is about those alone.

**The sample is read from its start**, because whoever sends the files can check them first and may know why one is missing. Enough of it was checked if a run of songs from the start was, at least three or all there are, with fewer than one in ten skipped. That is the first three, or ten of the first eleven. And where marks are weighed, a skipped song counts as a clean one.

1. Anything released before 2023 is clear unless its date is disputed. No generator the check knows existed then. If an artist has nothing newer and the lists are complete, the answer is "none found". Marks in two or more songs from that time give "unclear": the dates or the check must be wrong.
2. "Most releases" needs two marked songs in the sample. And their share must come to more than half of all the artist's songs, with those from before 2023 as clear. The share is that in the run from the start of the sample, three songs or longer, in which it is highest. But it is never higher than among all the songs of the sample that were checked.
3. "Some releases" needs two marked songs in the sample. Or it needs so many marked songs anywhere that false alarms would explain them in fewer than one in a hundred artists: two with up to 26 recordings from 2023 or later, three with up to 78, four with up to 148, five with up to 230. Someone listens to them before it is published.
4. Fewer marks than that give "unclear" and go to a listener. A single mark never labels an artist.
5. Without marks and without enough of the sample, the answer is "not enough audio". A single submitted file still gets an answer about that file.
6. If enough was checked and nothing found, but the artist is on a list, or has nothing from before 2023 and released 20 songs within a year, the answer is "unclear" and it goes to a listener, unless a performer is documented. Confirmed cases become training examples. That is how a new generator gets noticed.
7. Otherwise "none found".

### Verdict

`meme-engine-web` reads one of five values. The first line that fits decides.

| Artist | Finding | Verdict |
|---|---|---|
| any | a source could not be read | `unclear`, and nothing is saved |
| five songs or more from before 2023, and after a silence at least half of all | a mark or a disclosure | `unclear`. One value cannot say that some of the new releases are generated. The four answers do |
| | not enough audio, and a silence or an entry on a list | `unclear` |
| | nothing found, documented in MusicBrainz, on no list | `human` |
| | anything else | `likely_human` |
| fewer, documented in MusicBrainz | anything that makes others `ai` or `likely_ai` | `unclear` |
| | nothing found and no disclosure | `likely_human` |
| | anything else | `unclear` |
| fewer, not documented | everything from before 2023, no disclosure, on no list | `likely_human` |
| | only songs from before 2023 known, but disclosed or on a list | `unclear`. That is about other songs, and those can be somebody else's |
| | most releases | `ai` |
| | disclosed, and the audio does not contradict it | `ai` |
| | some releases | `likely_ai` |
| | disclosed, though the audio contradicts it | `likely_ai` |
| | partly disclosed, and the audio does not contradict it | `likely_ai` |
| | on a list, unless the audio speaks against it | `likely_ai` |
| | anything else | `unclear` |

The audio contradicts a disclosure if enough of the sample was checked and nothing found. It speaks against a list earlier, as soon as marked and skipped songs together are fewer than one in ten of a run from the start of the sample. So one clean song is enough if it is the first, because the check finds 96% of generated recordings.

No evidence counts the wrong way round. A mark or a listing never moves the verdict towards `human`, and a clean song never moves it towards `ai`. A live show does so only if it is the last sign before a silence. Leaving out a song never helps an artist more than a clean one would. `tests/test_rule.py` checks this over every combination of up to five songs.

### Where the numbers come from

Computed with this code from Apple's song lists and, in the last row, MusicBrainz, in December 2026. "Listed as AI" is every act on Soul Over AI that has songs there. "Anyone" is artists with a random word in their name, so AI acts can be among them.

| Measure | Human, established | Human, new (the festival bill) | Anyone | Listed as AI |
|---|---|---|---|---|
| artists | 45 | 30 | 1,370 | 1,202 |
| five songs or more from before 2023 | 44 | 3 | 807 | 25 |
| everything from before 2023 | 8 | 0 | 516 | 1 |
| 20 songs within a year, none from before 2023 | 0 | 0. The highest has 12 | 70 | 908 |
| five songs or more from before 2023, and newer ones | 36 | 3 | 440 | 24 |
| of these, with a silence of five years | 2 | 0 | 47 | 7 |
| of these, with fewer old songs than new ones | 0 | 0 | 12 | 6 |
| live shows or band memberships, of those MusicBrainz knows | 31 of 36 | 7 of 17 | | 6 of 149. Five of the six entries are about an earlier artist |

- **Five years:** people pause, so the limit is a compromise. Of those with five old songs and newer ones, three years of silence precede the new songs for 27% of anyone and 46% of the listed, four years for 17% and 46%, five years for 11% and 29%, and ten years for 3% and 25%. None of the 245 lists that Apple cuts off at 200 songs shows a silence.
- **Half of all songs:** this protects people who add a few songs to a long career.
- **Apple's numbers:** 1.665 billion is about where they were in January 2023. The median album from December 2022 has 1.660 billion, the one from January 2023 1.666 billion. Of 1,140 listed acts without older songs, 964 released their first one within a month of what the number of their page says. Ten of the 35 listed acts with five songs or more dated before 2023 fall below five by this test, nine of the 816 among anyone, and one of the 45 established artists. That one has a second page and a MusicBrainz entry that confirm the dates.
- **Two marks:** the check wrongly reports 18 of 3,219 human recordings, about one in 180, and none of the 62 human artists in its test half had more than one. The limits for marks outside the sample follow from that rate.
- **Three recordings in common:** none of the 11,175 pairs among 150 of these artists share that many by title and length. The Apple page and the MusicBrainz entry of the same artist do in 55 of 56 cases. The last one has a single recording in MusicBrainz.
- **Title and length:** under a file name such as "02 - Artist - Title", 11,053 of 11,057 recordings go to the right song. If that song is not in the list, 17 are taken for another one.
- **One store for everyone:** of nine artists with at least 185 recordings in the American store, five have over 50 songs there that the British one does not give out.

### What it cannot rule out

- **Backdated releases** show only where MusicBrainz has their ISRCs or Apple's page is new. On a page from before 2023, new songs with old dates pass for old ones.
- **A name taken over within five years** of the last release looks like the same artist, and so does one whose old songs somebody released again in the meantime. If the earlier artist is documented, the verdict is `unclear` at worst.
- **A return after five years or more** looks like somebody else using the name. An artist whose new songs outnumber the old ones is judged like a new act until MusicBrainz has a live show or a membership with a date since then.
- **Titles** decide the order of the sample, so an artist can choose titles that fill it with songs of their choice. And anyone can edit MusicBrainz.
- **Whoever sends the files** can check them first and stop after the third song of the sample. For an artist with songs of both kinds, that can make `ai` out of `likely_ai` if the first ones are generated, and hide the others if they are not. It cannot put a mark on a clean song. The answers say how many songs were checked.
- **New songs** change the sample. After many of them, `ai` can become `likely_ai` until the new ones are checked. The result then shows the earlier verdict and which songs to check.
- **The files** may not be the released recordings. Before an entry is published, someone compares the marked ones with what the platforms play.

### Record

`--record FOLDER` keeps one JSON file per artist, named after a platform ID. It holds the artist's pages with what ties them, the four answers and the verdict with their reasons, the listings, and every recording with its date, length, ISRCs, pages and place in the sample. For each copy that was checked it has the score, label, tag, SHA-256 and measurement. The measurement is about 1 kB, and with it the copy is scored again by the current model, so a retrained model can be applied without the audio.

If the verdict is only about the songs since a silence, `since` has the day. The record then says nothing about the earlier songs or whoever made them, even if a page in it is theirs. `ids` are the artist's IDs for others to use. In this case they are only the pages that list the new songs, and those that something other than the MusicBrainz entry ties to them. The others can be the earlier artist's.

A later run on the same artist builds on the record:

- The record is the artist's if the page that names the file is, or if it has the same MusicBrainz entry and no other Spotify page. If two records turn out to be about one artist, the command asks to keep one of them.
- Recordings that are no longer in the lists stay, whether marked, clean or from before 2023, and songs that were checked keep their place in the sample. Taking songs down does not change the verdict.
- The earliest date ever seen counts, because older songs protect a performer. If the lists now give a song from before 2023 a later date, the result names it.
- What a file showed once stays, even if the certificate behind its label has expired since. A copy that shows more counts from then on.
- If nothing ties a page to the artist any more, the recordings that only that page had are taken out, and the result says which of them had been checked.
- The sample is drawn again from the recordings known now. If the verdict changes, the result shows the earlier one.

Someone who has compared two pages can also write it into the record, under `ties`:

```json
{"because": "linked from the artist's website", "pages": ["https://open.spotify.com/artist/...", "https://music.apple.com/us/artist/..."]}
```

Not kept: the audio, the names of files and their place on the submitter's computer, the free text in their tags, names in a label whose certificate is unknown, files that match no recording, and codes in links that show who shared them.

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

`meme-engine-web` dispatches `manual-investigate.yml` and finds its run by the title `Investigate: <artist>`. It reads the artifact `verdict-{run_id}` and one of five verdicts: `ai`, `likely_ai`, `unclear`, `likely_human`, `human`. Keep all of these. After the switch, the verdict comes from the table above, and the artifact also has `since`. Whoever shows a verdict that has a date there must show the date too, because the rest of the page can be an earlier artist's.

The output of the artist investigation contains titles and names that strangers wrote, and GitHub Actions obeys commands in a program's output. None of that text starts a line, but `##[` works anywhere in one. So the workflow prints the output between `::stop-commands::TOKEN` and `::TOKEN::`, with a random token.
