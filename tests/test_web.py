"""HTTP: what is asked again, and how long the program waits for it."""

from __future__ import annotations

import threading

import pytest
import requests
import responses

from investigator import forms, web

URL = "https://musicbrainz.org/ws/2/x"
CUT_OFF = requests.exceptions.ChunkedEncodingError("the rest did not come")


@pytest.fixture
def mock(clock):
    """Gives the answers in the order in which a test adds them, and the last one again and again."""
    with responses.RequestsMock() as mock:
        yield mock


def test_a_busy_service_is_asked_again(mock, clock, monkeypatch):
    monkeypatch.delenv("MUSICBRAINZ_USER_AGENT", raising=False)
    web._session.cache_clear()
    for status in (429, 503, 500):
        mock.get(URL, status=status)
    mock.get(URL, json={"ok": True})
    assert web.get(URL) == {"ok": True}
    assert 7 <= clock.now < 8, "after one, two and four seconds"
    assert "ClAudioInvestigator" in mock.calls[0].request.headers["User-Agent"]


def test_a_service_can_say_when_to_ask_again(mock, clock):
    """MusicBrainz turns most calls away when it is busy, and wants another one a second later."""
    for _ in range(40):
        mock.get(URL, status=503, headers={"Retry-After": "1"})
    mock.get(URL, json={"ok": True})
    assert web.get(URL) == {"ok": True}
    assert clock.now < 50


def test_a_service_that_wants_too_much_time_does_not_get_it(mock, clock):
    mock.get(URL, status=429, headers={"Retry-After": "300"})
    with pytest.raises(requests.HTTPError, match="429"):
        web.get(URL)
    assert clock.now == 0


@pytest.mark.parametrize("asked", [{}, {"Retry-After": "0"}, {"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"}])
def test_a_service_that_stays_busy_is_given_up(mock, clock, asked):
    mock.get(URL, status=503, headers=asked)
    with pytest.raises(requests.HTTPError, match="503"):
        web.get(URL)
    assert web.PATIENCE - 10 < clock.now <= web.PATIENCE and len(mock.calls) <= web.PATIENCE


@pytest.mark.parametrize("failure", [requests.ConnectionError("gone"), requests.ReadTimeout("no answer"), CUT_OFF])
def test_no_answer_is_no_reason_to_give_up_at_once(mock, clock, failure):
    for _ in range(2):
        mock.get(URL, body=failure)
    mock.get(URL, json={"ok": True})
    assert web.get(URL) == {"ok": True}

    mock.reset()
    mock.get(URL, body=failure)
    with pytest.raises(type(failure)):
        web.get(URL)
    assert len(mock.calls) == 3


@pytest.mark.parametrize("refused", [{"status": 403}, {"status": 400}, {"body": "<html>Come back tomorrow"}])
def test_a_refusal_is_final(mock, refused):
    mock.get(URL, **refused)
    with pytest.raises(requests.RequestException):
        web.get(URL)
    assert len(mock.calls) == 1


@pytest.mark.parametrize(
    ("text", "where"),
    [
        ("<html>Come back tomorrow", "all of it"),
        ("", "all of it"),
        ("null", "all of it"),
        ("[]", "all of it"),
        ("{}", "resource"),
        ('{"resource": 5}', "resource"),
        ('{"resource": "\\ud83d"}', "all of it"),  # half a character
    ],
)
def test_an_answer_in_another_form_is_none(mock, text, where):
    """Whatever the program finds in an answer has been checked, so it cannot stumble over it later."""
    mock.get(URL, body=text)
    with pytest.raises(requests.RequestException, match=rf"^musicbrainz\.org answered in another form than usual: {where}: "):
        web.get(URL, form=forms.Address)
    assert len(mock.calls) == 1
    mock.replace("GET", URL, json={"resource": "\U0001f3b5", "id": "x"})
    assert web.get(URL, form=forms.Address) == {"resource": "\U0001f3b5"}


def test_only_a_missing_page_is_nothing(mock):
    mock.get(URL, status=404)
    assert web.look_up(URL) is None
    mock.replace("GET", URL, status=403)
    with pytest.raises(requests.HTTPError):
        web.look_up(URL)
    assert web.look_up(URL, nothing=(400, 403)) is None


def test_the_pace(mock, clock):
    """Each service has its own, and waiting for one does not hold up another."""
    for host, pause in (("musicbrainz.org", 1), ("itunes.apple.com", 3), ("huggingface.co", 0)):
        mock.get(f"https://{host}/x", json={})
        start = clock.now
        for _ in range(3):
            web.get(f"https://{host}/x")
        assert 2 * pause <= clock.now - start <= 2 * pause + 0.3


def test_an_answer_that_never_ends_is_given_up():
    """`requests` limits the wait for each piece of an answer, and not for all of it. Here the time is real."""
    over, holds_up_the_end = threading.Event(), []

    def answer(request) -> tuple[int, dict, str]:
        holds_up_the_end.append(not threading.current_thread().daemon)
        over.wait(20)
        return 200, {}, "{}"

    with responses.RequestsMock(assert_all_requests_are_fired=False) as mock, web.within(0.05):
        mock.add_callback("GET", "https://huggingface.co/x", answer)
        with pytest.raises(requests.Timeout, match=r"huggingface\.co took too long"):
            web.get("https://huggingface.co/x")
        over.set()
    assert holds_up_the_end == [False], "nor does the program wait for it when it ends"


def test_nothing_is_waited_for_when_the_time_is_up(mock, clock):
    mock.get(URL, status=503)
    with web.within(20), web.within(60):
        with pytest.raises(requests.HTTPError):
            web.get(URL)
        assert 10 < clock.now <= 20
        assert mock.calls[0].request.req_kwargs["timeout"] == 20, "nor does one call take longer"

        clock.now, calls = 20, len(mock.calls)
        with pytest.raises(requests.Timeout, match=r"no time left for musicbrainz\.org"):
            web.get(URL)
        assert len(mock.calls) == calls

    mock.replace("GET", URL, body=requests.ConnectionError("gone"))
    clock.now = 100
    with pytest.raises(requests.ConnectionError), web.within(2):
        web.get(URL)
    assert clock.now < 102, "it does not wait for a try that would come too late"

    mock.replace("GET", URL, json={"ok": True})
    assert web.get(URL) == {"ok": True}
    assert mock.calls[-1].request.req_kwargs["timeout"] == 30
