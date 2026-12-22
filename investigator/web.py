"""HTTP for the public catalogues and lists: one session that keeps to the pace each service asks for."""

from __future__ import annotations

import os
import threading
import time
from functools import cache
from typing import Any
from urllib.parse import urlsplit

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

USER_AGENT = "ClAudioInvestigator/0.1 (+https://github.com/Meme-Theory/claudio-investigator)"

# Seconds between two calls: MusicBrainz allows one a second, Apple about twenty a minute
PAUSE = {"musicbrainz.org": 1.1, "itunes.apple.com": 3.1}

_lock = threading.Lock()
_last: dict[str, float] = {}


@cache
def _session() -> requests.Session:
    session = requests.Session()
    # MusicBrainz turns most calls away when it is busy and asks for another try a second later
    retry = Retry(total=12, connect=2, read=2, backoff_factor=1, backoff_max=8, status_forcelist=(429, 500, 502, 503, 504), raise_on_status=False)
    session.mount("https://", HTTPAdapter(max_retries=retry))
    # MusicBrainz asks every application to say who it is
    session.headers["User-Agent"] = os.environ.get("MUSICBRAINZ_USER_AGENT") or USER_AGENT
    return session


def get(url: str, params: Any = None) -> Any:
    """The JSON at this address. Raises requests.RequestException if the service cannot be reached or refuses."""
    host = urlsplit(url).netloc
    with _lock:
        wait = _last.get(host, -1e9) + PAUSE.get(host, 0) - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last[host] = time.monotonic()
    response = _session().get(url, params=params, timeout=30)
    response.raise_for_status()
    return response.json()


def look_up(url: str, params: Any = None) -> Any:
    """Like `get`, but None if there is nothing at this address."""
    try:
        return get(url, params)
    except requests.HTTPError as e:
        if e.response is not None and e.response.status_code == 404:
            return None
        raise
