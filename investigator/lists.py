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
import re
from collections.abc import Collection
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any

from . import web
from .pages import Page

SOUL_OVER_AI = Path(__file__).parents[1] / "analysis/soul-over-ai/dist/artists.json"
LOVED_MUSIC = "https://huggingface.co/datasets/VernonLovedMusic/loved-music-ai-artists/resolve/main/ai-artists.json"

# What Soul Over AI's words mean: "fully AI-generated", "yes without context", "uses AI for parts of their process".
# A quarter of the quotes behind "confirmed" speak only of help with the lyrics, the voice or the cover
DISCLOSED = {"full": "yes", "confirmed": "partly", "partial": "partly"}

QUOTE = re.compile(r'["“«](.+?)["”»]', re.DOTALL)
# The words of somebody who says that AI was used. "Virtual artist" or "modern tools" could mean anything.
# KI and IA are German and French. In small letters, "ai" is a word in other languages
NAMES_AI = re.compile(
    r"(?<![A-Za-z])(?:AI|A\.I|KI|IA)(?![a-z])"
    r"|(?i:\bsuno|\budio\b|\bartificial|\bgenerative\b|\bai[- ](?:generated|assisted|music)|\b(?:with|by|using) ai\b)"
)


@dataclass(frozen=True)
class Listing:
    source: str
    link: str
    since: str  # when the artist was listed
    disclosed: str | None = None  # "yes" or "partly", if the list quotes the artist on using AI
    says: str = "no reason given"  # the quote, or the list's reason
    recordings: list[dict[str, Any]] = field(default_factory=list)  # title, date and ISRC of those it objects to
    name: str = ""  # what the list calls the artist
    ids: dict[str, str] = field(default_factory=dict)  # platform -> ID, as the list has them

    @property
    def pages(self) -> list[Page]:
        return [Page(platform, value) for platform, value in self.ids.items()]


@cache
def soul_over_ai() -> list[Listing]:
    """Every entry. Raises OSError outside a clone of the repository, which holds the list."""
    return [_entry(row) for row in json.loads(SOUL_OVER_AI.read_text(encoding="utf-8")) if not row["removed"]]


def _entry(row: dict[str, Any]) -> Listing:
    says = row["notes"] or f"disclosure: {row['disclosure']}, signs: {', '.join(row['markers']) or 'none given'}"
    disclosed = DISCLOSED.get(row["disclosure"]) if any(map(NAMES_AI.search, QUOTE.findall(says))) else None
    link = f"https://github.com/xoundbyte/soul-over-ai/issues/{row['issue']}" if row["issue"] else "https://souloverai.com"
    ids = {platform: str(row[platform]) for platform in ("spotify", "apple", "youtube") if row[platform]}
    return Listing("Soul Over AI", link, row["dateAdded"][:10], disclosed, says, name=row["name"], ids=ids)


def loved_music(spotify: Collection[str]) -> list[Listing]:
    """The entries with these Spotify IDs. Raises requests.RequestException if the list cannot be read."""
    return [
        Listing(
            "loved.music",
            "https://loved.music",
            row["verifiedAt"][:10],
            recordings=[{"title": t["title"], "released": t.get("releaseDate"), "isrc": t["isrc"]} for t in row["tracks"]],
            name=row["name"],
            ids={"spotify": row["spotify"]["artistId"]},
        )
        for row in web.get(LOVED_MUSIC)["artists"]
        if row["spotify"]["artistId"] in spotify
    ]
