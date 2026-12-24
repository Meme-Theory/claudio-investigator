# analysis/

- `audio/`: the recordings behind the audio check, as measurements. It has its own [README](audio/README.md).
- `soul-over-ai/`: a copy of [Soul Over AI](https://github.com/xoundbyte/soul-over-ai), a closed project, at the commit in `COMMIT.txt`. The artist investigation looks artists up in it.
- `soul-over-ai-quotes.json`: what the quotes in it say about using AI. The investigation uses this too.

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
