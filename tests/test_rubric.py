"""Tests for the rubric: signal taxonomy, prompt structure, verdict tool schema.

These are pure-Python tests with no external deps — safe to run in any env.
"""

from __future__ import annotations

import re

from investigator.rubric import (
    REQUEST_ESCALATION_TOOL,
    SIGNAL_MARKERS,
    SONNET_ADDENDUM,
    SUBMIT_VERDICT_TOOL,
    SYSTEM_PROMPT,
    build_initial_prompt,
)
from investigator.schema import Evidence, Verdict


def test_signal_markers_are_unique_and_kebab_case() -> None:
    assert len(SIGNAL_MARKERS) == len(set(SIGNAL_MARKERS)), "duplicate markers"
    for m in SIGNAL_MARKERS:
        assert m == m.lower(), f"marker not lowercase: {m}"
        assert " " not in m, f"marker has whitespace: {m}"
        assert "_" not in m, f"marker has underscore (use hyphen): {m}"


def test_submit_verdict_schema_markers_match_taxonomy() -> None:
    """If you add a marker, update both SIGNAL_MARKERS and the enum in the schema.

    This test makes that coupling explicit so neither side drifts silently.
    """
    schema_enum = SUBMIT_VERDICT_TOOL["input_schema"]["properties"]["markers"]["items"]["enum"]
    assert schema_enum == SIGNAL_MARKERS


def test_every_marker_is_defined_and_categorized_in_the_prompt() -> None:
    """A marker the prompt never explains gets flagged at random, and one the
    prompt explains but the schema rejects costs a retry."""
    table = SYSTEM_PROMPT.split("Independent signal categories")[1].split("Markers within ONE category")[0]
    categorized = re.findall(r"`([a-z0-9-]+)`", table)
    assert sorted(categorized) == sorted(SIGNAL_MARKERS)
    for marker in SIGNAL_MARKERS:
        assert f"  • `{marker}`" in SYSTEM_PROMPT, f"{marker} has no definition"


def test_a_human_verdict_is_allowed_for_an_artist_who_shares_a_name() -> None:
    evidence = [Evidence(source="musicbrainz", finding="three artists share this name")]
    verdict = Verdict(verdict="human", confidence=0.90, evidence=evidence, reasoning="Named members.")
    assert verdict.verdict == "human"
    assert "A SHARED NAME IS NOT EVIDENCE" in SYSTEM_PROMPT


def test_system_prompt_mentions_submit_verdict() -> None:
    assert "submit_verdict" in SYSTEM_PROMPT


def test_build_initial_prompt_includes_artist_name() -> None:
    prompt = build_initial_prompt("Kaizuken")
    assert "Kaizuken" in prompt


def test_build_initial_prompt_renders_hints() -> None:
    prompt = build_initial_prompt(
        "Echo",
        {
            "spotify_url": "https://open.spotify.com/artist/abc",
            "submitter_notes": "rapid release cadence",
        },
    )
    assert "spotify.com/artist/abc" in prompt
    assert "rapid release cadence" in prompt


def test_request_escalation_tool_shape() -> None:
    assert REQUEST_ESCALATION_TOOL["name"] == "request_escalation"
    triggers = REQUEST_ESCALATION_TOOL["input_schema"]["properties"]["trigger"]["enum"]
    assert set(triggers) == {
        "name-variant-mismatch",
        "historical-gap-recent-burst",
        "low-confidence",
    }
    required = set(REQUEST_ESCALATION_TOOL["input_schema"]["required"])
    assert required == {"trigger", "evidence_summary", "current_evidence"}


def test_system_prompt_describes_escalation_triggers() -> None:
    assert "WHEN TO ESCALATE" in SYSTEM_PROMPT
    assert "request_escalation" in SYSTEM_PROMPT
    # Each trigger must appear in human-readable form so Haiku can route correctly.
    assert "NAME-VARIANT MISMATCH" in SYSTEM_PROMPT
    assert "HISTORICAL GAP" in SYSTEM_PROMPT
    assert "LOW CONFIDENCE" in SYSTEM_PROMPT


def test_sonnet_addendum_drops_escalation_authority() -> None:
    """Sonnet must NOT be told it can escalate further — it's the terminal model."""
    flattened = " ".join(SONNET_ADDENDUM.split())
    assert "submit_verdict" in flattened.lower()
    assert "do NOT have access to request_escalation" in flattened
