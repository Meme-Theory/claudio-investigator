"""The rule. No network and no audio: findings go in, answers come out."""

from __future__ import annotations

from dataclasses import replace
from itertools import product

import pytest

from investigator.lists import Listing
from investigator.recordings import Recording
from investigator.resolve import SAMPLE, Artist
from investigator.rule import Decision, Finding, by_chance, decide, most_in_a_year
from investigator.statements import Statement

QUOTE = Listing("Soul Over AI", "https://souloverai.com", "2025-11-25", "yes", 'The bio states: "Made with AI."')
PART = Listing("Soul Over AI", "https://souloverai.com", "2025-11-25", "partly", 'The bio states: "Vocals: AI."')
ALLEGED = Listing("loved.music", "https://loved.music", "2026-10-01", recordings=[{"title": "New 1", "released": None, "isrc": None}])
SCALE = ["human", "likely_human", "unclear", "likely_ai", "ai"]


def an_artist(older: int = 0, newer: int = 12, shows: int = 0, until: int = 2022, **more) -> Artist:
    """`newer` songs came out two months apart, so nobody here is prolific. The older ones came out in the years until then."""
    recordings = [Recording(f"Old {i}", f"{until - i % 12}-01-01", 180) for i in range(older)]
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
    """In every combination: a mark or a listing never helps the artist, and neither does skipping a song. Live shows and older songs never hurt."""
    for older, newer, shows, until in product((0, 2, 5), range(6), (0, 3), (2022, 2004)):
        artist, unknown, new = an_artist(older, newer, shows, until), an_artist(older, newer, 0, until), an_artist(0, newer)
        size = len(artist.sample())
        level: dict[tuple[str, int], int] = {}
        for marks in map("".join, product("o.x", repeat=size)):
            for listed, listings in enumerate(((), (ALLEGED,), (PART,), (QUOTE,))):
                now = level[marks, listed] = SCALE.index(answers(artist, heard(artist, marks), *listings)[1])
                state = older, shows, until, marks, listed
                if listed:
                    assert now >= level[marks, listed - 1], f"a listing helps: {state}"
                if shows:
                    assert now <= SCALE.index(answers(unknown, heard(unknown, marks), *listings)[1]), f"live shows hurt: {state}"
                elif older:
                    assert now <= SCALE.index(answers(new, heard(new, marks), *listings)[1]), f"older songs hurt: {state}"
        for (marks, listed), now in level.items():
            for i, mark in enumerate(marks):
                if mark == "x":
                    assert all(now >= level[marks[:i] + other + marks[i + 1 :], listed] for other in "o."), f"a mark helps: {older, shows, until, marks, listed, i}"
                if mark == ".":
                    assert now >= level[marks[:i] + "o" + marks[i + 1 :], listed], f"skipping a song helps: {older, shows, until, marks, listed, i}"


# ---------- lists and disclosures ----------


def test_the_artists_own_words():
    artist = an_artist()
    assert answers(artist, (), QUOTE)[1] == "ai"
    assert answers(artist, heard(artist, "ooo"), QUOTE)[1] == "likely_ai", "the audio contradicts it"
    assert answers(artist, (), PART)[1] == "likely_ai"
    assert answers(artist, heard(artist, "ooo"), PART)[1] == "unclear"
    assert answers(artist, heard(artist, "o"), PART)[1] == "likely_ai", "one song without a mark is no contradiction"
    assert judge(artist, (), ALLEGED, PART, QUOTE).disclosed == ("yes", 'Soul Over AI: The bio states: "Made with AI."')


def test_words_that_a_person_has_read():
    artist = an_artist()
    part, whole = (Statement(says, "Made with AI", "https://band.example", "2026-12-01") for says in ("partly", "yes"))
    for statements, listings, value in (([part], [], "partly"), ([part, whole], [PART], "yes"), ([part], [QUOTE], "yes"), ([whole], [], "yes")):
        assert judge(replace(artist, statements=statements), (), *listings).disclosed.value == value
    decision = judge(replace(artist, statements=[whole]), (), QUOTE)
    assert decision.disclosed == ("yes", '"Made with AI" on https://band.example')
    assert decision.verdict == ("ai", "the artist says so")
    old_hand = replace(an_artist(older=30, newer=12, shows=5), statements=[whole])
    assert judge(old_hand, heard(old_hand, "ooo")).verdict.value == "unclear", "a documented performer"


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
    assert judge(prolific).verdict == ("unclear", "nothing settles it, but 20 songs came out within a year")
    assert answers(Artist(recordings=prolific.recordings[1:]), heard(prolific, "ooo")) == ("none found", "unclear"), "nineteen are not that many"
    prolific.recordings.append(Recording("Old", "2021-01-01", 180))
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
    unknown = an_artist(older=30, newer=12)
    assert answers(unknown, heard(unknown, "ooo"), ALLEGED) == ("none found", "likely_human"), "whoever they are"
    assert judge(old_hand, heard(old_hand, "ooo"), QUOTE).verdict == ("unclear", "a body of work from before 2023, and signs of generated releases")
    assert judge(old_hand, (), ALLEGED).verdict == ("unclear", "a body of work from before 2023, but the artist is on loved.music, and there is not enough audio of newer songs")


def test_whoever_vouches_for_a_performer_cannot_leave_songs_out():
    old_hand = an_artist(older=30, newer=12, shows=5)
    assert answers(old_hand, heard(old_hand, ".ooo")) == ("not enough audio", "likely_human")


def test_generated_uploads_on_the_page_of_a_real_artist():
    """Platforms sort releases by name, so anyone's can end up there."""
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
    roles = ("main performer", "support act", "guest performer", "supporting DJ", "orchestra", "conductor")
    shows = [{"target-type": "event", "type": role, "event": {"id": "festival"}} for role in roles]
    others = [{"target-type": "artist", "type": "collaboration", "artist": {"id": "somebody"}}, {"target-type": "url", "type": "streaming"}]
    others += [{"target-type": "event", "type": role, "event": {"id": "evening"}} for role in ("tribute to", "artwork", "host")]
    for relations, performer in (
        ([*members, *others], ("documented", "band memberships in MusicBrainz (2)")),
        ([*shows, *others], ("documented", "live shows in MusicBrainz (1)")),
        *(([show], ("documented", "live shows in MusicBrainz (1)")) for show in shows),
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
    for listing in (QUOTE, PART):
        assert judge(artist, (), listing).verdict == ("unclear", "everything was released before 2023, but the artist is on Soul Over AI")
    assert not any("does not know" in x for x in judge(artist, (), ALLEGED).for_a_person), "there is nothing to listen for"
    assert answers(an_artist(older=3, newer=1))[1] == "unclear", "the new one has not been checked"


def test_a_list_that_can_be_incomplete_does_not_show_that_everything_is_old():
    artist = an_artist(older=3, newer=0, missing=["no page on Apple Music is known to be this artist's"])
    assert judge(artist).generated == ("not enough audio", "no song from 2023 or later to check")
    assert judge(artist).verdict == ("unclear", "nothing settles it")


# ---------- names that somebody else uses now ----------


def test_the_name_of_an_artist_who_stopped():
    """A band had twelve songs until 2004, and played live. In 2023 generated songs start to come out on the same page."""
    artist = an_artist(older=12, newer=13, shows=3, until=2004)
    about = ". This is about the songs since 2023-01-01. The rest can be another artist's: 12 songs from before 2023 and live shows in MusicBrainz (3)"
    decision = judge(artist, heard(artist, "xxx"))
    assert decision.verdict == ("ai", f"most releases are generated{about}")
    assert decision.since == "2023-01-01"
    assert decision.page == ("unknown", "nothing is known of this artist between 2004-01-01 and 2023-01-01, so somebody else may be using the name")
    assert decision.performer == ("unknown", "12 songs from before 2023 and live shows in MusicBrainz (3), but nothing except releases since 2023-01-01")
    assert decision.for_a_person[0] == "Nothing is known of this artist between 2004-01-01 and 2023-01-01. Find out whether somebody else is using the name now"
    assert judge(artist, (), ALLEGED).verdict == ("likely_ai", f"on the word of loved.music alone{about}")
    assert judge(artist, heard(artist, "ooo")).verdict == ("unclear", f"no known fingerprint, which does not prove that a person made the recordings{about}")

    artist = an_artist(older=12, newer=13, shows=3)
    decision = judge(artist, heard(artist, "xxx"))
    assert (decision.verdict.value, decision.since, decision.performer.value) == ("unclear", None, "documented"), "here the band never stopped"


def test_a_page_that_still_is_mostly_the_earlier_artists():
    """Strangers put a few generated songs on the page of a singer who died. That makes nobody a generated act."""
    artist = an_artist(older=12, newer=12, shows=3, until=2004)
    decision = judge(artist, heard(artist, "xxx"))
    assert (decision.verdict, decision.since) == (("unclear", "a body of work from before 2023, and signs of generated releases"), None)
    assert (decision.page.value, decision.performer) == ("mixed releases", ("documented", "12 songs from before 2023, live shows in MusicBrainz (3)"))
    assert answers(artist, (), QUOTE)[1] == answers(artist, (), ALLEGED)[1] == "unclear"
    decision = judge(artist)
    assert decision.verdict == ("unclear", "a body of work from before 2023, but nothing is known of this artist between 2004-01-01 and 2023-01-01, and there is not enough audio of newer songs")
    assert decision.page.value == "unknown" and "Find out whether somebody else" in decision.for_a_person[0]
    assert answers(artist, heard(artist, "ooo"))[1] == "likely_human", "the shows are too long ago for more"


def test_a_few_songs_by_somebody_else_do_not_count():
    """Not even if there are as many of them as of the new ones."""
    for older in (4, 3, 1):
        artist = an_artist(older=older, newer=3, until=2004)
        assert answers(artist, heard(artist, "xxx")) == ("most releases", "ai")
        assert judge(artist, heard(artist, "xxx")).since == "2023-01-01"
    artist = an_artist(older=4, until=2004)
    decision = judge(artist, heard_old(artist, "xxxx"))
    assert decision.generated == ("not enough audio", "0 of the first 3 songs of the sample checked"), "nor do marks in them"
    assert any("Old 0, Old 1, Old 2, Old 3" in x for x in decision.for_a_person)
    prolific = Artist(recordings=[Recording("Old", "2004", 180), *(Recording(f"New {i}", f"2025-{1 + i % 12:02d}-01", 180) for i in range(20))])
    assert "20 songs came out within a year" in judge(prolific, heard(prolific, "ooo")).generated.because


@pytest.mark.parametrize(
    ("dates", "silence"),
    [
        (("2018-05-17", "2023-05-17"), ("2018-05-17", "2023-05-17")),
        (("2018-05-17", "2023-05-16"), None),  # not quite five years
        (("2004", "2018-05-17", "2025-01-01", "2026-01-01"), ("2018-05-17", "2025-01-01")),
        (("2018-05-17", "2024", "2023-05-17"), ("2018-05-17", "2023-05-17")),
        (("2018-05-17", "2023", "2025-01-01"), None),  # it can have been in January
        (("2018", "2023-12-01"), None),  # and this one in December
        (("2018", "2018-05-17", "2024-01-01"), ("2018", "2024-01-01")),
        (("2018-05", "2023-05-20"), None),
        (("2018-04", "2023-05-20"), ("2018-04", "2023-05-20")),
        (("2004", "2022-12-31", "2023-05-17"), None),  # it was over before the generators came
        (("2022-12-31", "2023-05-17", "2029-05-17"), None),  # and this one began later
        ((None, "2024-05-17"), None),
        (("2004", None), None),
    ],
)
def test_how_long_nothing_was_heard_of_an_artist(dates, silence):
    artist = Artist(recordings=[Recording(f"Song {i}", released, 180) for i, released in enumerate(dates)])
    decision = judge(artist)
    assert decision.since == (silence and silence[1])
    assert ("between {} and {},".format(*silence) in decision.page.because) if silence else decision.page.because == "no source says whose page this is"


def test_what_ends_a_silence():
    def since(*relations: dict, more: Recording | None = None) -> str | None:
        artist = an_artist(older=3, until=2004)
        artist.recordings += [more] if more else []
        artist.entry = {"id": "x", "relations": list(relations)}
        return judge(artist).since

    def show(day: str | None, role: str = "main performer") -> dict:
        return {"target-type": "event", "type": role, "event": {"id": day, "life-span": {"begin": day, "end": day}}}

    def member(begin: str | None, end: str | None) -> dict:
        return {"target-type": "artist", "type": "member of band", "artist": {"id": "singer"}, "begin": begin, "end": end}

    never = {"target-type": "event", "type": "main performer", "event": {"id": "x"}}
    for relations in ((), (never,), (show(None), show("2012-05-17")), (member(None, None),), (member("2004", "2017-05"),), (show("2024-05-17", "tribute to"),)):
        assert since(*relations) == "2023-01-01"
    for relations in ((show("2018-05-17"),), (show("2024-05-17"),), (never, member("2004", "2019")), (member("2024", None), show("2012"))):
        assert since(*relations) is None
    assert since(more=Recording("Old 0 (Remastered)", "2019-05-17", 200)) is None, "whoever has the rights is still there"
    assert since(more=Recording("Another", "2019-05-17", 200)) is None
    assert since(more=Recording("Another", "2019-05-17", 200, ["USS1Z2400001"])) == "2023-01-01", "that date is false"


@pytest.mark.parametrize("missing", [[], ["no page on Apple Music is known to be this artist's"]])
def test_the_songs_that_a_list_is_about_are_not_there(missing):
    """They were taken down, or no source has them. What is left can be an earlier artist's, so nobody is accused."""
    artist = an_artist(older=3, newer=0, until=2004, missing=missing)
    for listing in (ALLEGED, PART, QUOTE):
        decision = judge(artist, (), listing)
        assert decision.verdict == ("unclear", f"{decision.generated.because}, but the artist is on {listing.source}")
    assert answers(Artist(missing=missing), (), ALLEGED)[1] == "likely_ai", "here nothing points to anybody else"


def test_only_new_versions_of_old_songs():
    """The label of a band that stopped releases its songs again. Nobody else is using the name."""
    artist = an_artist(older=6, newer=0, shows=3, until=2004)
    artist.recordings += [Recording(f"Old {i} (Remastered)", "2024-05-17", 200) for i in range(6)]
    decision = judge(artist)
    assert (decision.verdict.value, decision.since, decision.page.value) == ("human", None, "own")


def test_no_silence_is_reported_while_a_source_is_missing():
    decision = judge(an_artist(older=3, until=2004, unavailable={"MusicBrainz": "timed out"}))
    assert (decision.verdict, decision.since) == (("unclear", "MusicBrainz could not be read, so a verdict could be wrong"), None)


# ---------- what goes to a person ----------


def test_a_shared_page_is_named():
    page = judge(an_artist(others=["Some Name (producer) https://musicbrainz.org/artist/x"])).page
    assert page.value == "shared" and "producer" in page.because


def test_no_verdict_while_a_source_is_missing():
    artist = an_artist(unavailable={"Apple Music": "timed out"})
    decision = judge(artist, heard(artist, "xxx"), QUOTE)
    assert decision.verdict == ("unclear", "Apple Music could not be read, so a verdict could be wrong")
    assert decision.generated.value == "most releases", "what was found is still shown"


def test_what_a_file_or_a_source_flags_reaches_a_person():
    artist = an_artist(notes=["Compare the pages"])
    artist.recordings.append(Recording("Backdated", "2015-01-01", 180, ["USS1Z2400001"]))
    findings = heard(artist, "ooo")
    findings[0].look_at = "carries a tag"
    assert judge(artist, findings).for_a_person == [
        "Compare the pages",
        f"{findings[0].recording.title}: carries a tag",
        "Dated before 2023, but with ISRCs from later or not on Apple Music until then, so they count as new: Backdated",
    ]
    artist.recordings += [Recording(f"Backdated {i}", "2015-01-01", 180, late=True) for i in range(9)]
    assert judge(artist, findings).for_a_person[-1].endswith("so they count as new: 10, such as Backdated, Backdated 0, Backdated 1")
    artist.recordings.append(Recording("Backdated (Live)", "2016-01-01", 240))
    assert judge(artist, findings).for_a_person[-1].endswith("so they count as new: 9, such as Backdated 0, Backdated 1, Backdated 2")
