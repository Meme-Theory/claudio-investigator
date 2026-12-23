"""Shared fixtures. The tests fake HTTP at the edge of `requests`, with the `responses` library, and run all of our own code."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, urlsplit

import pytest
import requests
import responses

from investigator import lists, web


@dataclass
class Clock:
    """In place of `time`. It moves when the program waits, and when a test says that an answer takes a while."""

    now: float = 0

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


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
    """The catalogues and lists behind an investigation, with whatever a test puts into them."""

    pages: dict[str, list[str]] = field(default_factory=dict)  # address in MusicBrainz -> IDs of its artists
    entries: dict[str, dict] = field(default_factory=dict)  # MusicBrainz ID -> artist
    recordings: dict[str, list[dict]] = field(default_factory=dict)  # MusicBrainz ID -> recordings
    songs: dict[str, tuple[str, list[dict]]] = field(default_factory=dict)  # Apple ID -> name, songs
    channels: dict[str, str] = field(default_factory=dict)  # YouTube handle or channel ID -> description
    loved_music: list[dict] = field(default_factory=list)
    down: set[str] = field(default_factory=set)  # hosts that do not answer
    answers: dict[str, int] = field(default_factory=dict)  # host -> how many calls it answers before it goes down
    instead: dict[str, tuple[int, str]] = field(default_factory=dict)  # part of an address -> status and text of the answer
    takes: float = 0  # seconds until an answer comes
    clock: Clock = field(default_factory=Clock)
    asked: list[str] = field(default_factory=list)  # every address that was called

    def artist(self, mbid: str, name: str, links: tuple[str, ...] = (), about: str = "", shows: int = 0, in_year: str | None = None) -> None:
        """An artist in MusicBrainz, and the pages it is linked to."""
        when = {"begin": in_year, "end": in_year, "ended": True}
        relations = [{"target-type": "url", "type": "streaming", "ended": False, "url": {"resource": link}} for link in links]
        relations += [{"target-type": "event", "type": "main performer", "ended": True, "event": {"id": str(i), "life-span": when}} for i in range(shows)]
        self.entries[mbid] = {"id": mbid, "name": name, "disambiguation": about, "relations": relations}
        for link in links:
            self.pages.setdefault(link, []).append(mbid)

    def album(self, apple: str, name: str, titles: list[str], released: str = "2024-05-17", seconds: float = 180, only_in: str = "", number: int | None = 1_000_000_000) -> None:
        """Songs on an Apple page, in every store or in one. The number of an album tells when Apple got it, this one in 2015."""
        known = self.songs.setdefault(apple, (name, []))[1]
        for title in titles:
            song = {"wrapperType": "track", "artistId": int(apple), "trackName": title, "releaseDate": f"{released}T12:00:00Z", "collectionId": number}
            link = f"https://music.apple.com/{only_in or 'us'}/song/{len(known) + 1}"
            known.append({**song, "trackTimeMillis": int(seconds * 1000), "trackViewUrl": f"{link}&uo=4", "only in": only_in})

    def answer(self, request: requests.PreparedRequest) -> tuple[int, dict, str]:
        url = urlsplit(request.url or "")
        query = parse_qs(url.query, keep_blank_values=True)
        self.asked.append(request.url or "")
        patience = request.req_kwargs["timeout"]
        self.clock.now += min(self.takes, patience)
        if self.takes > patience:
            raise requests.ReadTimeout(f"{url.netloc} takes too long")
        if url.netloc in self.answers:
            self.answers[url.netloc] -= 1
        if url.netloc in self.down or self.answers.get(url.netloc, 0) < 0:
            raise requests.ConnectionError(f"{url.netloc} does not answer")
        for part, (status, text) in self.instead.items():
            if part in (request.url or ""):
                return status, {}, text
        status, found = 200, None
        included = query.get("inc", [""])[0].split("+")  # what MusicBrainz is asked to add
        if url.netloc == "musicbrainz.org" and query.get("fmt") != ["json"]:
            return 200, {}, "<metadata/>"
        if url.path == "/lookup" and query["country"][0] == "uk":  # Apple calls it "gb"
            return 400, {}, "{}"
        if url.path == "/lookup":
            name, songs = self.songs.get(query["id"][0], ("", []))
            songs = [song for song in songs if song["only in"] in ("", query["country"][0]) and query.get("entity") == ["song"]]
            page = [{"wrapperType": "artist", "artistId": int(query["id"][0]), "artistName": name}] if name else []
            found = {"results": page + songs[: int(query["limit"][0])]}
        elif url.path == "/search" and query.get("entity") == ["musicArtist"]:
            term = query["term"][0].casefold()
            found = {"results": [{"artistId": int(i), "artistName": n, "primaryGenreName": "Pop"} for i, (n, _) in self.songs.items() if term in n.casefold()]}
        elif url.path == "/ws/2/url":
            known = [a for a in query["resource"] if a in self.pages]
            # MusicBrainz answers with the encoded form of an address
            rows = [{"resource": quote(a, safe=":/@"), "relations": [_streams(self.entries[m]) for m in self.pages[a] if "artist-rels" in included]} for a in known]
            found = {"urls": rows} if len(query["resource"]) > 1 else (rows or [None])[0]
        elif url.path == "/ws/2/recording":
            who = query["artist"][0]
            known = [{"artist-credit": [{"artist": {"id": who}}], **row} for row in self.recordings.get(who, [])]
            unasked = [key for key, part in (("artist-credit", "artist-credits"), ("isrcs", "isrcs")) if part not in included]
            known = [{key: value for key, value in row.items() if key not in unasked} for row in known]
            found = {"recording-count": len(known), "recordings": known[: int(query["limit"][0])]}
        elif url.path.startswith("/ws/2/artist/"):
            if found := self.entries.get(url.path.rsplit("/", 1)[1]):
                found = {**found, "relations": [x for x in found["relations"] if f"{x['target-type']}-rels" in included]}
        elif url.netloc == "huggingface.co":
            found = {"artists": self.loved_music}
        elif url.path == "/youtube/v3/channels" and "X-Goog-Api-Key" in request.headers and query.get("part") == ["snippet"]:
            asked = [who for key in ("forHandle", "id") for who in query.get(key, []) if who.startswith("@") == (key == "forHandle")]
            known = [self.channels[who] for who in asked if who in self.channels]
            found = {"items": [{"snippet": {"description": text}} for text in known]} if known else {"pageInfo": {"totalResults": 0}}
        if found is None:
            status, found = 404, {"error": "Not Found"}
        return status, {}, json.dumps(found)


def _streams(who: dict) -> dict:
    """What MusicBrainz says about an address: that this artist's music is there."""
    return {"target-type": "artist", "type": "streaming", "begin": None, "end": None, "artist": who}


@pytest.fixture
def clock(monkeypatch) -> Clock:
    fake = Clock()
    monkeypatch.setattr(web, "time", fake)
    monkeypatch.setattr(web, "_last", {})
    return fake


@pytest.fixture
def internet(monkeypatch, tmp_path_factory, clock) -> Iterator[Internet]:
    fake = Internet(clock=clock)
    monkeypatch.setenv("YOUTUBE_API_KEY", "")  # also if there is one in .env
    use_soul_over_ai(monkeypatch, tmp_path_factory.mktemp("lists"))
    lists.loved_music.cache_clear()
    with responses.RequestsMock(assert_all_requests_are_fired=False) as mock:
        mock.add_callback(responses.GET, re.compile(r"https://.*"), callback=fake.answer)
        yield fake
    lists.soul_over_ai.cache_clear()
    lists.loved_music.cache_clear()


def use_soul_over_ai(monkeypatch, folder: Path, entries: Iterable[dict] = (), said: dict[str, str | None] | None = None) -> None:
    """Puts these entries into the list, and what their quotes say by the ID of the entry."""
    for name, content in (("SOUL_OVER_AI", list(entries)), ("QUOTES", said or {})):
        path = folder / f"{name}.json"
        path.write_text(json.dumps(content))
        monkeypatch.setattr(lists, name, path)
    lists.soul_over_ai.cache_clear()
