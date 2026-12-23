"""Titles, dates, and which recordings are the same."""

from __future__ import annotations

from dataclasses import replace
from itertools import permutations

import pytest

from investigator.pages import Page
from investigator.recordings import (
    Recording,
    find,
    in_common,
    isrc_year,
    known_date,
    merge,
    plain,
    song,
)


def rec(title: str, released: str | None = "2024-05-17", seconds: float | None = 180, *isrcs: str) -> Recording:
    return Recording(title, released, seconds, list(isrcs))


# ---------- titles ----------


def test_titles_are_compared_without_guests_and_punctuation():
    assert plain("Don\u2019t Stop! (feat. Somebody)") == plain("dont stop [ft. Somebody Else]") == "dontstop"
    assert plain("Don't Stop (Live)") != plain("Don't Stop")
    assert plain("Cafe\u0301") == plain("CAF\u00c9") == plain("\uff23\uff41\uff46\u00e9"), "written in other characters"


@pytest.mark.parametrize(
    ("one", "other"),
    [
        ("\u0926\u093f\u0932", "\u0926\u0932"),  # Hindi: the vowel is a sign on the letter
        ("\u0e1d\u0e19", "\u0e1d\u0e39\u0e19"),  # Thai, the same
        ("\U0001f30a", "\U0001f525"),  # titles without letters are titles too
        ("\u2764\ufe0f", "\u2600\ufe0f"),
    ],
)
def test_titles_in_any_script_are_kept_apart(one, other):
    assert plain(one) != plain(other) and song(one) != song(other)
    assert len(merge([rec(one), rec(other)])) == 2


@pytest.mark.parametrize(
    "title",
    ["Night Drive (Radio Edit)", "Night Drive (feat. Somebody) [Slowed]", "Night Drive - Live", "Night Drive (Remastered 2024)", "Night Drive (Take 2)", "NIGHT DRIVE (But It Hits Hard) [Rock Cover]"],
)
def test_versions_of_a_song(title):
    assert song(title) == song("Night Drive")


@pytest.mark.parametrize("title", ["Night Drive (Part 2)", "Night Drive II", "Night Drive (Act II)", "Night Drive - The Return", "Night Drives", "(Drive)", "\U0001f30a"])
def test_other_songs(title):
    assert song(title) and song(title) != song("Night Drive")


# ---------- dates ----------


@pytest.mark.parametrize(
    ("text", "known"),
    [
        ("2024-05-17", "2024-05-17"), ("2024-05", "2024-05"), ("2024", "2024"), ("2024-??-17", "2024"), ("2023-00-00", "2023"),
        ("2024-02-30", "2024-02"), ("????-05-17", None), ("0000", None), ("", None), (None, None),
    ],
)  # fmt: skip
def test_dates_keep_what_is_known(text, known):
    assert known_date(text) == known


def test_isrc_year():
    assert isrc_year("USS1Z2400001") == 2024
    assert isrc_year("GBAYE6900001") == 1969
    assert isrc_year("not a code") is None


def test_recordings_from_before_the_generators():
    assert rec("a", "2022-12-31").older and rec("a", "2019").older
    assert not rec("a", "2023-01-01").older
    assert not rec("a", None).older


def test_a_date_that_every_isrc_contradicts_does_not_count():
    assert rec("a", "2019-01-01", 180, "USS1Z2400001").date_disputed
    assert not rec("a", "2019-01-01", 180, "USS1Z2400001").older
    assert rec("a", "2019-01-01", 180, "USS1Z1900001", "USS1Z2400001").older


def test_a_date_from_before_apple_had_the_artist_does_not_count():
    """Unless an ISRC or another source confirms it."""
    late = Recording("a", "2019-01-01", 180, late=True)
    assert late.date_disputed and not late.older
    assert not Recording("a", "2024-01-01", 180, late=True).date_disputed, "there is nothing to dispute"
    assert Recording("a", "2019-01-01", 180, ["USS1Z1900001"], late=True).older
    assert not Recording("a", "2019-01-01", 180, ["USS1Z2400001"]).older

    def merged(*found: Recording) -> list[bool]:
        """Whether they are older songs, in any order."""
        return [x.older for order in permutations(found) for x in merge(replace(r) for r in order)]

    assert merged(late, rec("a", "2024-05-17")) == [False] * 2
    assert merged(late, rec("a", None), late) == [False] * 6
    assert merged(late, rec("a", "2021-05-17"), rec("a", "2024-05-17")) == [True] * 6
    assert merged(late, Recording("a", "2019-01-01", 180, ["USS1Z1900001"])) == [True] * 2


# ---------- the same recording ----------


def test_merging_keeps_the_earliest_date_and_whatever_either_knows():
    apple, musicbrainz = Page("apple", "111"), Page("musicbrainz", "x")
    merged = merge(
        [
            Recording("Same (feat. X)", "2024-05-17", None, ["USS1Z2400001"], pages=[apple]),
            Recording("same", "2024-03-01", 179, ["USS1Z2400002"], "https://example.org/song", [musicbrainz]),
            rec("Same", "2021-01-01", 240),  # another version
            rec("First", "2020-01-01"),
        ]
    )
    assert [(x.title, x.released) for x in merged] == [("First", "2020-01-01"), ("Same", "2021-01-01"), ("Same (feat. X)", "2024-03-01")]
    assert (merged[-1].isrcs, merged[-1].pages) == (["USS1Z2400001", "USS1Z2400002"], [apple, musicbrainz])
    assert (merged[-1].seconds, merged[-1].link) == (179, "https://example.org/song")


@pytest.mark.parametrize(("dates", "kept"), [(("2025-03-01", "2025"), "2025-03-01"), (("2025", "2025-03"), "2025-03"), (("2024", "2025-03-01"), "2024"), ((None, "2024"), "2024")])
def test_a_bare_year_does_not_replace_a_full_date(dates, kept):
    for order in (dates, dates[::-1]):
        assert merge([rec("a", d) for d in order])[0].released == kept


KNOWN = [
    rec("Night Drive", "2024-01-01", 180, "USS1Z2400001"),
    rec("Night Drive (Remastered)", "2024-01-01", 300),
    rec("Gone", "2024-01-01", 180),
    rec("Go", "2024-01-01", 200),
    rec("Chapter I", "2024-01-01", 120),
    rec("Home Again", "2024-01-01", 150),
    rec("Unmeasured", "2024-01-01", None),
    rec("2:27", "2024-01-01", 147),
    rec("Golden Hour", "2024-01-01", 210),
    rec("Golden Hour (Live)", "2024-01-01", 212),
    rec("Act One - Night Fall", "2024-01-01", 160),
]


@pytest.mark.parametrize(
    ("title", "seconds", "isrc", "found"),
    [
        ("night drive", 181, None, "Night Drive"),
        ("02 - Some Name - Night Drive", 181, None, "Night Drive"),
        ("02. Night Drive", 181, None, "Night Drive"),
        ("02_Night_Drive", 181, None, "Night Drive"),
        ("Some Name - Act One - Night Fall", 160, None, "Act One - Night Fall"),
        ("Some Name - Golden Hour (Live)", 210, None, "Golden Hour (Live)"),  # and not the one of just this length
        ("Some_Name_-_Night_Drive_(Official_Audio)", 181, None, "Night Drive"),
        ("Night Drive (Remastered)", 300, None, "Night Drive (Remastered)"),
        ("Night Drive", 300, None, "Night Drive (Remastered)"),
        ("Night Drive (Slowed)", 181, None, "Night Drive"),  # the list does not have this version
        ("Chapter I", 120, None, "Chapter I"),
        ("Chapter II", 120, None, None),  # not "Chapter I" and more
        ("Some Name - Chapter I (Official Audio)", 121, None, "Chapter I"),
        ("Some Name - Go", 200, None, "Go"),
        ("06 - Some Name - 2:27", 147, None, "2:27"),
        ("something else", 100, "USS1Z2400001", "Night Drive"),
        ("Unmeasured", 100, None, "Unmeasured"),
        ("Some Name - Unmeasured", 100, None, None),  # that could be anything
        ("Home", 150, None, None),  # another song, whatever the length
        ("Home Again Tonight", 150, None, None),
        ("Night Drive", 200, None, None),  # another length
        ("Night Drive", None, None, None),  # a file that cannot be read
        ("Unknown", 180, None, None),
        ("-" * 9 + "a-" * 50_000, 180, None, None),  # whoever makes a file can write anything into it
    ],
)
def test_files_are_matched_by_isrc_or_by_title_and_length(title, seconds, isrc, found):
    match = find(KNOWN, title, seconds, isrc)
    assert (match and match.title) == found


def test_copies_differ_by_three_seconds_at_most():
    assert rec("a", seconds=180).as_long_as(183) and not rec("a", seconds=180).as_long_as(183.1)
    short, long = rec("a", seconds=180), rec("a", seconds=184)
    assert find([short, long], "a", 181, None) is short and find([short, long], "a", 183, None) is long, "the closest one"


def test_titles_in_common_have_the_same_length():
    some = [rec("One"), rec("One", None, 240), rec("Two"), rec("Three", None, None)]
    assert in_common(some, [rec("one (feat. X)", None, 181), rec("Two", None, 200), rec("Three")]) == 1
