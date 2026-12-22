"""Published lists of AI music artists, looked up by platform ID and never by name.

Being on a list is somebody's assessment. It raises suspicion, and it says which recordings to check
first. It answers "is that disclosed?" only where the list quotes the artist.

  Soul Over AI  closed project, copied into this repository. Has quotes and IDs on several platforms.
  loved.music   updated daily, and entries go when a complaint is upheld. So it is read when needed and
                never copied. Names the recordings it objects to.

Both are licensed CC BY 4.0: name them and link to them wherever their data is shown.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any

from . import web

SOUL_OVER_AI = Path(__file__).parents[1] / "analysis/soul-over-ai/dist/artists.json"
LOVED_MUSIC = "https://huggingface.co/datasets/VernonLovedMusic/loved-music-ai-artists/resolve/main/ai-artists.json"

# What Soul Over AI's words mean: "fully AI-generated", "yes without context", "uses AI for parts of their process"
DISCLOSED = {"full": "yes", "confirmed": "yes", "partial": "partly"}


@dataclass(frozen=True)
class Listing:
    source: str
    link: str
    since: str  # when the artist was listed
    disclosed: str | None = None  # "yes" or "partly", if the list quotes the artist on using AI
    says: str = "no reason given"  # the quote, or the list's reason
    recordings: list[dict[str, Any]] = field(default_factory=list)  # title and ISRC of those it objects to


@cache
def _soul_over_ai() -> list[dict[str, Any]]:
    return [entry for entry in json.loads(SOUL_OVER_AI.read_text(encoding="utf-8")) if not entry["removed"]]


def soul_over_ai_entry(ids: dict[str, str]) -> dict[str, Any] | None:
    """The entry with one of these IDs. Raises OSError outside a clone of the repository, which holds the list."""
    for platform in ("spotify", "apple", "youtube"):
        if wanted := ids.get(platform):
            for entry in _soul_over_ai():
                if str(entry[platform]) == wanted:
                    return entry
    return None


def soul_over_ai(ids: dict[str, str]) -> Listing | None:
    entry = soul_over_ai_entry(ids)
    if entry is None:
        return None
    says = entry["notes"] or f"disclosure: {entry['disclosure']}, signs: {', '.join(entry['markers']) or 'none given'}"
    quoted = any(mark in says for mark in '"“«')
    disclosed = DISCLOSED.get(entry["disclosure"]) if quoted else None
    issue = entry["issue"]
    link = f"https://github.com/xoundbyte/soul-over-ai/issues/{issue}" if issue else "https://souloverai.com"
    return Listing("Soul Over AI", link, entry["dateAdded"][:10], disclosed, says)


def loved_music(ids: dict[str, str]) -> Listing | None:
    """Raises requests.RequestException if the list cannot be read."""
    if "spotify" not in ids:
        return None
    for artist in web.get(LOVED_MUSIC)["artists"]:
        if artist["spotify"]["artistId"] == ids["spotify"]:
            tracks = [{"title": t["title"], "isrc": t["isrc"]} for t in artist["tracks"]]
            return Listing("loved.music", "https://loved.music", artist["verifiedAt"][:10], recordings=tracks)
    return None
