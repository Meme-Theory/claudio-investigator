"""What artists say about using AI in their music.

It counts once somebody has read it: the quotes in the list of Soul Over AI in advance (see lists.py),
everything else by whoever runs the investigation, with `claudio artist --says`.

This module only shows what there is to read. YouTube gives a channel's description to a program, but does
not allow the program to conclude anything from it, or to keep it for more than 30 days. Spotify,
Instagram and TikTok do not give out such texts at all.
"""

from __future__ import annotations

import os
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal, NamedTuple

from . import forms, web
from .pages import LinkError, Page, parse

YOUTUBE = "https://www.googleapis.com/youtube/v3/channels"


@dataclass(frozen=True)
class Statement:
    """The artist's words, and what somebody who read them says they mean."""

    says: Literal["yes", "partly"]  # AI makes the music. Or it has a part in it, also if the artist leaves open which
    quote: str
    link: str  # where the artist says so
    read: str  # the day

    @property
    def page(self) -> Page | None:
        """The artist page that this is on, if it is on one."""
        try:
            return parse(self.link)
        except LinkError:
            return None


class Words(NamedTuple):
    """What an artist page says about the artist, or where to read it."""

    source: str
    line: str
    failed: bool = False  # the source was asked and did not answer


def to_read(pages: Iterable[Page]) -> list[Words]:
    """What these pages say. YouTube is only asked if there is a key for it."""
    key = os.environ.get("YOUTUBE_API_KEY")
    found = []
    for page in pages:
        if page.platform == "spotify":
            found.append(Words("Spotify", f"read the bio on {page.link}"))
        elif page.platform == "youtube":
            found.append(_channel(page, key) if key else Words("YouTube", f"read the description on {page.link}"))
    return found


def _channel(page: Page, key: str) -> Words:
    """The description of a YouTube channel. The key goes into a header, because an error message repeats the address."""
    channel = {"forHandle" if page.id.startswith("@") else "id": page.id}
    try:
        answer = web.get(YOUTUBE, {"part": "snippet", **channel}, {"X-Goog-Api-Key": key}, forms.Channels)
    except OSError as e:  # requests' exceptions are OSErrors
        return Words("YouTube", f"{page.link} could not be read: {e}", failed=True)
    if not answer.get("items"):
        return Words("YouTube", f"{page.link} is not there any more")
    text = " ".join(answer["items"][0]["snippet"]["description"].split())
    return Words("YouTube", f'"{text}" on {page.link}' if text else f"{page.link} has no description")
