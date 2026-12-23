"""The rule. No network and no audio: findings go in, answers come out."""

from __future__ import annotations

from dataclasses import replace
from itertools import product

import pytest

from investigator.lists import Listing
from investigator.recordings import Recording
from investigator.resolve import SAMPLE, Artist
from investigator.rule import Decision, Finding, by_chance, decide, most_in_a_year

QUOTE = Listing("Soul Over AI", "https://souloverai.com", "2025-11-25", "yes", 'The bio states: "Made with AI."')
PART = Listing("Soul Over AI", "https://souloverai.com", "2025-11-25", "partly", 'The bio states: "Vocals: AI."')
ALLEGED = Listing("loved.music", "https://loved.music", "2026-10-01", recordings=[{"title": "New 1", "released": None, "isrc": None}])
SCALE = ["human", "likely_human", "unclear", "likely_ai", "ai"]


def an_artist(older: int = 0, newer: int = 12, shows: int = 0, **more) -> Artist:
    """`newer` songs came out two months apart, so nobody here is prolific."""
    recordings = [Recording(f"Old {i}", f"{2010 + i % 12}-01-01", 180) for i in range(older)]
    recordings += [Recording(f"New {i}", f"{2023 + i // 6 % 4}-{1 + 2 * (i % 6):02d}-01", 180) for i in range(newer)]
    entry = {"id": "x", "relations": [{"target-type": "event", "type": "main performer", "event": {"id": i}} for i in range(shows)]} if shows else None
    return Artist(recordings=recordings, entry=entry, **more)


def heard(artist: Artist, marks: str, others: str = "") -> list[Finding]:
    """Findings for the songs of the sample in their order, and for songs outside it: x has a mark, o has none, . was skipped."""
    sample = [versions[0] for versions in artist.sample()]
    outside = [r for r in artist.recordings if r not in sample and not r.older]
    assert len(marks) <= len(sample) and len(others) <= len(outside)
    pairs = [*zip(sample, marks, strict=False), *zip(outside, others, strict=False)]
    return [Finding(r, mark == "x", "") for r, mark in pairs if mark != "."]


def heard_old(artist: Artist, marks: str) -> list[Finding]:
    return [Finding(r, mark == "x", "") for r, mark in zip(filter(lambda r: r.older, artist.recordings), marks, strict=False)]


def judge(artist: Artist, findings=(), *listings: Listing) -> Decision:
    return decide(replace(artist, listings=list(listings)), list(findings))


def answers(artist: Artist, findings=(), *listings: Listing) -> tuple[str, str]:
    decision = judge(artist, findings, *listings)
    return decision.generated.value, decision.verdict.value


# ---------- what the audio says about a new act ----------


@pytest.mark.parametrize(
    ("marks", "generated", "verdict"),
    [
        ("xxx", "most releases", "ai"),
        ("xxo", "most releases", "ai"),
        ("xx.", "most releases", "ai"),  # whatever the third one is
        ("xxoo", "some releases", "likely_ai"),  # half is not most
        ("xxxooooooooo", "some releases", "likely_ai"),
        ("x..x", "some releases", "likely_ai"),
        ("xoooooooooo", "unclear", "unclear"),  # one mark can be a false alarm
        ("x", "unclear", "unclear"),
        ("ooo", "none found", "unclear"),  # which is not "human"
        ("oo", "not enough audio", "unclear"),
        ("", "not enough audio", "unclear"),
    ],
)
def test_marks_in_the_sample(marks, generated, verdict):
    artist = an_artist()
    assert answers(artist, heard(artist, marks)) == (generated, verdict)


def test_whoever_sends_the_files_cannot_pick_the_ones_that_suit_them():
    """They can check the sample at home. But its order is fixed, and a song that they skip counts against the rest."""
    artist = an_artist()
    for whole, sent in (("oxooxoooxooo", ".x..x...x..."), ("xoooxoxoooxo", "x...x.x...x.")):
        assert answers(artist, heard(artist, whole)) == answers(artist, heard(artist, sent)) == ("some releases", "likely_ai")
    assert answers(artist, heard(artist, "oxoxoxoxoxox")) == ("some releases", "likely_ai")
    assert answers(artist, heard(artist, "o.o.o.o.o.o.")) == ("not enough audio", "unclear")
    assert answers(artist, heard(artist, "o.ooooooooo")) == ("none found", "unclear"), "one of eleven may be missing"
    assert answers(artist, heard(artist, "o.oooooooo")) == ("not enough audio", "unclear"), "but not one of ten"
    assert judge(artist, heard(artist, "o.o")).generated.because == "2 of the first 3 songs of the sample checked"


def test_songs_outside_the_sample():
    artist = an_artist(newer=60)
    assert len(artist.sample()) == SAMPLE == 12
    assert answers(artist, heard(artist, "", "xxxxxxxx")) == ("some releases", "likely_ai"), "somebody picked them"
    assert answers(artist, heard(artist, "", "oooooooo")) == ("not enough audio", "unclear")
    assert answers(artist, heard(artist, "ooo", "xx")) == ("unclear", "unclear"), "in sixty songs, two can be false alarms"
    assert answers(artist, heard(artist, "ooo", "xxx")) == ("some releases", "likely_ai")
    assert answers(artist, heard(artist, "xoo", "x")) == ("unclear", "unclear")
    artist = an_artist(newer=1)
    artist.recordings.append(Recording("Interlude", "2024-01-01", 9))  # too short for the sample
    assert answers(artist, [Finding(r, True, "") for r in artist.recordings]) == ("some releases", "likely_ai"), "most takes two in the sample"


def test_how_many_marks_false_alarms_can_explain():
    """The most recordings with which that is less likely than one in a hundred."""
    for marks, recordings in {2: 26, 3: 78, 4: 148, 5: 230, 6: 320, 7: 418}.items():
        assert by_chance(marks, recordings) < 0.01 <= by_chance(marks, recordings + 1)
    for songs, generated in ((26, "some releases"), (27, "unclear")):
        artist = an_artist(newer=songs)
        assert answers(artist, heard(artist, "", "xx"))[0] == generated
    artist = an_artist(newer=20)
    artist.recordings += [Recording(f"New {i} (Live)", "2026-01-01", 300) for i in range(20)]
    assert answers(artist, heard(artist, "", "xx"))[0] == "unclear", "every version is another chance"


def test_versions_of_a_song_count_once():
    """Two marks on one song are one false alarm, if that is what it is."""
    artist = an_artist()
    first = artist.sample()[0][0].title
    versions = [Recording(f"{first}{version}", "2026-01-01", 180 + i) for i, version in enumerate((" (Slowed)", " (Radio Edit)", " - Live"))]
    artist.recordings += versions
    marked = [*heard(artist, "x"), *(Finding(r, True, "") for r in versions)]
    assert answers(artist, marked) == ("unclear", "unclear")
    assert "in 1 of 1 song checked" in judge(artist, marked).generated.because
    assert answers(artist, [*marked, *heard(artist, ".xx")]) == ("most releases", "ai")
    assert answers(artist, [Finding(versions[0], True, ""), *heard(artist, ".xx")]) == ("most releases", "ai"), "any version will do"
    for mixed in ([*heard(artist, "o"), *marked[1:]], [*marked[1:], *heard(artist, "o")]):
        assert "in 1 of 1 song checked" in judge(artist, mixed).generated.because, "whatever the others show"


def test_an_artist_with_two_songs_needs_both_checked():
    artist = an_artist(newer=2)
    assert answers(artist, heard(artist, "xx")) == ("most releases", "ai")
    assert answers(artist, heard(artist, "oo")) == ("none found", "unclear")
    assert judge(artist, heard(artist, "o")).generated == ("not enough audio", "1 of 2 songs checked")
    assert answers(an_artist(newer=1), heard(an_artist(newer=1), "x")) == ("unclear", "unclear")


def test_files_that_could_not_be_checked_are_no_evidence():
    artist = an_artist()
    findings = [Finding(versions[0], None, "could not be checked") for versions in artist.sample()]
    assert judge(artist, findings).generated == ("not enough audio", "0 of the first 3 songs of the sample checked")


def test_without_a_list_of_recordings_there_is_nothing_to_judge():
    assert answers(Artist()) == ("not enough audio", "unclear")
    assert answers(Artist(), (), ALLEGED)[1] == "likely_ai", "on the list's word"


def test_most_is_measured_against_everything_released():
    """Four older songs and three newer ones, all three generated: that is less than half."""
    artist = an_artist(older=4, newer=3)
    assert answers(artist, heard(artist, "xxx")) == ("some releases", "likely_ai")
    artist = an_artist(older=4)
    assert answers(artist, heard(artist, "xxx")) == ("most releases", "ai")


def test_no_evidence_counts_the_wrong_way_round():
    """In every combination: a mark or a listing never helps the artist, and neither does skipping a song. Live shows never hurt."""
    for older, newer, shows in product((0, 2, 5), range(6), (0, 3)):
        artist, unknown = an_artist(older, newer, shows), an_artist(older, newer)
        size = len(artist.sample())
        level: dict[tuple[str, int], int] = {}
        for marks in map("".join, product("o.x", repeat=size)):
            for listed, listings in enumerate(((), (ALLEGED,), (PART,), (QUOTE,))):
                now = level[marks, listed] = SCALE.index(answers(artist, heard(artist, marks), *listings)[1])
                state = older, shows, marks, listed
                if listed:
                    assert now >= level[marks, listed - 1], f"a listing helps: {state}"
                if shows:
                    assert now <= SCALE.index(answers(unknown, heard(unknown, marks), *listings)[1]), f"live shows hurt: {state}"
        for (marks, listed), now in level.items():
            for i, mark in enumerate(marks):
                if mark == "x":
                    assert all(now >= level[marks[:i] + other + marks[i + 1 :], listed] for other in "o."), f"a mark helps: {older, shows, marks, listed, i}"
                if mark == ".":
                    assert now >= level[marks[:i] + "o" + marks[i + 1 :], listed], f"skipping a song helps: {older, shows, marks, listed, i}"


# ---------- lists and disclosures ----------


def test_the_artists_own_words():
    artist = an_artist()
    assert answers(artist, (), QUOTE)[1] == "ai"
    assert answers(artist, heard(artist, "ooo"), QUOTE)[1] == "likely_ai", "the audio contradicts it"
    assert answers(artist, (), PART)[1] == "likely_ai"
    assert answers(artist, heard(artist, "ooo"), PART)[1] == "unclear"
    assert answers(artist, heard(artist, "o"), PART)[1] == "likely_ai", "one song without a mark is no contradiction"
    assert judge(artist, (), ALLEGED, PART, QUOTE).disclosed == ("yes", 'Soul Over AI: The bio states: "Made with AI."')


def test_being_listed_is_no_proof():
    artist = an_artist()
    assert answers(artist, (), ALLEGED) == ("not enough audio", "likely_ai")
    decision = judge(artist, heard(artist, "ooo"), ALLEGED)
    assert (decision.generated, decision.verdict.value) == (("unclear", "no known fingerprint in 3 songs, but the artist is on loved.music"), "unclear")
    assert any("does not know" in x for x in decision.for_a_person)


def test_what_speaks_against_a_listing():
    artist = an_artist(newer=60)
    assert answers(artist, heard(artist, "o"), ALLEGED) == ("not enough audio", "unclear")
    assert answers(artist, heard(artist, ".o"), ALLEGED)[1] == "likely_ai", "a song was skipped"
    assert answers(artist, heard(artist, "", "o"), ALLEGED)[1] == "likely_ai", "somebody picked that one"
    assert answers(artist, heard(artist, "x"), ALLEGED) == ("unclear", "likely_ai")
    assert answers(artist, heard(artist, "xoo"), ALLEGED) == ("unclear", "likely_ai")
    assert answers(artist, heard(artist, "xoooooooooo"), ALLEGED) == ("unclear", "unclear"), "that can be a false alarm"


def test_the_recordings_a_list_objects_to_come_first():
    artist = an_artist()
    assert any("New 1" in x for x in judge(artist, (), ALLEGED).for_a_person)
    assert not any("objects to" in x for x in judge(artist, heard(artist, "o" * 12), ALLEGED).for_a_person), "it was checked"


def test_prolific_new_acts_without_marks_go_to_a_listener():
    """That is how a generator the check does not know gets noticed."""
    prolific = Artist(recordings=[Recording(f"New {i}", f"2025-{1 + i % 12:02d}-{1 + i % 28:02d}", 180) for i in range(20)])
    assert judge(prolific, heard(prolific, "ooo")).generated == ("unclear", "no known fingerprint in 3 songs, but 20 songs came out within a year")
    assert answers(Artist(recordings=prolific.recordings[1:]), heard(prolific, "ooo")) == ("none found", "unclear"), "nineteen are not that many"
    prolific.recordings.append(Recording("Old", "2019-01-01", 180))
    assert answers(prolific, heard(prolific, "ooo")) == ("none found", "unclear")
    five = Artist(recordings=[Recording(f"New {i}{version}", f"2025-0{1 + i}-01", 180) for i in range(5) for version in ("", " (Slowed)", " (Sped Up)", " - Live")])
    assert answers(five, heard(five, "ooo")) == ("none found", "unclear"), "in twenty versions"


def test_most_in_a_year():
    dates = ["2024-01-01", "2024-06-01", "2024-12-31", "2025-01-01", "2025-03-01", "2026-02-28", "2024", None]
    assert most_in_a_year([[Recording("x", d)] for d in dates]) == 4
    assert most_in_a_year([[Recording("x", d) for d in dates]]) == 1, "one song in many versions"
    assert most_in_a_year([[Recording("x", "2025-03-01")], [Recording("y", "2026-03-01")]]) == 1
    assert most_in_a_year([[Recording("x", "2023-01-01"), Recording("x", "2024-06-01")], [Recording("y", "2024-06-02")]]) == 1, "the first release counts"
    assert most_in_a_year([]) == 0


# ---------- protecting real performers ----------


def test_a_body_of_work_from_before_the_generators():
    old_hand = an_artist(older=30, newer=12, shows=5)
    assert answers(old_hand) == ("not enough audio", "likely_human"), "nothing newer was checked"
    assert answers(old_hand, heard(old_hand, "ooo")) == ("none found", "human")
    assert answers(an_artist(older=30, newer=0, shows=5)) == ("none found", "human")
    assert answers(an_artist(older=30, newer=0)) == ("none found", "likely_human"), "no source documents a performer"
    assert answers(old_hand, heard(old_hand, "ooo"), ALLEGED)[1] == "likely_human", "a listing alone changes little"


def test_whoever_vouches_for_a_performer_cannot_leave_songs_out():
    old_hand = an_artist(older=30, newer=12, shows=5)
    assert answers(old_hand, heard(old_hand, ".ooo")) == ("not enough audio", "likely_human")


def test_generated_uploads_on_the_page_of_a_real_artist():
    """It happens: six of 149 listed artists found in MusicBrainz are bands or performers from before the generators."""
    old_hand = an_artist(older=10, newer=12, shows=5)
    decision = judge(old_hand, heard(old_hand, "xxxxxxxxxxxx"))
    assert (decision.generated.value, decision.page.value, decision.verdict.value) == ("most releases", "mixed releases", "unclear")
    assert any("Find out who released" in x for x in decision.for_a_person)
    assert answers(old_hand, (), QUOTE)[1] == "unclear"
    assert answers(old_hand, heard(old_hand, "xooooo"))[1] == "unclear"


def test_a_documented_new_performer():
    """Somebody else may have put the generated songs on their page. So the audio does not decide who they are."""
    newcomer = an_artist(older=4, shows=3)
    assert answers(newcomer) == ("not enough audio", "unclear")
    assert answers(newcomer, heard(newcomer, "ooo")) == ("none found", "likely_human")
    assert answers(newcomer, heard(newcomer, "ooo"), ALLEGED) == ("none found", "likely_human")
    for findings, listings in ((heard(newcomer, "xxx"), ()), ((), (ALLEGED,)), ((), (PART,)), ((), (QUOTE,))):
        assert judge(newcomer, findings, *listings).verdict.because.endswith("but there is a documented performer")
        assert answers(newcomer, findings, *listings)[1] == "unclear"
    assert judge(newcomer, heard(newcomer, "xxx")).page.value == "mixed releases"


def test_what_documents_a_performer():
    artist = an_artist()
    members = [{"target-type": "artist", "type": "member of band", "artist": {"id": who}} for who in ("singer", "singer", "drummer")]
    shows = [{"target-type": "event", "type": role, "event": {"id": "festival"}} for role in ("main performer", "host")]
    others = [{"target-type": "artist", "type": "collaboration", "artist": {"id": "somebody"}}, {"target-type": "url", "type": "streaming"}]
    for relations, performer in (
        ([*members, *others], ("documented", "band memberships in MusicBrainz (2)")),
        ([*shows, *others], ("documented", "live shows in MusicBrainz (1)")),
        (others, ("unknown", "no live shows, band memberships or body of older work found")),
    ):
        artist.entry = {"id": "x", "relations": relations}
        assert judge(artist).performer == performer


def test_a_song_with_an_older_version_is_an_older_song():
    artist = an_artist(newer=0)
    artist.recordings = [Recording(f"Song {i}{version}", released, 180 + i) for i in range(5) for version, released in (("", "2004"), (" (2024 Remaster)", "2024-05-17"))]
    assert judge(artist).performer == ("documented", "5 songs from before 2023")
    assert answers(artist) == ("none found", "likely_human")


def test_marks_in_songs_from_before_the_generators():
    """Remastering can leave traces, dates can be false, and the check can be wrong. None of these makes a verdict."""
    artist = an_artist(older=30, newer=0, shows=5)
    decision = judge(artist, heard_old(artist, "xxx"))
    assert (decision.generated, decision.verdict.value) == (("unclear", "a generator's mark in 3 songs that first came out before 2023"), "unclear")
    assert any(x.startswith("A generator's mark in songs that first came out before 2023") and x.endswith("Old 0, Old 1, Old 2") for x in decision.for_a_person)
    decision = judge(artist, heard_old(artist, "xooooo"))
    assert (decision.generated.value, decision.verdict.value) == ("none found", "human"), "one can be a false alarm"
    assert any("Old 0" in x for x in decision.for_a_person)


def test_nothing_newer_than_the_generators():
    artist = an_artist(older=3, newer=0)
    assert judge(artist).verdict == ("likely_human", "everything was released before 2023")
    assert answers(artist, (), ALLEGED) == ("none found", "unclear")
    assert judge(artist, (), QUOTE).verdict == ("likely_ai", "the artist says so, though everything was released before 2023")
    assert judge(artist, (), PART).verdict == ("unclear", "everything was released before 2023, but the artist is on Soul Over AI")
    assert not any("does not know" in x for x in judge(artist, (), ALLEGED).for_a_person), "there is nothing to listen for"
    assert answers(an_artist(older=3, newer=1))[1] == "unclear", "the new one has not been checked"


def test_a_list_that_can_be_incomplete_does_not_show_that_everything_is_old():
    artist = an_artist(older=3, newer=0, missing=["no page on Apple Music is known to be this artist's"])
    assert judge(artist).generated == ("not enough audio", "no song from 2023 or later to check")
    assert answers(artist)[1] == "unclear" and answers(artist, (), ALLEGED)[1] == "likely_ai"


# ---------- what goes to a person ----------


def test_a_shared_page_is_named():
    page = judge(an_artist(others=["Some Name (producer) https://musicbrainz.org/artist/x"])).page
    assert page.value == "shared" and "producer" in page.because


def test_no_verdict_while_a_source_is_missing():
    artist = an_artist(unavailable={"Apple": "timed out"})
    decision = judge(artist, heard(artist, "xxx"), QUOTE)
    assert decision.verdict == ("unclear", "Apple could not be read, so a verdict could be wrong")
    assert decision.generated.value == "most releases", "what was found is still shown"


def test_what_a_file_or_a_source_flags_reaches_a_person():
    artist = an_artist(notes=["Compare the pages"])
    artist.recordings.append(Recording("Backdated", "2015-01-01", 180, ["USS1Z2400001"]))
    findings = heard(artist, "ooo")
    findings[0].look_at = "carries a tag"
    assert judge(artist, findings).for_a_person == [
        "Compare the pages",
        f"{findings[0].recording.title}: carries a tag",
        "Dated before 2023, but with ISRCs from later, so they count as new: Backdated",
    ]
