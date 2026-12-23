"""HTTP for the public catalogues and lists: one session that keeps to the pace each service asks for."""

from __future__ import annotations

import contextlib
import math
import os
import threading
import time
from collections.abc import Collection, Iterator
from concurrent.futures import Future
from functools import cache
from itertools import count
from typing import Any
from urllib.parse import urlsplit

import requests
from pydantic import TypeAdapter, ValidationError

USER_AGENT = "ClAudioInvestigator/0.1 (+https://github.com/Meme-Theory/claudio-investigator)"

# Seconds between two calls: MusicBrainz allows one a second, Apple about twenty a minute
PAUSE = {"musicbrainz.org": 1.1, "itunes.apple.com": 3.1}
BUSY = {429, 500, 502, 503, 504}
PATIENCE = 60  # seconds for one call. MusicBrainz turns most calls away when it is busy, and asks for another try a second later
TRIES = 3  # at a service that does not answer


class Unreadable(requests.RequestException):
    """A service answered, but not with what it should."""


_lock = threading.Lock()
_last: dict[str, float] = {}
_end = math.inf  # of the time that `within` allows


@cache
def _session() -> requests.Session:
    session = requests.Session()
    # MusicBrainz asks every application to say who it is
    session.headers["User-Agent"] = os.environ.get("MUSICBRAINZ_USER_AGENT") or USER_AGENT
    return session


@contextlib.contextmanager
def within(seconds: float) -> Iterator[None]:
    """Whatever has no answer after this time gets none."""
    global _end
    before = _end
    _end = min(before, time.monotonic() + seconds)
    try:
        yield
    finally:
        _end = before


def get(url: str, params: Any = None, headers: dict[str, str] | None = None, form: Any = Any) -> Any:
    """What `form` describes of the JSON at this address: see forms.py.

    Raises requests.RequestException if the service cannot be reached, refuses, takes too long, or answers in another form.
    """
    host = urlsplit(url).netloc
    end = min(time.monotonic() + PATIENCE, _end)
    for tried in count(1):
        _wait_for_its_turn(host)
        if (left := end - time.monotonic()) <= 0:
            raise requests.Timeout(f"there was no time left for {host}")
        pause = min(2 ** (tried - 1), 8)
        try:
            response = _fetch(url, params, headers, left)
        except (requests.ConnectionError, requests.Timeout, requests.exceptions.ChunkedEncodingError):
            if tried == TRIES or time.monotonic() + pause > end:
                raise
        else:
            if (asked := response.headers.get("Retry-After", "")).isdecimal():
                pause = max(int(asked), 1)
            if response.status_code not in BUSY or time.monotonic() + pause > end:
                break
        time.sleep(pause)
    response.raise_for_status()
    try:
        return _reader(form).validate_json(response.content)
    except ValidationError as e:
        first = e.errors()[0]
        where = ".".join(map(str, first["loc"])) or "all of it"
        raise Unreadable(f"{host} answered in another form than usual: {where}: {first['msg']}") from e


def _fetch(url: str, params: Any, headers: dict[str, str] | None, seconds: float) -> requests.Response:
    """The answer, if all of it is here in time. The timeout of `requests` only limits the wait for the next piece of it."""
    answer: Future[requests.Response] = Future()

    def ask() -> None:
        try:
            answer.set_result(_session().get(url, params=params, headers=headers, timeout=min(seconds, 30)))
        except BaseException as e:  # it is raised again below
            answer.set_exception(e)

    threading.Thread(target=ask, daemon=True).start()  # an executor would wait for it at the end of the program
    try:
        return answer.result(seconds)
    except TimeoutError as e:
        raise requests.Timeout(f"{urlsplit(url).netloc} took too long") from e


@cache
def _reader(form: Any) -> TypeAdapter[Any]:
    return TypeAdapter(form)


def _wait_for_its_turn(host: str) -> None:
    with _lock:
        wait = _last.get(host, -math.inf) + PAUSE.get(host, 0) - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last[host] = time.monotonic()


def look_up(url: str, params: Any = None, form: Any = Any, nothing: Collection[int] = (404,)) -> Any:
    """Like `get`, but None if there is nothing at this address, which the service says with one of these numbers."""
    try:
        return get(url, params, form=form)
    except requests.HTTPError as e:
        if e.response is not None and e.response.status_code in nothing:
            return None
        raise
