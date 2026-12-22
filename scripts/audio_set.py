"""The frozen recordings behind the audio check: add a source, train the model, report the gates.

    python scripts/audio_set.py add LISTING.csv NAME    # audio files -> analysis/audio/NAME.{csv,npz}
    python scripts/audio_set.py train                   # -> investigator/audio_model.npz
    python scripts/audio_set.py unseen                  # results on generators left out of training
    python scripts/audio_set.py report                  # results on the half the model never saw

The repo holds measurements, never audio, so training and testing need no downloads. LISTING.csv has
one row per recording with the columns of FIELDS that are not computed here, plus `path`:

    group   the same for recordings by one artist, user or prompt; decides the half, so that nobody
            is in both
    label   "human", or the generator
    edit    what was done to the recording before measuring it; empty for nothing

Needs the `audio` and `analysis` extras.
"""

from __future__ import annotations

import csv
import hashlib
import os
from collections import Counter
from dataclasses import dataclass
from multiprocessing import get_context
from pathlib import Path

import click
import numpy as np

from investigator import audio

SET = Path(__file__).resolve().parent.parent / "analysis" / "audio"
FIELDS = ["id", "sha256", "group", "half", "label", "version", "genre", "edit", "date", "seconds", "licence"]
TEST_SHARE = 45  # percent of groups held out
COPIES = 2  # simulated-equipment copies per human training recording
FULL_WEIGHT = 40  # training recordings a generator's version needs to count as much as any other
SPLITS = 3  # rounds of cross-validation behind the bars, which rest on a handful of high scores

# Share of human training recordings that may score above each bar
FALSE_ALARMS, SPEED_FALSE_ALARMS = 0.002, 0.001


# ---------- adding a source ----------

GENERATOR_SPACINGS = [
    *(48_000 / n for n in (192, 240, 480, 960, 1_920)),
    *(44_100 / n for n in (64, 256, 512, 1_024, 2_048, 4_096)),
]


def with_equipment(level: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """The spectrum of a human recording as it would look with lines from a device, a codec or held notes.

    Real equipment leaves combs too, at spacings of its own. Training on these copies teaches the
    model that only a generator's spacing counts.
    """
    kind = rng.choice(["finer", "codec", "device", "mains", "stray"], p=[0.3, 0.15, 0.25, 0.05, 0.25])
    if kind == "stray":
        bins = rng.integers(2, len(level) - 2, rng.integers(20, 500))
        height = rng.exponential(rng.uniform(1, 5), len(bins))
    else:
        while True:
            if kind == "finer":  # contains a generator's comb, but has more lines
                spacing = rng.choice([200, 250, 100, 689.0625, 172.265625, 86.1328125]) / rng.integers(2, 12)
            elif kind == "codec":
                block = rng.choice([192, 256, 480, 576, 960, 1_024, 1_152, 1_920, 2_048])
                spacing = rng.choice([22_050, 32_000, 44_100, 48_000]) / block
            elif kind == "device":
                spacing = rng.choice([32_000, 44_100, 48_000, 96_000]) / rng.integers(32, 3_000)
            else:
                spacing = rng.choice([50, 60, 62.5, 100, 120, 500, 1_000])
            if spacing >= 12 and min(abs(spacing / g - 1) for g in GENERATOR_SPACINGS) > 1e-3:
                break
        lines = np.arange(np.ceil(4_010 / spacing), np.floor(16_480 / spacing)) * spacing
        bins = np.round((lines - audio.FREQ[0]) / audio.BIN).astype(int)
        slope = np.interp(audio.FREQ[bins], [4_000, 16_500], rng.uniform(0.1, 1, 2))
        present = rng.random(len(bins)) < rng.uniform(0.4, 1)
        height = rng.uniform(1, 12) * slope * rng.uniform(0.3, 1, len(bins)) * present
    out = level.copy()
    bins = np.clip(bins, 1, len(level) - 2)
    for offset, share in ((0, 1.0), (-1, 0.6), (1, 0.6)):
        np.maximum.at(out, bins + offset, level[bins + offset] + height * share)
    return out


def half(group: str) -> str:
    digest = hashlib.sha1(("split-1" + group).encode()).hexdigest()
    return "test" if int(digest[:8], 16) % 100 < TEST_SHARE else "train"


def measure(row: dict) -> tuple[dict, dict[str, list[np.ndarray]] | str]:
    try:
        samples, seconds = audio.load(row["path"])
        level = audio.spectrum(samples)
    except audio.AudioError as e:
        return row, str(e)
    row["sha256"] = hashlib.sha256(Path(row["path"]).read_bytes()).hexdigest()[:16]
    row["half"] = half(row["group"])
    row["seconds"] = f"{seconds:.0f}"
    row.setdefault("edit", "")
    human = row["label"] == "human"
    found: dict[str, list[np.ndarray]] = {"x": [audio.features(level)], "speed": [], "equipment": []}
    if human or row["edit"]:
        found["speed"] = [audio.features(audio.at_speed(level, s)) for s in audio.speeds(level)]
    if human and row["half"] == "train":
        rng = np.random.default_rng(int(row["sha256"][:12], 16))
        found["equipment"] = [audio.features(with_equipment(level, rng)) for _ in range(COPIES)]
    return row, found


# ---------- reading it back ----------


@dataclass
class Recordings:
    rows: list[dict]
    x: np.ndarray  # features, one row per recording
    speed_x: np.ndarray  # human and edited recordings at every speed the check would try
    speed_of: np.ndarray  # which recording each of those belongs to
    equipment_x: np.ndarray  # human training recordings with simulated equipment
    equipment_of: np.ndarray

    def column(self, name: str) -> np.ndarray:
        return np.array([r[name] for r in self.rows])

    def best_speed_score(self, scores: np.ndarray) -> np.ndarray:
        """Per recording, the highest of its scores at other speeds."""
        best = np.full(len(self.rows), -np.inf)
        np.maximum.at(best, self.speed_of, scores)
        return best


def load(which: str | None = None) -> Recordings:
    """The frozen set, or one half of it."""
    rows: list[dict] = []
    parts: dict[str, list[np.ndarray]] = {k: [] for k in ("x", "speed", "speed_of", "equipment", "equipment_of")}
    for table in sorted(SET.glob("*.csv")):
        with table.open(newline="") as f, np.load(table.with_suffix(".npz")) as z:
            new = list(csv.DictReader(f))
            for name in parts:
                parts[name].append(z[name] + len(rows) if name.endswith("_of") else z[name])
        rows += [{**r, "source": table.stem} for r in new]
    x, speed, speed_of, equipment, equipment_of = (np.concatenate(v) for v in parts.values())
    keep = np.array([which in (None, r["half"]) for r in rows])
    position = np.cumsum(keep) - 1
    s, e = keep[speed_of], keep[equipment_of]
    return Recordings(
        [r for r, k in zip(rows, keep, strict=True) if k],
        x[keep], speed[s], position[speed_of[s]], equipment[e], position[equipment_of[e]],
    )  # fmt: skip


# ---------- training ----------


def weights(label: np.ndarray, version: np.ndarray, equipment: np.ndarray) -> np.ndarray:
    """Half the weight on human recordings, half of that on their copies with simulated equipment.
    The other half is shared equally by every version of every generator, less for versions with few recordings."""
    kind = np.array([f"{a} {b} {c}" if a != "human" else f"{a} {c}" for a, b, c in zip(label, version, equipment, strict=True)])
    size = Counter(kind)
    versions = len({k for k in size if not k.startswith("human")})
    share = np.array([0.25 if a == "human" else 0.5 / versions for a in label])
    return share / np.array([max(size[k], FULL_WEIGHT) for k in kind]) * len(label)


def fit(d: Recordings, use: np.ndarray):
    """One class per generator plus "human", on the recordings where `use` is true."""
    from sklearn.linear_model import LogisticRegression

    copies = use[d.equipment_of]
    label, version = d.column("label"), d.column("version")
    of = np.concatenate([np.flatnonzero(use), d.equipment_of[copies]])
    x = audio.inputs(np.concatenate([d.x[use], d.equipment_x[copies]]))
    w = weights(label[of], version[of], np.arange(len(of)) >= use.sum())
    m = LogisticRegression(alpha=3, max_iter=3_000, tol=1e-3).fit(x, label[of], sample_weight=w)
    return {"classes": m.classes_.astype(str), "coef": m.coef_.astype(np.float32), "intercept": m.intercept_.astype(np.float32)}


def held_out_scores(d: Recordings, split: int) -> tuple[np.ndarray, np.ndarray]:
    """Scores from models that saw nobody of the same group: as recorded, and best at another speed."""
    from sklearn.model_selection import StratifiedGroupKFold

    direct, speed = np.zeros(len(d.x)), np.zeros(len(d.speed_x))
    folds = StratifiedGroupKFold(5, shuffle=True, random_state=split)
    for _, out in folds.split(d.x, d.column("label"), d.column("group")):
        held = np.zeros(len(d.x), bool)
        held[out] = True
        model = fit(d, ~held)
        direct[held] = audio.score(d.x[held], model)[0]
        speed[held[d.speed_of]] = audio.score(d.speed_x[held[d.speed_of]], model)[0]
    return direct, d.best_speed_score(speed)


# ---------- results ----------


def scores(d: Recordings) -> tuple[np.ndarray, np.ndarray]:
    """The model's scores for each recording: as recorded, and best at another speed."""
    return audio.score(d.x)[0], d.best_speed_score(audio.score(d.speed_x)[0])


def results(d: Recordings, direct: np.ndarray, speed: np.ndarray) -> dict[str, list[tuple[str, int, int]]]:
    """How often a fingerprint is found, given both scores: {table: [(row, found, recordings), ...]}.

    Unedited generated recordings are scored as they are, without the search for a changed speed.
    """
    found = (direct > audio.model()["bar"]) | (speed > audio.model()["speed_bar"])
    label, edit, group = d.column("label"), d.column("edit"), d.column("group")
    human, plain = label == "human", edit == ""

    def count(rows: np.ndarray, name: np.ndarray) -> list[tuple[str, int, int]]:
        named = [(str(k), rows & (name == k)) for k in sorted(set(name[rows]))]
        return [(k, int(found[here].sum()), int(here.sum())) for k, here in [*named, ("all", rows)]]

    several = [g for g, n in Counter(group[human & plain]).items() if n >= 3]
    artists = [found[human & plain & (group == g)] for g in several]
    return {
        "Generated, by generator": count(~human & plain, label),
        "Generated, by version": count(~human & plain, np.char.add(np.char.add(label, " "), d.column("version"))),
        "Generated, then edited": count(~human & ~plain, edit),
        "Human, by genre": count(human & plain, d.column("genre")),
        "Human, then edited": count(human & ~plain, edit),
        "Human artists with three or more recordings": [
            ("found in more than half", sum(bool(a.mean() > 0.5) for a in artists), len(artists)),
            ("found in two or more", sum(bool(a.sum() >= 2) for a in artists), len(artists)),
        ],
    }


def show(tables: dict[str, list[tuple[str, int, int]]]) -> None:
    for title, rows in tables.items():
        if any(n for *_, n in rows):
            click.echo(f"\n{title}")
            for name, found, n in rows:
                click.echo(f"  {name:34s} {found:5d} of {n:5d}  {100 * found / n:5.1f}%")


# ---------- command line ----------


@click.group()
def cli() -> None:
    """The frozen recordings behind the audio check."""


@cli.command()
@click.argument("listing", type=click.Path(exists=True, path_type=Path))
@click.argument("name")
@click.option("--workers", default=os.cpu_count(), show_default=True)
def add(listing: Path, name: str, workers: int) -> None:
    """Measure the recordings in LISTING and store them as source NAME."""
    with listing.open(newline="") as f:
        todo = list(csv.DictReader(f))
    known = {r["sha256"] for t in SET.glob("*.csv") if t.stem != name for r in csv.DictReader(t.open(newline=""))}
    rows: list[dict] = []
    out: dict[str, list] = {k: [] for k in ("x", "speed", "speed_of", "equipment", "equipment_of")}
    with get_context("spawn").Pool(workers) as pool:  # forking after numpy has started its threads can hang
        for row, found in pool.imap(measure, todo, chunksize=4):
            if isinstance(found, str) or row["sha256"] in known:
                click.echo(f"left out: {row['id']}: {found if isinstance(found, str) else 'already in the set'}")
                continue
            known.add(row["sha256"])
            for kind, vectors in found.items():
                out[kind] += vectors
                if kind != "x":
                    out[f"{kind}_of"] += [len(rows)] * len(vectors)
            rows.append({f: row[f] for f in FIELDS})
    SET.mkdir(parents=True, exist_ok=True)
    with (SET / f"{name}.csv").open("w", newline="") as f:
        table = csv.DictWriter(f, FIELDS, lineterminator="\n")
        table.writeheader()
        table.writerows(rows)
    np.savez_compressed(
        SET / f"{name}.npz",
        **{k: np.array(v, np.int32 if k.endswith("_of") else np.int8).reshape((-1,) if k.endswith("_of") else (-1, audio.WIDTH)) for k, v in out.items()},
    )
    click.echo(f"{name}: {len(rows)} recordings, {Counter(r['half'] for r in rows)}")


@cli.command()
def train() -> None:
    """Fit the model on the training half, set both bars there, and print results for one round of cross-validation."""
    d = load("train")
    human = d.column("label") == "human"
    direct, speed = (np.stack(s) for s in zip(*(held_out_scores(d, k) for k in range(SPLITS)), strict=True))
    model = fit(d, np.ones(len(d.x), bool))
    model["bar"] = np.quantile(direct[:, human], 1 - FALSE_ALARMS, method="higher")
    model["speed_bar"] = np.quantile(speed[:, human], 1 - SPEED_FALSE_ALARMS, method="higher")
    np.savez_compressed(audio.MODEL_PATH, **model)
    audio.model.cache_clear()
    click.echo(f"{human.sum()} human and {(~human).sum()} generated recordings; bars {model['bar']:.2f} and {model['speed_bar']:.2f}")
    show(results(d, direct[0], speed[0]))


@cli.command()
def unseen() -> None:
    """How often the check finds a generator, or a version, that was left out of training (training half)."""
    d = load("train")
    label, version = d.column("label"), d.column("version")
    versions = np.char.add(np.char.add(label, " "), version)
    for title, name in (("Generator left out", label), ("Version left out", versions)):
        click.echo(f"\n{title}")
        for left_out in sorted(set(name[label != "human"])):
            rows = name == left_out
            others = (label == label[rows][0]) & ~rows
            if name is label or (rows.sum() >= 20 and others.any() and version[rows][0] != "unknown"):
                found = audio.score(d.x[rows], fit(d, ~rows))[0] > audio.model()["bar"]
                click.echo(f"  {left_out:34s} {found.sum():5d} of {len(found):5d}  {100 * found.mean():5.1f}%")


@cli.command()
def report() -> None:
    """Results on the test half."""
    d = load("test")
    show(results(d, *scores(d)))


if __name__ == "__main__":
    cli()
