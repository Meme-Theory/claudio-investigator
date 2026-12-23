"""Published lists of AI music artists, looked up by platform ID.

Being on a list is somebody's assessment. It raises suspicion, and it says which recordings to check
first. It answers "is that disclosed?" only where the list quotes the artist.

  Soul Over AI  closed project, copied into this repository. Has quotes and IDs on several platforms.
  loved.music   updated daily, and entries go when a complaint is upheld. So it is read at every run and
                never copied. Names the recordings it objects to.

Both are licensed CC BY 4.0: name them and link to them wherever their data is shown.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any

from . import forms, web
from .pages import Page

SOUL_OVER_AI = Path(__file__).parents[1] / "analysis/soul-over-ai/dist/artists.json"
# What the artists say in its quotes, by the ID of the entry. "yes": AI makes the music. "partly": it has a part in it, or
# they leave that open. null: nothing about the sound. analysis/README.md has the guide by which they were read
QUOTES = Path(__file__).parents[1] / "analysis/soul-over-ai-quotes.json"
LOVED_MUSIC = "https://huggingface.co/datasets/VernonLovedMusic/loved-music-ai-artists/resolve/main/ai-artists.json"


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
    said = json.loads(QUOTES.read_text(encoding="utf-8"))
    return [_entry(row, said.get(row["id"])) for row in json.loads(SOUL_OVER_AI.read_text(encoding="utf-8")) if not row["removed"]]


def _entry(row: dict[str, Any], disclosed: str | None) -> Listing:
    says = row["notes"] or f"disclosure: {row['disclosure']}, signs: {', '.join(row['markers']) or 'none given'}"
    link = f"https://github.com/xoundbyte/soul-over-ai/issues/{row['issue']}" if row["issue"] else "https://souloverai.com"
    ids = {platform: str(row[platform]) for platform in ("spotify", "apple", "youtube") if row[platform]}
    return Listing("Soul Over AI", link, row["dateAdded"][:10], disclosed, says, name=row["name"], ids=ids)


@cache
def loved_music() -> list[Listing]:
    """Every entry that says which artist it means. Raises requests.RequestException if the list cannot be read."""
    rows = web.get(LOVED_MUSIC, form=forms.LovedMusic)["artists"]
    entries = [
        Listing(
            "loved.music",
            "https://loved.music",
            (row.get("verifiedAt") or "")[:10] or "an unknown day",
            recordings=[{"title": t["title"], "released": t.get("releaseDate"), "isrc": t.get("isrc")} for t in row.get("tracks") or () if t.get("title")],
            name=row["name"],
            ids={"spotify": row["spotify"]["artistId"]},
        )
        for row in rows
        if row.get("name") and (row.get("spotify") or {}).get("artistId")
    ]
    if rows and not entries:
        raise web.Unreadable("no entry in the list says which artist it means")
    return entries
