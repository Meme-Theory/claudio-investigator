"""The rule. No network and no audio: findings go in, answers come out."""

from __future__ import annotations

from dataclasses import replace
from functools import cache
from itertools import product

import pytest

from investigator.lists import Listing
from investigator.resolve import Artist, Recording
from investigator.rule import Decision, Finding, decide, most_in_a_year

QUOTE = Listing("Soul Over AI", "https://souloverai.com", "2025-11-25", "yes", 'The bio states: "Made with AI."')
PART = Listing("Soul Over AI", "https://souloverai.com", "2025-11-25", "partly", 'The bio states: "Vocals: AI."')
ALLEGED = Listing("loved.music", "https://loved.music", "2026-10-01", recordings=[{"title": "New 1", "isrc": None}])


def an_artist(older: int = 0, newer: int = 12, shows: int = 0, **more) -> Artist:
    """`newer` songs came out two months apart, so nobody here is prolific."""
    recordings = [Recording(f"Old {i}", f"{2010 + i % 12}-01-01", 180) for i in range(older)]
    recordings += [Recording(f"New {i}", f"{2023 + i // 6 % 4}-{1 + 2 * (i % 6):02d}-01", 180) for i in range(newer)]
    entry = {"relations": [{"target-type": "event", "type": "main performer", "event": {"id": i}} for i in range(shows)]} if shows else None
    return Artist(recordings=recordings, entry=entry, **more)


def heard(artist: Artist, marked: int, clean: int, older: bool = False, sampled: bool = True) -> list[Finding]:
    """Findings for the first recordings: some with a generator's mark, some without."""
    chosen = [r for r in artist.recordings if r.older == older][: marked + clean]
    assert len(chosen) == marked + clean
    return [Finding(r, i < marked, "", sampled) for i, r in enumerate(chosen)]


def judge(artist: Artist, findings=(), listings=()) -> Decision:
    return decide(replace(artist, listings=list(listings)), list(findings))


def answers(artist: Artist, findings=(), listings=()) -> tuple[str, str]:
    decision = judge(artist, findings, listings)
    return decision.generated.value, decision.verdict.value


# ---------- what the audio says about a new act ----------


@pytest.mark.parametrize(
    ("marked", "clean", "generated", "verdict"),
    [
        (3, 0, "most releases", "ai"),
        (2, 1, "most releases", "ai"),
        (2, 2, "some releases", "likely_ai"),  # half is not most
        (2, 0, "some releases", "likely_ai"),  # two of the three songs needed
        (1, 0, "unclear", "unclear"),  # a single mark never labels an artist
        (1, 11, "unclear", "unclear"),
        (0, 2, "not enough audio", "unclear"),
        (0, 3, "none found", "unclear"),  # nothing found is not "human"
        (0, 0, "not enough audio", "unclear"),
    ],
)
def test_marks_in_the_sample(marked, clean, generated, verdict):
    artist = an_artist()
    assert answers(artist, heard(artist, marked, clean)) == (generated, verdict)


def test_most_needs_songs_from_the_sample():
    """Whoever submits the files cannot pick the ones that speak for the artist."""
    artist = an_artist()
    assert answers(artist, heard(artist, 5, 0, sampled=False)) == ("some releases", "likely_ai")
    assert answers(artist, heard(artist, 0, 5, sampled=False)) == ("not enough audio", "unclear")


def test_false_alarms_do_not_add_up():
    artist = an_artist(newer=40)
    assert answers(artist, heard(artist, 2, 38)) == ("unclear", "unclear")
    assert answers(artist, heard(artist, 4, 36)) == ("some releases", "likely_ai")


def test_versions_of_a_song_count_once():
    """Two marks on one song are one false alarm, if that is what it is."""
    artist = an_artist()
    versions = [Recording(f"New 0{version}", "2025-01-01", 180 + i) for i, version in enumerate((" (Slowed)", " (Radio Edit)", " - Live"))]
    artist.recordings += versions
    marked = [*heard(artist, 1, 0), *(Finding(r, True, "") for r in versions)]
    assert answers(artist, marked) == ("unclear", "unclear")
    assert "in 1 of 1 song checked" in judge(artist, marked).generated.because
    assert answers(artist, [*marked, *heard(artist, 2, 0)[1:]]) == ("some releases", "likely_ai")


def test_a_song_with_an_older_version_is_an_older_song():
    artist = an_artist(newer=0)
    artist.recordings = [Recording(f"Song {i}{version}", released, 180 + i) for i in range(5) for version, released in (("", "2004"), (" (2024 Remaster)", "2024-05-17"))]
    assert judge(artist).performer == ("documented", "5 songs from before 2023")
    assert answers(artist) == ("not enough audio", "likely_human"), "the new versions can still be checked"
    assert answers(artist, [Finding(r, False, "", True) for r in artist.recordings[1:6:2]]) == ("none found", "likely_human")


def test_an_artist_with_two_songs_needs_both_checked():
    artist = an_artist(newer=2)
    assert answers(artist, heard(artist, 2, 0)) == ("most releases", "ai")
    assert answers(artist, heard(artist, 0, 1)) == ("not enough audio", "unclear")
    assert answers(an_artist(newer=1), heard(an_artist(newer=1), 1, 0)) == ("unclear", "unclear")


def test_files_that_could_not_be_checked_count_for_neither_side():
    artist = an_artist()
    findings = [Finding(r, None, "could not be checked", True) for r in artist.recordings[:6]]
    assert answers(artist, findings) == ("not enough audio", "unclear")


def test_without_a_list_of_recordings_there_is_nothing_to_judge():
    assert answers(Artist()) == ("not enough audio", "unclear")
    assert answers(Artist(), listings=[ALLEGED])[1] == "likely_ai", "on the list's word"


def test_no_evidence_counts_the_wrong_way_round():
    """In every combination: a mark or a listing never helps the artist, a clean recording or live shows never hurt.

    One exception: a clean recording can complete the three it takes to say "most releases".
    """
    scale = ["human", "likely_human", "unclear", "likely_ai", "ai"]
    lists = [[], [ALLEGED], [PART], [QUOTE]]

    @cache
    def outcome(older: int, newer: int, shows: int, listed: int, marked: int, clean: int, chosen: int) -> tuple[int, str]:
        artist = an_artist(older, newer, shows)
        extra = [Finding(r, True, "") for r in artist.recordings[older + marked + clean :][:chosen]]
        decision = judge(artist, heard(artist, marked, clean) + extra, lists[listed])
        return scale.index(decision.verdict.value), decision.generated.value

    for older, newer, shows, listed, marked, clean, chosen in product((0, 2, 5), (0, 1, 2, 3, 6), (0, 3), range(4), range(4), range(4), range(2)):
        used = marked + clean + chosen
        if used > newer:
            continue
        level, generated = outcome(older, newer, shows, listed, marked, clean, chosen)
        state = (older, newer, shows, listed, marked, clean, chosen)
        if clean:
            assert outcome(older, newer, shows, listed, marked + 1, clean - 1, chosen)[0] >= level, f"a mark helps: {state}"
        if listed:
            assert level >= outcome(older, newer, shows, listed - 1, marked, clean, chosen)[0], f"a listing helps: {state}"
        if shows:
            assert level <= outcome(older, newer, 0, listed, marked, clean, chosen)[0], f"live shows hurt: {state}"
        if used < newer:
            assert outcome(older, newer, shows, listed, marked + 1, clean, chosen)[0] >= level, f"another mark helps: {state}"
            after, then = outcome(older, newer, shows, listed, marked, clean + 1, chosen)
            assert after <= level or (generated, then) == ("some releases", "most releases"), f"a clean recording hurts: {state}"


# ---------- lists and disclosures ----------


def test_the_artists_own_words():
    artist = an_artist()
    assert answers(artist, listings=[QUOTE])[1] == "ai"
    assert answers(artist, heard(artist, 0, 3), [QUOTE])[1] == "likely_ai", "the audio contradicts it"
    assert answers(artist, listings=[PART])[1] == "likely_ai"
    assert answers(artist, heard(artist, 0, 3), [PART])[1] == "unclear"
    disclosed = judge(artist, listings=[ALLEGED, PART, QUOTE]).disclosed
    assert disclosed == ("yes", 'Soul Over AI: The bio states: "Made with AI."')


def test_being_listed_is_no_proof():
    artist = an_artist()
    assert answers(artist, listings=[ALLEGED]) == ("not enough audio", "likely_ai")
    assert answers(artist, heard(artist, 0, 3), [ALLEGED]) == ("unclear", "unclear")
    decision = judge(artist, heard(artist, 0, 3), [ALLEGED])
    assert "loved.music" in decision.generated.because
    assert any("does not know" in x for x in decision.for_a_person)


def test_a_mark_does_not_weaken_a_listing():
    artist = an_artist()
    assert answers(artist, heard(artist, 1, 0), [ALLEGED]) == ("unclear", "likely_ai")
    assert answers(artist, heard(artist, 1, 2), [ALLEGED]) == ("unclear", "likely_ai")
    assert answers(artist, heard(artist, 1, 11), [ALLEGED]) == ("unclear", "unclear"), "that can be a false alarm"
    assert answers(artist, heard(artist, 0, 1), [ALLEGED]) == ("not enough audio", "unclear"), "the audio speaks against it"
    assert answers(artist, heard(artist, 0, 1, sampled=False), [ALLEGED])[1] == "likely_ai", "a file that the submitter chose does not"
    old = an_artist(older=3, newer=0)
    assert answers(old, listings=[ALLEGED]) == ("none found", "unclear"), "everything is from before the generators"


def test_the_recordings_a_list_objects_to_come_first():
    artist = an_artist()
    assert any("New 1" in x for x in judge(artist, listings=[ALLEGED]).for_a_person)
    assert not any("objects to" in x for x in judge(artist, heard(artist, 0, 3), [ALLEGED]).for_a_person), "New 1 was checked"


def test_prolific_new_acts_without_marks_go_to_a_listener():
    """That is how a generator the check does not know gets noticed."""
    prolific = Artist(recordings=[Recording(f"New {i}", f"2025-{1 + i % 12:02d}-{1 + i % 28:02d}", 180) for i in range(20)])
    assert answers(prolific, heard(prolific, 0, 3)) == ("unclear", "unclear")
    prolific.recordings.append(Recording("Old", "2019-01-01", 180))
    assert answers(prolific, heard(prolific, 0, 3)) == ("none found", "unclear")
    versions = [Recording(f"New {i}{version}", f"2025-0{1 + i}-01", 180) for i in range(5) for version in ("", " (Slowed)", " (Sped Up)", " - Live")]
    assert answers(Artist(recordings=versions), heard(Artist(recordings=versions), 0, 12)) == ("none found", "unclear"), "five songs are not many"


def test_most_in_a_year():
    dates = ["2024-01-01", "2024-06-01", "2024-12-31", "2025-01-01", "2025-03-01", "2026-02-28", "2024", None]
    assert most_in_a_year([[Recording("x", d)] for d in dates]) == 4
    assert most_in_a_year([[Recording("x", d) for d in dates]]) == 1, "one song in many versions"
    assert most_in_a_year([]) == 0


# ---------- protecting real performers ----------


def test_a_body_of_work_from_before_the_generators():
    old_hand = an_artist(older=30, newer=12, shows=5)
    assert answers(old_hand) == ("not enough audio", "likely_human"), "nothing newer was checked"
    assert answers(old_hand, heard(old_hand, 0, 3)) == ("none found", "human")
    assert answers(an_artist(older=30, newer=0, shows=5)) == ("none found", "human")
    assert answers(an_artist(older=30, newer=0)) == ("none found", "likely_human"), "no source documents a performer"
    assert answers(old_hand, heard(old_hand, 0, 3), [ALLEGED])[1] == "likely_human", "a listing alone changes little"


def test_generated_uploads_on_the_page_of_a_real_artist():
    """It happens: six of 149 listed artists found in MusicBrainz are bands or performers from before the generators."""
    old_hand = an_artist(older=30, newer=12, shows=5)
    decision = judge(old_hand, heard(old_hand, 6, 0))
    assert (decision.generated.value, decision.page.value, decision.verdict.value) == ("some releases", "mixed releases", "unclear")
    assert any("Find out who released" in x for x in decision.for_a_person)
    assert answers(old_hand, listings=[QUOTE])[1] == "unclear"
    assert answers(old_hand, heard(old_hand, 1, 5))[1] == "unclear"


def test_a_documented_new_performer():
    newcomer = an_artist(shows=3)
    assert answers(newcomer) == ("not enough audio", "unclear")
    assert answers(newcomer, heard(newcomer, 0, 3)) == ("none found", "likely_human")
    assert answers(newcomer, heard(newcomer, 0, 3), [ALLEGED]) == ("none found", "likely_human")
    assert answers(newcomer, listings=[ALLEGED])[1] == "unclear"
    assert answers(newcomer, listings=[PART])[1] == "unclear"
    decision = judge(newcomer, heard(newcomer, 2, 2))
    assert (decision.page.value, decision.verdict.value) == ("mixed releases", "unclear")
    assert answers(newcomer, heard(newcomer, 3, 0))[1] == "ai", "the audio decides"


def test_band_members_document_a_performer_too():
    artist = an_artist()
    roles = [{"target-type": "artist", "type": "member of band", "artist": {"id": who}} for who in ("singer", "singer", "drummer")]
    artist.entry = {"relations": [*roles, {"target-type": "url", "type": "streaming"}]}
    assert judge(artist).performer == ("documented", "band memberships in MusicBrainz (2)")


def test_marks_in_recordings_that_predate_the_generators():
    """Either the dates are false or the check is wrong. Neither makes a verdict."""
    artist = an_artist(older=30, newer=0, shows=5)
    decision = judge(artist, heard(artist, 3, 0, older=True))
    assert (decision.generated.value, decision.verdict.value) == ("unclear", "unclear")
    assert "dated before 2023" in decision.generated.because
    assert answers(artist, heard(artist, 1, 5, older=True)) == ("none found", "human"), "one can be a false alarm"


def test_a_few_older_songs_are_no_body_of_work():
    artist = an_artist(older=4)
    assert answers(artist, heard(artist, 3, 0)) == ("most releases", "ai")


def test_nothing_newer_than_the_generators():
    artist = an_artist(older=3, newer=0)
    assert judge(artist).verdict == ("likely_human", "everything was released before 2023")
    assert answers(artist, listings=[ALLEGED]) == ("none found", "unclear")
    assert judge(artist, listings=[QUOTE]).verdict == ("likely_ai", "the artist says so, though everything was released before 2023")
    assert judge(artist, listings=[PART]).verdict == ("unclear", "everything was released before 2023, but the artist is on Soul Over AI")
    assert not any("does not know" in x for x in judge(artist, listings=[ALLEGED]).for_a_person), "there is nothing to listen for"
    assert answers(an_artist(older=3, newer=1))[1] == "unclear", "the new one has not been checked"


def test_most_is_measured_against_everything_released():
    """Four older songs and three newer ones, all three generated: that is less than half."""
    artist = an_artist(older=4, newer=3)
    assert answers(artist, heard(artist, 3, 0)) == ("some releases", "likely_ai")


def test_a_shared_page_is_named():
    artist = an_artist(others=["Some Name (producer) https://musicbrainz.org/artist/x"])
    page = judge(artist).page
    assert page.value == "shared" and "producer" in page.because


def test_no_verdict_while_a_source_is_missing():
    artist = an_artist(unavailable={"Apple": "timed out"})
    decision = judge(artist, heard(artist, 3, 0), [QUOTE])
    assert decision.verdict == ("unclear", "Apple could not be read, so a verdict could be wrong")
    assert decision.generated.value == "most releases", "what was found is still shown"


def test_what_a_file_or_a_source_flags_reaches_a_person():
    artist = an_artist(notes=["Compare the pages"])
    findings = heard(artist, 0, 3)
    findings[0].look_at = "carries a tag"
    todo = judge(artist, findings).for_a_person
    assert todo == ["Compare the pages", "New 0: carries a tag"]
