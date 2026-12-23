# Recordings behind the audio check

`investigator/audio.py` looks for the fingerprint of an AI music generator in a recording. This folder holds the recordings it was trained and tested on, as measurements. There is no audio here. Each source is two files:

- `NAME.csv`: one row per recording. Where it came from, the first 16 characters of the file's SHA-256, who or what made it, date, length and licence.
- `NAME.npz`: 1,258 small numbers per recording, the output of `audio.features`.

That is enough to train the model and to recompute every result below without downloading anything:

```bash
pip install -e ".[audio,analysis]"
python scripts/audio_set.py train    # writes investigator/audio_model.npz, prints cross-validated results
python scripts/audio_set.py unseen   # results on generators and versions left out of training
python scripts/audio_set.py report   # results on the test half
```

## Sources

| Files | What | Recordings | Published | Licence |
|---|---|---|---|---|
| `ai-music-deduplicated` | [ai-music/ai-music-deduplicated](https://huggingface.co/datasets/ai-music/ai-music-deduplicated): Suno up to v4.5+, Udio, Mureka, Riffusion, Sonauto. One song per user. | 1,563 | 2024-01 to 2025-09 | MIT |
| `music-arena` | [music-arena/music-arena-dataset](https://huggingface.co/datasets/music-arena/music-arena-dataset): Lyria 3, ElevenLabs, ACE-Step, Sonauto, Riffusion | 1,938 | 2025-07 to 2026-07 | CC BY 4.0 |
| `suno-v5` | [Kukedlc/suno-ai-music-dataset](https://huggingface.co/datasets/Kukedlc/suno-ai-music-dataset): Suno v5 and v5.5 | 308 | 2025-02 to 2026-05 | CC BY 4.0 |
| `minimax-music-3` | [AngelSoftware/minimax-music-3-dataset](https://huggingface.co/datasets/AngelSoftware/minimax-music-3-dataset): MiniMax Music 3 | 119 | not given | CC BY 4.0 |
| `lyria-3` | [sleeping-ai/Lyria3](https://huggingface.co/datasets/sleeping-ai/Lyria3): Lyria 3 | 51 | not given | MIT |
| `internet-archive` | People: albums and singles uploaded to the [Internet Archive](https://archive.org) by net labels and artists. One recording per artist. | 2,134 | 2018-01 to 2022-10 | Creative Commons, per recording |
| `internet-archive-artists` | People: five recordings each by artists from the test half of `internet-archive`, spread over their releases | 298 | 2010-09 to 2022-08 | Creative Commons, per recording |
| `jamendo-max-caps` | People: [amaai-lab/JamendoMaxCaps](https://huggingface.co/datasets/amaai-lab/JamendoMaxCaps). One recording per artist. | 1,865 | 2018-01 to 2022-10 | Creative Commons, per recording |
| `mtg-jamendo` | People: [rkstgr/mtg-jamendo](https://huggingface.co/datasets/rkstgr/mtg-jamendo). One recording per artist. | 1,888 | 2018 or earlier | Creative Commons, per recording |
| `split-stems` | People: voice and instruments of recordings in the human sources above, separated with two common stem splitters, Demucs (`htdemucs`) and MDX-Net (`UVR-MDX-NET-Voc_FT`). 40 seconds each. | 447 |  | as the original |
| `edited` | Copies of recordings from the test half, edited with ffmpeg as listed below. 100 seconds each. | 1,352 |  | as the original |

Every human recording was published before November 2022, when none of these generators existed. Left out are 384 recordings without treble, which the check refuses (71 of them made with MiniMax Music 3), 7 shorter than 15 seconds, 2 that are almost silent and 6 copies of others.

## Two halves

Recordings are split by artist, or by user or prompt for generated songs, so nobody is in both halves. The training half has 2,160 generated recordings, 2,966 by people and 261 stems. The test half has 1,819 generated recordings, 3,219 by people, 186 stems and the 1,352 edited copies.

- **Training half.** The model learns from it, and every setting was chosen by cross-validation on it.
- **Test half.** It decides whether the model may be used. `tests/test_audio_set.py` checks the gates from [`docs/SPEC.md`](../../docs/SPEC.md) on every change.

The test half was scored twice before this model was final, and the results led to more human recordings and to the model inputs described below. The last 430 recordings from the Internet Archive were scored by this model only: 4 of them had a fingerprint (0.9%).

## Results on the test half

| Made with | Recordings | Fingerprint found |
|---|---|---|
| ACE-Step | 127 | 100% |
| ElevenLabs | 197 | 94% |
| Lyria | 262 | 91% |
| MiniMax | 44 | 100% |
| Mureka | 127 | 98% |
| Riffusion | 217 | 98% |
| Sonauto | 358 | 92% |
| Suno | 345 | 99.7% |
| Udio | 142 | 95% |
| **all** | 1,819 | 96% |

The weakest versions are Lyria's 30-second model (75% of 63) and Sonauto v2 (74% of 78). Every other version with at least 30 recordings is above 93%.

| Made by people, before November 2022 | Recordings | Fingerprint found |
|---|---|---|
| electronic | 1,189 | 0.8% (9) |
| hip-hop | 503 | 0.2% (1) |
| other | 727 | 0.7% (5) |
| pop | 436 | 0.7% (3) |
| rock | 364 | 0% (0) |
| **all** | 3,219 | 0.6% (18) |

Uploads to the Internet Archive are flagged most often: 12 of 1,219 (1.0%). In 11 of the 18 cases only the search for a changed speed found something. Of 62 human artists with three or more recordings, none had a fingerprint in more than one.

## What editing does to it

| Edit | How | Generated: found | Made by people: found |
|---|---|---|---|
| MP3 128 kbit/s | `libmp3lame -b:a 128k` | 96% of 71 | 0% of 71 |
| AAC 128 kbit/s | `aac -b:a 128k` | 94% of 72 | 0% of 72 |
| Opus 96 kbit/s | `libopus -b:a 96k` | 93% of 69 | 0% of 71 |
| mastered | equalizer, compressor (4:1 above -20 dB), limiter | 97% of 72 | 0% of 72 |
| mixed with a human recording | both equally loud | 47% of 72 |  |
| tempo +5% | `atempo`, pitch unchanged | 82% of 72 | 0% of 71 |
| pitch +1 semitone | `asetrate` and `atempo`, tempo unchanged | 10% of 72 | 0% of 71 |
| speed +6% | `asetrate`, like a faster turntable | 42% of 72 | 0% of 72 |
| speed +25% | `asetrate` | 19% of 72 | 0% of 72 |
| speed -15% | `asetrate` | 40% of 72 | 0% of 64 |
| voice split off by Demucs | `htdemucs` |  | 0% of 35 |
| instruments split off by Demucs | `htdemucs` |  | 0% of 37 |
| voice split off by MDX-Net | `UVR-MDX-NET-Voc_FT` |  | 0% of 37 |
| instruments split off by MDX-Net | `UVR-MDX-NET-Voc_FT` |  | 0% of 37 |
| voice split off by Demucs, over another recording | both equally loud |  | 0% of 20 |
| voice split off by MDX-Net, over another recording | both equally loud |  | 0% of 20 |

Playing a song in a room and recording it again hides the fingerprint almost always. With a simulated echo and some noise, 2 of 81 were still found. Those copies are not part of the set.

## Not covered

- **Recent music by people.** No openly licensed recordings by acts that started in the last two years were found, so production styles and tools that came after 2022 are represented only by the split-off stems.
- **Mixed cases.** Songs written and played by people with a generated voice, and generated covers of human songs.
- **Other neural tools** that people use on their own music: other stem splitters, voice converters, speech cleaners. Without the stems of a splitter in training, voices it had split off passed for generated in 11% (Demucs) and 41% (MDX-Net) of cases, and instruments in 12% and 14%.
- **Equipment that imitates a generator.** Audio software often works in blocks of 64, 256 or 512 samples. A fault that repeats with every block leaves lines at the spacing of MiniMax, ElevenLabs or ACE-Step.
- **Copies without treble.** The check refuses them. Of 190 MiniMax Music 3 recordings, 71 had none.
- **Generators that are not in the table.** With one generator left out of training, the check finds between 0% (Lyria, Udio) and 37% (ACE-Step) of its recordings. A new version of a known generator is usually still found: with one version left out, 17 of 20 stay above 87%. The exceptions are ACE-Step 1.5 (1%), Sonauto v2 (4%) and Lyria's 30-second model (49%).

## Adding a generator or a version

1. Collect at least 120 recordings from different users or prompts, so that at least 40 land in each half. Check that their licence or terms allow it.
2. Write a CSV with the columns `path`, `id`, `group`, `label`, `version`, `genre`, `edit`, `date` and `licence`, one row per recording. `python scripts/audio_set.py --help` explains them. Leave usernames, prompts and song texts out.
3. `python scripts/audio_set.py add listing.csv NAME` measures the files and writes both files here.
4. `python scripts/audio_set.py train` retrains the model and prints cross-validated results for the training half.
5. `pytest tests/test_audio_set.py` checks the gates.

The search for a changed playback speed only knows the spacings in `ANCHORS` in `investigator/audio.py`. A generator with another spacing is found at its original speed only. Extending the list means measuring every recording again, which needs the audio.

## How the model is made

- **Measurements.** 840 line heights at the frequencies where an upsampling layer can leave a line (multiples of 21.5 Hz and 25 Hz between 5 and 15 kHz), 80 scores for lines repeating at one spacing, and 338 points of the ripple across the band.
- **Model inputs.** Lines and ripple are taken relative to the recording's own average and spread, because how strong they are overall depends on the music. Each comb is also compared with the strongest finer one that contains it. A generator's comb is weaker at the finer spacing. A device whose lines merely include the generator's is stronger there.
- **Model.** Multinomial logistic regression, one class per generator plus "human". The score is the log-odds of all generators together against "human". Human recordings carry half the weight. All versions of all generators share the other half equally, except that a version with fewer than 40 recordings counts for less.
- **Simulated equipment.** Real equipment leaves regular lines as well, at spacings of its own. Every human training recording is added twice more with simulated lines of that kind, so that the model learns which spacings belong to generators.
- **Bars.** The score that 0.2% of human training recordings exceed in three rounds of cross-validation. The search for a changed speed gets its own, stricter bar (0.1%), because it tries several speeds per recording.
