"""Shared pytest fixtures.

Conventions:
  - HTTP is mocked at the `requests` boundary using the `responses` library.
    Don't mock our own tool functions — exercise the real parsing code with
    canned API responses from `tests/fixtures/`.
  - For agent-loop tests, mock the `anthropic.Anthropic` client at the SDK
    boundary — pass synthetic `Message` objects, don't hit the API.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, urlsplit

import pytest
import requests
import responses

from investigator import lists, web

FIXTURE_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture
def fixture_dir() -> Path:
    return FIXTURE_DIR


@pytest.fixture
def load_fixture():
    """Return a loader that reads JSON fixtures by filename."""

    def _load(name: str) -> Any:
        return json.loads((FIXTURE_DIR / name).read_text(encoding="utf-8"))

    return _load


@dataclass
class Internet:
    """The catalogues and lists behind `claudio artist`, with whatever a test puts into them."""

    pages: dict[str, list[str]] = field(default_factory=dict)  # address in MusicBrainz -> IDs of its artists
    entries: dict[str, dict] = field(default_factory=dict)  # MusicBrainz ID -> artist
    recordings: dict[str, list[dict]] = field(default_factory=dict)  # MusicBrainz ID -> recordings
    songs: dict[str, tuple[str, list[dict]]] = field(default_factory=dict)  # Apple ID -> name, songs
    loved_music: list[dict] = field(default_factory=list)
    down: set[str] = field(default_factory=set)  # hosts that do not answer
    asked: list[str] = field(default_factory=list)  # every address that was called

    def artist(self, mbid: str, name: str, links: tuple[str, ...] = (), about: str = "", shows: int = 0, in_year: str | None = None) -> None:
        """An artist in MusicBrainz, and the pages it is linked to."""
        when = {"begin": in_year, "end": in_year, "ended": True}
        relations = [{"target-type": "url", "type": "streaming", "ended": False, "url": {"resource": link}} for link in links]
        relations += [{"target-type": "event", "type": "main performer", "ended": True, "event": {"id": i, "life-span": when}} for i in range(shows)]
        self.entries[mbid] = {"id": mbid, "name": name, "disambiguation": about, "relations": relations}
        for link in links:
            self.pages.setdefault(link, []).append(mbid)

    def album(self, apple: str, name: str, titles: list[str], released: str = "2024-05-17", seconds: float = 180, only_in: str = "", number: int | None = 1_000_000_000) -> None:
        """Songs on an Apple page, in every store or in one. The number of an album tells when Apple got it, this one in 2015."""
        known = self.songs.setdefault(apple, (name, []))[1]
        for title in titles:
            song = {"wrapperType": "track", "artistId": int(apple), "trackName": title, "releaseDate": f"{released}T12:00:00Z", "collectionId": number}
            link = f"https://music.apple.com/{only_in or 'us'}/song/{len(known) + 1}"
            known.append({**song, "trackTimeMillis": int(seconds * 1000), "trackViewUrl": link, "only in": only_in})

    def answer(self, request: requests.PreparedRequest) -> tuple[int, dict, str]:
        url = urlsplit(request.url or "")
        query = parse_qs(url.query)
        self.asked.append(request.url or "")
        if url.netloc in self.down:
            raise requests.ConnectionError(f"{url.netloc} does not answer")
        status, found = 200, None
        if url.path == "/lookup":
            name, songs = self.songs.get(query["id"][0], ("", []))
            songs = [song for song in songs if song["only in"] in ("", query["country"][0])]
            page = [{"wrapperType": "artist", "artistId": int(query["id"][0]), "artistName": name}] if name else []
            found = {"results": page + songs[: int(query["limit"][0])]}
        elif url.path == "/search":
            term = query["term"][0].casefold()
            rows = [{"artistName": n, "artistLinkUrl": f"https://music.apple.com/us/artist/{i}?uo=4"} for i, (n, _) in self.songs.items() if term in n.casefold()]
            found = {"results": rows}
        elif url.path == "/ws/2/url":
            known = [a for a in query["resource"] if a in self.pages]
            # MusicBrainz answers with the encoded form of an address
            rows = [{"resource": quote(a, safe=":/@"), "relations": [{"artist": self.entries[m]} for m in self.pages[a]]} for a in known]
            found = {"urls": rows} if len(query["resource"]) > 1 else (rows or [None])[0]
        elif url.path == "/ws/2/recording":
            who = query["artist"][0]
            known = [{"artist-credit": [{"artist": {"id": who}}], **row} for row in self.recordings.get(who, [])]
            found = {"recording-count": len(known), "recordings": known[: int(query["limit"][0])]}
        elif url.path.startswith("/ws/2/artist/"):
            found = self.entries.get(url.path.rsplit("/", 1)[1])
        elif url.netloc == "huggingface.co":
            found = {"artists": self.loved_music}
        if found is None:
            status, found = 404, {"error": "Not Found"}
        return status, {}, json.dumps(found)


@pytest.fixture
def internet(monkeypatch, tmp_path_factory) -> Iterator[Internet]:
    fake = Internet()
    monkeypatch.setattr(web, "PAUSE", {})
    empty = tmp_path_factory.mktemp("lists") / "artists.json"
    empty.write_text("[]")
    use_soul_over_ai(monkeypatch, empty)
    with responses.RequestsMock(assert_all_requests_are_fired=False) as mock:
        mock.add_callback(responses.GET, re.compile(r"https://.*"), callback=fake.answer)
        yield fake
    lists.soul_over_ai.cache_clear()


def use_soul_over_ai(monkeypatch, path: Path) -> None:
    monkeypatch.setattr(lists, "SOUL_OVER_AI", path)
    lists.soul_over_ai.cache_clear()
