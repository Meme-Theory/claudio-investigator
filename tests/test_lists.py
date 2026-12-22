"""The published lists of AI music artists."""

from __future__ import annotations

import json

import pytest
import requests

from investigator import lists

from .conftest import use_soul_over_ai

ENTRY = {
    "name": "Some Name", "spotify": "0TestArtist00000000001", "apple": 111, "youtube": None, "removed": False,
    "disclosure": "none", "notes": None, "markers": ["anonymous"], "issue": None, "dateAdded": "2025-11-25T00:00:00Z",
}  # fmt: skip


@pytest.fixture
def soul_over_ai(monkeypatch, tmp_path):
    def use(**changes) -> lists.Listing | None:
        path = tmp_path / "artists.json"
        path.write_text(json.dumps([{**ENTRY, **changes}]))
        use_soul_over_ai(monkeypatch, path)
        return lists.soul_over_ai({"spotify": "0TestArtist00000000001"})

    yield use
    lists._soul_over_ai.cache_clear()


@pytest.mark.parametrize(
    ("disclosure", "notes", "disclosed"),
    [
        ("full", 'The bio states: "All songs are made with AI."', "yes"),
        ("confirmed", "The bio states: “Made with AI.”", "yes"),
        ("partial", 'The bio states: "Vocals: AI."', "partly"),
        ("partial", "Every release is from 2025, with generated covers.", None),  # not the artist's words
        ("confirmed", None, None),
        ("none", 'The label writes "new artist".', None),
    ],
)
def test_a_disclosure_needs_a_quote(soul_over_ai, disclosure, notes, disclosed):
    listing = soul_over_ai(disclosure=disclosure, notes=notes)
    assert listing.disclosed == disclosed
    assert notes is None or listing.says == notes


def test_a_listing_without_notes_shows_the_signs_it_rests_on(soul_over_ai):
    listing = soul_over_ai()
    assert listing.says == "disclosure: none, signs: anonymous"
    assert (listing.since, listing.link) == ("2025-11-25", "https://souloverai.com")
    assert soul_over_ai(issue=12).link.endswith("/issues/12")


def test_entries_are_found_by_id_and_removed_ones_are_not(soul_over_ai):
    soul_over_ai()
    assert lists.soul_over_ai({"apple": "111"})
    assert lists.soul_over_ai({"spotify": "0TestArtist00000000002"}) is None
    assert soul_over_ai(removed=True) is None


def test_the_copy_in_this_repository_has_the_fields():
    lists._soul_over_ai.cache_clear()
    entries = lists._soul_over_ai()
    assert len(entries) > 1_000
    found = [lists.soul_over_ai({"spotify": e["spotify"]}) for e in entries if e["spotify"]]
    assert {x.disclosed for x in found} == {None, "yes", "partly"}


def test_loved_music_is_looked_up_by_spotify_id(internet):
    track = {"title": "One", "isrc": "USS1Z2400001", "releaseDate": "2025-01-01"}
    internet.loved_music = [{"spotify": {"artistId": "0TestArtist00000000001"}, "verifiedAt": "2026-10-01T08:00:00Z", "tracks": [track]}]
    listing = lists.loved_music({"spotify": "0TestArtist00000000001"})
    assert (listing.source, listing.since, listing.disclosed) == ("loved.music", "2026-10-01", None)
    assert listing.recordings == [{"title": "One", "isrc": "USS1Z2400001"}]
    assert lists.loved_music({"spotify": "0TestArtist00000000002"}) is None


def test_loved_music_is_not_asked_without_a_spotify_id(internet):
    assert lists.loved_music({"apple": "111"}) is None
    assert internet.asked == []


def test_a_list_that_has_gone_is_an_error(monkeypatch, internet):
    monkeypatch.setattr(lists, "LOVED_MUSIC", "https://example.org/gone")
    with pytest.raises(requests.RequestException):
        lists.loved_music({"spotify": "0TestArtist00000000001"})
