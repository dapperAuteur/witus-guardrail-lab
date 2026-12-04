"""A template with no effort numbers gets a plain error that says what is missing and where to add it.

Before this, `lab run` printed only `Error: <template-name>` (a bare KeyError from MANUAL_MINUTES or
REVIEW_MINUTES). Each test removes a template's numbers for the length of the test only.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from guardrail_lab import assumptions as a
from guardrail_lab.assumptions import MissingAssumptions, check_numbers, missing_numbers
from guardrail_lab.cli import main
from guardrail_lab.engine import Engine
from guardrail_lab.settings import GOVERNED
from guardrail_lab.spec import template_names
from guardrail_lab.store import Store
from guardrail_lab.web import create_app

TEMPLATE = "proposal-response"


def drop(monkeypatch: pytest.MonkeyPatch, *tables: str) -> None:
    for table in tables:
        monkeypatch.delitem(getattr(a, table), TEMPLATE)


def run_count(runs_dir: Path) -> int:
    with sqlite3.connect(runs_dir / "lab.sqlite") as db:
        count: int = db.execute("select count(*) from runs").fetchone()[0]
    return count


def test_every_template_has_its_numbers_today() -> None:
    assert all(missing_numbers(name) == [] for name in template_names())


def test_run_names_both_missing_numbers_and_both_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    drop(monkeypatch, "MANUAL_MINUTES", "REVIEW_MINUTES")
    assert main(["--runs-dir", str(tmp_path), "run", TEMPLATE, "P1", "--auto-approver"]) == 1
    err = capsys.readouterr().err
    assert err.startswith(f"Error: Template '{TEMPLATE}' has no effort numbers yet")
    assert err.strip() != f"Error: {TEMPLATE}"  # the old bare KeyError
    for word in ("MANUAL_MINUTES", "REVIEW_MINUTES", "src/guardrail_lab/assumptions.py", "ASSUMPTIONS.md"):
        assert word in err
    assert "by hand" in err and "review one item" in err  # what each number means, in plain words
    assert run_count(tmp_path) == 0  # stopped before the run was saved


def test_run_names_only_the_number_that_is_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    drop(monkeypatch, "REVIEW_MINUTES")
    assert main(["--runs-dir", str(tmp_path), "run", TEMPLATE, "P1"]) == 1
    err = capsys.readouterr().err
    assert "Missing: REVIEW_MINUTES" in err and "MANUAL_MINUTES" not in err


def test_compare_gives_the_same_plain_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    drop(monkeypatch, "MANUAL_MINUTES")
    assert main(["--runs-dir", str(tmp_path), "compare", TEMPLATE, "--all"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "Missing: MANUAL_MINUTES" in captured.err and "ASSUMPTIONS.md" in captured.err


def test_a_saved_run_that_loses_its_numbers_fails_plainly(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The engine and the results read the numbers through the same helpers, so even a run saved before the
    # numbers went missing never shows a bare KeyError.
    run_id = store.new_run(TEMPLATE, "P1", 101, GOVERNED.model_dump_json(), True)
    drop(monkeypatch, "REVIEW_MINUTES")
    with pytest.raises(MissingAssumptions, match="REVIEW_MINUTES"):
        Engine(store, run_id).go()


def test_templates_marks_the_template_with_a_short_warning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["--runs-dir", str(tmp_path), "templates"]) == 0
    before = capsys.readouterr().out.splitlines()
    assert not any("WARNING" in line for line in before)

    drop(monkeypatch, "MANUAL_MINUTES", "REVIEW_MINUTES")
    assert main(["--runs-dir", str(tmp_path), "templates"]) == 0
    after = capsys.readouterr().out.splitlines()
    assert len(after) == len(before)
    for old, new in zip(before, after, strict=True):
        if f"] {TEMPLATE}:" in old:
            assert new == (
                old + "  WARNING: cannot run yet, no effort numbers (MANUAL_MINUTES, REVIEW_MINUTES)."
                " Add them to src/guardrail_lab/assumptions.py and ASSUMPTIONS.md."
            )
        else:
            assert new == old  # every other template's line is unchanged


def test_web_run_and_compare_show_the_plain_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    drop(monkeypatch, "MANUAL_MINUTES")
    with TestClient(create_app(tmp_path)) as client:
        for url, target in (("/runs", f"{TEMPLATE}/P1"), ("/compare", f"{TEMPLATE}/*")):
            response = client.post(url, data={"target": target}, follow_redirects=False)
            assert response.status_code == 400
            assert "has no effort numbers yet" in response.text and "ASSUMPTIONS.md" in response.text
    assert run_count(tmp_path) == 0


def test_check_numbers_is_quiet_when_nothing_is_missing() -> None:
    check_numbers(TEMPLATE)
