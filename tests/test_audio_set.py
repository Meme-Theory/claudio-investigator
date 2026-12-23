"""Release gates for the audio check (docs/SPEC.md), on the frozen recordings it was not trained on.

Do not lower a gate to get a change through, and do not tune anything on these results.
"""

from __future__ import annotations

import csv

import pytest
from click.testing import CliRunner

pytest.importorskip("av")
pytest.importorskip("scipy")

from investigator import audio
from scripts import audio_set

from .test_audio import noise, write_wav


@pytest.fixture(scope="module")
def results() -> dict[str, dict[str, tuple[int, int]]]:
    """{table: {row: (recordings with a fingerprint, recordings)}}"""
    d = audio_set.load("test")
    tables = audio_set.results(d, *audio_set.scores(d))
    return {title: {name: (found, n) for name, found, n in rows} for title, rows in tables.items()}


# ---------- gates ----------


def test_every_generator_is_found(results):
    rows = results["Generated, by generator"]
    assert rows.keys() - {"all"} == set(audio.model()["classes"]) - {"human"}
    assert not {k: r for k, r in rows.items() if r[1] < 40}, "too few recordings to judge"
    assert not {k: r for k, r in rows.items() if r[0] / r[1] < 0.85}


def test_human_recordings_are_left_alone_in_every_genre(results):
    rows = results["Human, by genre"]
    assert set(rows) == {"electronic", "hiphop", "other", "pop", "rock", "all"}
    assert not {k: r for k, r in rows.items() if r[1] < 100}, "too few recordings to judge"
    assert not {k: r for k, r in rows.items() if r[0] / r[1] >= 0.01}


def test_no_human_artist_is_labelled_most(results):
    labelled, artists = results["Human artists with three or more recordings"]["found in more than half"]
    assert artists >= 40, "too few artists to judge"
    assert labelled == 0


# ---------- the frozen set itself ----------


def test_nobody_is_in_both_halves():
    train, test = audio_set.load("train"), audio_set.load("test")
    assert not set(train.column("group")) & set(test.column("group"))
    assert not set(train.column("sha256")) & set(test.column("sha256"))


def test_tables_and_measurements_agree():
    d = audio_set.load()
    assert len(d.rows) == len(d.x)
    assert all(r["half"] == audio_set.half(r["group"]) for r in d.rows)
    assert (d.column("label")[d.equipment_of] == "human").all()
    assert (d.column("half")[d.equipment_of] == "train").all()


# ---------- adding to it ----------


def test_adding_a_source(tmp_path, monkeypatch):
    """Copies of a recording, and files the check refuses, are left out. The rest reads back."""
    monkeypatch.setattr(audio_set, "SET", tmp_path / "set")
    files = {"song": noise(20), "other": noise(20), "short": noise(5)}
    paths = {name: write_wav(tmp_path / f"{name}.wav", samples) for name, samples in files.items()}
    paths["copy"] = paths["song"]
    listing = tmp_path / "listing.csv"
    with listing.open("w", newline="") as f:
        table = csv.DictWriter(f, ["path", "id", "group", "label", "version", "genre", "date", "licence"])
        table.writeheader()
        for name in ("song", "other", "short", "copy"):
            table.writerow({"path": paths[name], "id": name, "group": name, "label": "human", "genre": "rock"})

    run = CliRunner().invoke(audio_set.cli, ["add", str(listing), "new", "--workers", "1"], catch_exceptions=False)
    assert "left out: short: shorter than 15 seconds" in run.output
    assert "left out: copy: already in the set" in run.output

    d = audio_set.load()
    assert [(r["id"], r["source"], r["seconds"], r["edit"]) for r in d.rows] == [("song", "new", "20", ""), ("other", "new", "20", "")]
    assert d.x.shape == (2, audio.WIDTH) and d.x.any()
