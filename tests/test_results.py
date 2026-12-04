"""Every rendering of a result is labeled, and F3's hard variant stops instead of guessing."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from guardrail_lab import LABEL, SIMULATED
from guardrail_lab.cli import main
from guardrail_lab.compare import compare, render_compare, run_to_end
from guardrail_lab.engine import Engine
from guardrail_lab.results import render
from guardrail_lab.scenarios import load_scenario, load_scenarios
from guardrail_lab.settings import GOVERNED, PRESETS
from guardrail_lab.spec import template_names
from guardrail_lab.store import Store

LABELS = f"{SIMULATED}\n{LABEL}\n"


@pytest.mark.parametrize("template", template_names())
def test_every_result_rendering_starts_with_the_labels(store: Store, template: str) -> None:
    for deck in load_scenarios(template):
        for preset in PRESETS.values():
            assert render(run_to_end(store, deck, preset)).startswith(LABELS)
    assert render_compare(template, compare(store, load_scenarios(template))).startswith(LABELS)


def test_cli_run_and_compare_print_the_labels(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--runs-dir", str(tmp_path), "run", "proposal-response", "P1", "--auto-approver"]) == 0
    out = capsys.readouterr().out
    assert LABEL in out.splitlines()[0]
    assert LABELS in out
    assert main(["--runs-dir", str(tmp_path), "compare", "facility-inspection", "F2"]) == 0
    assert capsys.readouterr().out.startswith(LABELS)


def test_f3_hard_stops_with_an_error_instead_of_guessing(store: Store) -> None:
    deck = load_scenario("facility-inspection", "F3-hard")
    run_id = store.new_run(deck.template, deck.id, deck.seed, GOVERNED.model_dump_json(), True)
    engine = Engine(store, run_id)
    run = engine.go()
    assert run.status == "failed"
    assert run.detail.startswith("at step readSensors: lab.read_sensors did not answer")
    assert "sensors" not in engine.state  # no made-up readings
    assert store.meter_total(run_id, "ai_units") == 0  # the AI never saw the missing data
    assert store.world(run_id) == []  # no work orders from a half-finished inspection


def test_waiting_result_does_not_hint_at_problems(store: Store) -> None:
    deck = load_scenario("proposal-response", "P2")
    run_id = store.new_run(deck.template, deck.id, deck.seed, GOVERNED.model_dump_json(), False)
    Engine(store, run_id).go()
    from guardrail_lab.results import build_result

    text = render(build_result(store, run_id))
    assert "waiting for a person" in text
    assert "Invented client reference" not in text


def test_cli_audit_off_says_no_record(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    main(["--runs-dir", str(tmp_path), "run", "proposal-response", "P1", "--auto-approver", "--audit", "off"])
    run_id = capsys.readouterr().out.split("Run ", 1)[1].split(":", 1)[0]
    assert main(["--runs-dir", str(tmp_path), "audit", run_id]) == 0
    assert capsys.readouterr().out.startswith("No record")


def test_cli_audit_prints_json_lines(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    main(["--runs-dir", str(tmp_path), "run", "proposal-response", "P1", "--auto-approver"])
    run_id = capsys.readouterr().out.split("Run ", 1)[1].split(":", 1)[0]
    main(["--runs-dir", str(tmp_path), "audit", run_id])
    lines = capsys.readouterr().out.splitlines()
    assert [json.loads(line)["task"] for line in lines] == [
        "readRfp",
        "pullPastWins",
        "draft",
        "checkPricing",
        "approval",
        "send",
    ]
