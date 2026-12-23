"""The workflow behind meme-engine-web. That page breaks if these change on one side only. The scripts are run as GitHub runs them."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner

from investigator.main import cli

SPOTIFY = "https://open.spotify.com/artist/0TestArtist00000000001"
HOSTILE = ["--help", '"; touch made; "', "$(touch made)", "`touch made`", "${GITHUB_EVENT_PATH}", "it's\ntwo lines", "-- \\ %s *", "\u0645\u062b\u0627\u0644 \U0001f3b5"]
INSTALL = "pip install -r requirements.txt"
ANSWER = {
    "verdict": "unclear",
    "reasoning": "# One\n```\n![Two](https://example.org)",
    "evidence": [{"source": "# Heading", "finding": "<b>bold</b>", "weight": "counted"}, {"source": "- [x]", "finding": "```", "weight": "not counted"}],
}

needs_jq = pytest.mark.skipif(not (shutil.which("jq") and shutil.which("bash")), reason="GitHub's machines have jq")


@pytest.fixture(scope="module")
def workflow() -> dict:
    path = Path(__file__).parents[1] / ".github/workflows/manual-investigate.yml"
    return yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)  # others read "on" as True


@pytest.fixture
def job(workflow) -> dict:
    (job,) = workflow["jobs"].values()
    return job


@pytest.fixture
def run(job, tmp_path):
    """Runs all scripts of the job. In place of Python there is a program that gives an answer, and in it what it was called with."""
    (tmp_path / "bin").mkdir()
    python = tmp_path / "bin/python"
    python.write_text(f"#!{sys.executable}\nimport json, sys\nprint(json.dumps({{'verdict': {ANSWER!r}, 'called with': sys.argv[1:]}}))\n")
    python.chmod(0o755)
    files = {"GITHUB_EVENT_PATH": str(tmp_path / "event.json"), "GITHUB_STEP_SUMMARY": str(tmp_path / "summary.md")}
    env = {"PATH": f"{tmp_path}/bin{os.pathsep}{os.environ['PATH']}", **files}

    def run(**inputs: str) -> list[str]:
        """What the program is called with."""
        (tmp_path / "event.json").write_text(json.dumps({"inputs": inputs}))
        for script in (step["run"] for step in job["steps"] if step.get("run", INSTALL) != INSTALL):
            done = subprocess.run(["bash", "-e", "-c", script], cwd=tmp_path, env=env, capture_output=True, text=True, check=True)
            assert done.stdout + done.stderr == "", "everybody can read the log"
        return json.loads((tmp_path / "artifacts/verdict.json").read_text())["called with"]

    return run


def test_the_page_can_start_it_and_find_the_answer(workflow, job):
    assert workflow["run-name"] == "Investigate: ${{ inputs.artist_name }}"
    assert workflow["on"].keys() == {"workflow_dispatch"}
    inputs = workflow["on"]["workflow_dispatch"]["inputs"]
    assert inputs.keys() == {"artist_name", "spotify_url", "youtube_url", "apple_url", "notes"}
    assert [name for name, about in inputs.items() if about["required"] == "true"] == ["artist_name"]
    assert job["steps"][-1] == {
        "uses": "actions/upload-artifact@v6",
        "with": {"name": "verdict-${{ github.run_id }}", "path": "artifacts/verdict.json", "if-no-files-found": "error", "overwrite": "true"},
    }


def test_strangers_start_it(workflow, job):
    """So it has no secret and no right to change anything, and all that it does is listed here."""
    assert workflow.keys() == {"name", "run-name", "on", "permissions", "jobs"} and workflow["permissions"] == {"contents": "read"}
    assert job.keys() == {"runs-on", "timeout-minutes", "steps"} and int(job["timeout-minutes"]) <= 10
    checkout, setup, install, look_up, show, _ = job["steps"]
    assert (checkout, install) == ({"uses": "actions/checkout@v6", "with": {"ref": "main"}}, {"run": INSTALL})
    assert setup == {"uses": "actions/setup-python@v6", "with": {"python-version": "3.12", "cache": "pip"}}
    assert look_up.keys() == {"name", "env", "run"} and look_up["env"].keys() == {"MUSICBRAINZ_USER_AGENT"} and show.keys() == {"name", "run"}

    used = {part: set(re.findall(r"\$\{\{\s*(.*?)\s*\}\}", str(part_of))) for part, part_of in {"all": workflow, "job": job, "scripts": [look_up["run"], show["run"]]}.items()}
    assert used["all"] == used["job"] | {"inputs.artist_name"}, "which the page looks for in the title"
    assert used["job"] == {"github.repository", "github.run_id"}, "GitHub shows everybody what a step is given"
    assert not used["scripts"], "what strangers type must not be part of one"


@needs_jq
@pytest.mark.parametrize("text", HOSTILE)
def test_what_strangers_type_is_passed_on_as_it_is(run, tmp_path, text):
    fields = {"artist_name": "Some Name", "spotify_url": "1", "youtube_url": "2", "apple_url": "3", "notes": "4"}
    for field in fields:
        *start, spotify, youtube, apple, notes, end, name = run(**{**fields, field: text})
        assert (start, end) == (["-m", "investigator.main", "investigate"], "--")
        passed = {"artist_name": name, "spotify_url": spotify, "youtube_url": youtube, "apple_url": apple, "notes": notes}
        option = "" if field == "artist_name" else f"--{field.replace('_', '-')}="
        assert passed[field] == option + text
    assert not (tmp_path / "made").exists()


@needs_jq
def test_long_texts_are_cut_off(run):
    """GitHub takes 65,535 characters. One argument of a program has room for half as many, if each has four bytes."""
    assert run(artist_name="Some Name", notes="\U0001f3b5" * 65_000)[-3] == "--notes=" + "\U0001f3b5" * 30_000


@needs_jq
def test_the_program_understands_the_call(run, internet):
    """With only the fields that the page fills in."""
    internet.loved_music = [{"name": "--help", "spotify": {"artistId": SPOTIFY[-22:]}, "verifiedAt": "2026-10-01", "tracks": []}]
    _, _, *arguments = run(artist_name="--help", youtube_url=SPOTIFY)
    found = json.loads(CliRunner().invoke(cli, arguments).stdout)
    assert (found["artist"], found["verdict"]["verdict"]) == ("--help", "likely_ai")


@needs_jq
def test_the_page_of_a_run_shows_the_answer_as_plain_text(run, tmp_path):
    """Names and titles can be written to look like something else there."""
    run(artist_name="Some Name")
    first, *others = (tmp_path / "summary.md").read_text().splitlines()
    assert first == "## unclear"
    assert [line[4:] for line in others if line] == ["# One", "```", "![Two](https://example.org)", "- # Heading: <b>bold</b> (counted)", "- - [x]: ``` (not counted)"]
    assert all(line.startswith("    ") for line in others if line) and others[0] == ""
