"""Run the agent loop through the real Anthropic SDK, with only the network faked.

`test_agent.py` replaces the whole client with a `MagicMock`, which accepts any
argument. These tests build a real `Anthropic` client on a fake transport, so an
argument the installed SDK does not take, or a request body the API rejects,
fails here instead of in a live run.
"""

from __future__ import annotations

import json
from collections.abc import Callable

import httpx2
from anthropic import Anthropic, DefaultHttpxClient

from investigator.agent import (
    DEFAULT_MODEL,
    ESCALATION_MODEL,
    TERMINATED_API_ERROR,
    TERMINATED_SUBMIT_VERDICT,
    investigate,
)

VERDICT = {
    "verdict": "likely_ai",
    "confidence": 0.70,
    "markers": ["2024-onwards", "no-musicbrainz"],
    "reasoning": "Catalog originates 2025 with no MusicBrainz entry.",
}
ESCALATION = {
    "trigger": "low-confidence",
    "evidence_summary": "Mixed signals.",
    "current_evidence": [{"source": "itunes", "finding": "one 2025 release"}],
}
# The API answers 400 to any request that carries one of these.
REMOVED_PARAMETERS = {"temperature", "top_p", "top_k"}


def _message(tool: str, tool_input: dict) -> dict:
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": DEFAULT_MODEL,
        "content": [{"type": "tool_use", "id": "toolu_1", "name": tool, "input": tool_input}],
        "stop_reason": "tool_use",
        "stop_sequence": None,
        "usage": {"input_tokens": 100, "output_tokens": 50},
    }


def _client(handler: Callable[[httpx2.Request], httpx2.Response]) -> Anthropic:
    return Anthropic(
        api_key="test-key",
        max_retries=0,
        http_client=DefaultHttpxClient(transport=httpx2.MockTransport(handler)),
    )


def test_both_models_are_called_with_a_request_the_api_accepts() -> None:
    replies = [_message("request_escalation", ESCALATION), _message("submit_verdict", VERDICT)]
    bodies: list[dict] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        assert request.url.path == "/v1/messages"
        bodies.append(json.loads(request.content))
        return httpx2.Response(200, json=replies[len(bodies) - 1])

    result = investigate("Test Artist", client=_client(handler))

    assert result.terminated_by == TERMINATED_SUBMIT_VERDICT
    assert result.verdict is not None
    assert result.budget.input_tokens == 200
    assert [body["model"] for body in bodies] == [DEFAULT_MODEL, ESCALATION_MODEL]
    for body in bodies:
        assert not REMOVED_PARAMETERS & body.keys()
        assert body["system"][0]["cache_control"] == {"type": "ephemeral"}


def test_a_rejected_request_is_reported_and_not_raised() -> None:
    error = {
        "type": "error",
        "error": {"type": "authentication_error", "message": "invalid x-api-key"},
    }
    result = investigate("Test Artist", client=_client(lambda _: httpx2.Response(401, json=error)))

    assert result.terminated_by == TERMINATED_API_ERROR
    assert result.verdict is None
    assert "invalid x-api-key" in (result.error or "")
