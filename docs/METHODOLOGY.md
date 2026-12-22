# Methodology

ClAudio Investigator asks whether an artist's recordings were made with an AI music generator. This page explains how it finds out, how far the answer can be trusted, and what to do if it is wrong.

## Listening for a generator's fingerprint

A music generator does not record sound. It works out a compact code and then expands it into audio in several steps, each of which multiplies the number of samples. Those steps leave traces. Most generators leave faint, steady tones at regular spacings: every 200 Hz in songs made with Suno, every 689 Hz with MiniMax Music 3. Others, such as Udio, leave a fixed ripple across the whole spectrum. Both are far too quiet to notice, and both stay exactly where they are while the music changes. Average the spectrum of a whole song and the music blurs together, while the pattern stands out.

The audio check measures that pattern and compares it with recordings by nine generators and by human artists: ACE-Step, ElevenLabs, Lyria, MiniMax, Mureka, Riffusion, Sonauto, Suno and Udio. If the match is close enough, it reports that a generator's fingerprint was found.

Anyone can run it on a file: see the [README](../README.md). It runs on your own computer and uploads nothing.

## How well it works

On 1,819 recordings by the nine generators it found a fingerprint in 96% of them, from 91% for Lyria to 100% for ACE-Step and MiniMax. On 3,219 recordings by people, all published before November 2022, it wrongly reported 18, about one in 180. Among independent uploads to the Internet Archive it was one in 100. Of 62 human artists with three or more recordings, none had a fingerprint in more than one.

None of these recordings were used to train the check. The full tables, the sources and the way to recompute every number are in [`analysis/audio/README.md`](../analysis/audio/README.md).

## What it cannot tell

- **It cannot prove that a person made something.** "No known fingerprint" means that none of the nine generators' patterns was found. A generator it has never met usually goes unnoticed.
- **It can be got around.** Converting to MP3 or AAC does not hide the fingerprint, and neither does mastering. Changing the speed, or mixing the song with other music, hides it more often than not. Changing the pitch, or playing the song in a room and recording it again, hides it in at least nine cases out of ten.
- **Other neural tools can fool it.** A voice lifted out of an older record with a stem splitter carries the splitter's traces, which look like a generator's. The check has learned two common splitters. Voices from a splitter it had not learned passed for generated in one to four cases out of ten.
- **It cannot say which part was generated.** A song written and played by people, with a generated voice on top, can come out either way.
- **It needs a decent copy.** Files shorter than 15 seconds or without treble are refused rather than guessed at.

## From recordings to an artist

One recording never decides about an artist. A person listens before a finding on only a few recordings is published, and "most releases" takes at least three recordings with a fingerprint in more than half of them. The artist's own statements about using AI are quoted and linked. Whether a page mixes releases by several artists, and whether there is a performer behind it, are separate questions with separate answers. The rules are in [`SPEC.md`](SPEC.md).

This part is being built. Until it is ready, investigations by artist name are done by a language model (Claude Haiku 4.5) that looks the artist up in public databases and gives one of five verdicts: `ai`, `likely_ai`, `unclear`, `likely_human` or `human`. It hears no audio. What it sees is how new and how well documented an artist is, and a new human artist can look the same as a generated one. Read its `ai` and `likely_ai` verdicts as a reason to look closer, not as a finding. The record of these runs is [`data/investigations.jsonl`](../data/investigations.jsonl).

## If an entry is wrong

Open a [removal request](https://github.com/Meme-Theory/claudio-investigator/issues/new?template=remove.yml). Link the recordings, and anything that shows how they were made. The artist is then investigated again from the start, and the entry goes if the result no longer supports it. Requests are handled by hand for now.

## License

- **Source code** is MIT-licensed (see `LICENSE`).
- **The curated artist index** (`src/`, `dist/artists.json`) is licensed under the Open Database License (ODbL) v1.0, with individual record contents under the Database Contents License (DbCL) v1.0 (see `LICENSE-data`).

Downstream uses of the database must include the ODbL attribution string and share derived databases under ODbL.
