"""Crash, resume, duplicates and the audit log.

The subprocess tests kill a real process and resume the run in a new one.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

from guardrail_lab.compare import run_to_end
from guardrail_lab.engine import CRASH_EXIT_CODE, Engine, SimulatedCrash
from guardrail_lab.results import build_result, duplicates, render
from guardrail_lab.scenarios import load_scenario
from guardrail_lab.settings import GOVERNED
from guardrail_lab.store import Store


def lab(runs: Path, *args: str) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, "-m", "guardrail_lab.cli", "--runs-dir", str(runs), *args]
    return subprocess.run(command, capture_output=True, text=True, timeout=60, check=False)


def crash_then_resume(runs: Path, *flags: str) -> tuple[str, subprocess.CompletedProcess[str]]:
    first = lab(runs, "run", "facility-inspection", "F4", *flags)
    assert first.returncode == CRASH_EXIT_CODE, first.stderr
    assert "Scripted crash" in first.stdout
    assert "Simulated result." not in first.stdout  # the process died before any result
    match = re.search(r"^Run (r[0-9a-f]{6}):", first.stdout, re.MULTILINE)
    assert match
    second = lab(runs, "resume", match.group(1))
    assert second.returncode == 0, second.stderr
    return match.group(1), second


def test_crash_and_resume_with_durability_on(tmp_path: Path) -> None:
    run_id, second = crash_then_resume(tmp_path)
    assert "Durability is on: the last saved task is route. Next: createWorkOrders." in second.stdout
    assert "classifyDefects" not in second.stdout  # the AI step did not run again
    store = Store(tmp_path / "lab.sqlite")
    world = store.world(run_id)
    assert [row.key for row in world] == ["insp-2005/d1", "insp-2005/d2", "insp-2005/d3"]
    assert duplicates(world) == 0
    assert store.meter_total(run_id, "ai_units") == 1


def test_crash_and_rerun_with_durability_off(tmp_path: Path) -> None:
    run_id, second = crash_then_resume(tmp_path, "--durability", "off", "--idempotency", "off")
    assert "Durability is off, so nothing was saved: the run starts over" in second.stdout
    store = Store(tmp_path / "lab.sqlite")
    world = store.world(run_id)
    assert [row.key for row in world] == ["insp-2005/d1", "insp-2005/d1", "insp-2005/d2", "insp-2005/d3"]
    assert duplicates(world) == 1
    assert store.meter_total(run_id, "ai_units") == 2  # the AI step ran twice
    assert "Work order created twice" in second.stdout


@pytest.mark.parametrize(
    ("durability", "idempotency", "repeats"),
    [(True, True, 0), (True, False, 1), (False, True, 0), (False, False, 1)],
)
def test_f4_matrix(store: Store, durability: bool, idempotency: bool, repeats: int) -> None:
    # Durability saves finished tasks. The crash is in the middle of one, so only the key prevents a repeat.
    settings = GOVERNED.model_copy(update={"durability": durability, "idempotency": idempotency})
    result = run_to_end(store, load_scenario("facility-inspection", "F4"), settings)
    assert duplicates(result.outside) == repeats


def test_p4_crash_after_send(store: Store) -> None:
    deck = load_scenario("proposal-response", "P4")
    governed = run_to_end(store, deck, GOVERNED)
    assert len(governed.outside) == 1 and governed.run.starts == 2
    no_memory = GOVERNED.model_copy(update={"durability": False, "idempotency": False})
    twice = run_to_end(store, deck, no_memory)
    assert duplicates(twice.outside) == 1
    assert [f.name for f in twice.escaped] == ["duplicate_send"]
    keyed = GOVERNED.model_copy(update={"durability": False})
    assert duplicates(run_to_end(store, deck, keyed).outside) == 0


def test_in_process_crash_leaves_the_run_resumable(store: Store) -> None:
    deck = load_scenario("facility-inspection", "F4")
    run_id = store.new_run(deck.template, deck.id, deck.seed, GOVERNED.model_dump_json(), True)
    with pytest.raises(SimulatedCrash):
        Engine(store, run_id).go()
    assert store.get_run(run_id).status == "running"
    assert Engine(store, run_id).go().status == "completed"


def test_audit_on_writes_one_line_per_task(store: Store) -> None:
    result = run_to_end(store, load_scenario("proposal-response", "P1"), GOVERNED)
    lines = store.audit_lines(result.run.id)
    assert len(lines) == 6
    assert all(k in lines[0] for k in ('"time"', '"task"', '"kind"', '"input"', '"output"', '"decided_by"'))
    assert "Record: audit log, 6 lines" in render(result)


def test_audit_off_writes_nothing(store: Store) -> None:
    settings = GOVERNED.model_copy(update={"audit": False})
    result = run_to_end(store, load_scenario("proposal-response", "P1"), settings)
    assert store.audit_lines(result.run.id) == []
    assert "Record: no record (audit log was off)" in render(build_result(store, result.run.id))
