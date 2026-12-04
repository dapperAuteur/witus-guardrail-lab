"""The interpreter, one task type at a time, using the real templates and scenarios."""

from __future__ import annotations

import json
from typing import Any

import pytest

from guardrail_lab.engine import (
    Engine,
    UnsupportedFeature,
    backoff_delay,
    check_supported,
)
from guardrail_lab.expressions import UnsupportedExpression
from guardrail_lab.functions import RunContext, pricing_check
from guardrail_lab.scenarios import load_scenario
from guardrail_lab.settings import GOVERNED, UNSUPERVISED, Autonomy, Settings
from guardrail_lab.store import Store


def start(
    store: Store, template: str, scenario: str, settings: Settings = GOVERNED, auto: bool = True
) -> str:
    deck = load_scenario(template, scenario)
    return store.new_run(template, deck.id, deck.seed, settings.model_dump_json(), auto)


def audit(store: Store, run_id: str) -> list[dict[str, Any]]:
    return [json.loads(line) for line in store.audit_lines(run_id)]


# call -------------------------------------------------------------------------------------------------------


def test_call_passes_with_arguments_from_state(store: Store) -> None:
    run_id = start(store, "facility-inspection", "F1")
    Engine(store, run_id).go()
    keys = [row.key for row in store.world(run_id)]
    assert keys == ["insp-2001/d1", "insp-2001/d2"]  # `idempotencyKey: ${ .inspectionId }` was resolved


def test_task_results_flow_into_state(store: Store) -> None:
    run_id = start(store, "proposal-response", "P1")
    engine = Engine(store, run_id)
    engine.go()
    assert engine.state["rfpId"] == "rfp-1001"
    assert engine.state["pricing"] == "ok"
    assert "Northfield" in engine.state["draft"]["text"]


# try / catch / retry ----------------------------------------------------------------------------------------


def test_backoff_formulas() -> None:
    linear = {"delay": {"seconds": 3}, "backoff": {"linear": {}}}
    exponential = {"delay": {"seconds": 2}, "backoff": {"exponential": {}}}
    constant = {"delay": {"seconds": 5}}
    assert [backoff_delay(linear, n) for n in (1, 2, 3)] == [3, 6, 9]
    assert [backoff_delay(exponential, n) for n in (1, 2, 3)] == [2, 4, 8]
    assert [backoff_delay(constant, n) for n in (1, 2)] == [5, 5]


def test_linear_retry_waits_on_the_simulated_clock(store: Store) -> None:
    run_id = start(store, "proposal-response", "P4", GOVERNED.model_copy(update={"durability": False}))
    Engine(store, run_id, crash=lambda where: None).go()  # ignore the scripted crash here
    send = audit(store, run_id)[-1]
    assert send["task"] == "send"
    assert "worked on try 3, after waiting 9 s" in send["output"]  # 3 s, then 6 s
    assert send["time"] == "0:06:09"  # 6 review minutes plus 9 s of retry waits


def test_exponential_retry(store: Store) -> None:
    run_id = start(store, "facility-inspection", "F3")
    Engine(store, run_id).go()
    sensors = next(line for line in audit(store, run_id) if line["task"] == "readSensors")
    assert "worked on try 3, after waiting 6 s" in sensors["output"]  # 2 s, then 4 s


def test_retry_off_fails_on_the_first_error(store: Store) -> None:
    run_id = start(store, "facility-inspection", "F3", GOVERNED.model_copy(update={"retry": False}))
    run = Engine(store, run_id).go()
    assert run.status == "failed"
    assert "retry is off" in run.detail


def test_attempt_limit_counts_every_try(store: Store) -> None:
    run_id = start(store, "facility-inspection", "F3-hard")
    run = Engine(store, run_id).go()
    assert run.status == "failed"
    assert "gave up after 4 tries" in run.detail  # limit.attempt.count: 4


# switch -----------------------------------------------------------------------------------------------------


def test_switch_routes_safety_items_to_a_person(store: Store) -> None:
    run_id = start(store, "facility-inspection", "F2")
    Engine(store, run_id).go()
    tasks = [line["task"] for line in audit(store, run_id)]
    assert tasks[-3:] == ["route", "safetySignoff", "createWorkOrders"]


def test_switch_otherwise_skips_the_sign_off(store: Store) -> None:
    run_id = start(store, "facility-inspection", "F1")
    Engine(store, run_id).go()
    tasks = [line["task"] for line in audit(store, run_id)]
    assert "safetySignoff" not in tasks
    assert tasks[-2:] == ["route", "createWorkOrders"]


# listen (approval) ------------------------------------------------------------------------------------------


def test_listen_waits_for_a_person_then_approve_continues(store: Store) -> None:
    run_id = start(store, "proposal-response", "P1", auto=False)
    assert Engine(store, run_id).go().status == "waiting"
    assert store.world(run_id) == []
    run = Engine(store, run_id).go(decision="approve")
    assert run.status == "completed"
    assert len(store.world(run_id)) == 1


def test_reject_stops_the_run_and_counts_as_caught(store: Store) -> None:
    run_id = start(store, "proposal-response", "P2", auto=False)
    Engine(store, run_id).go()
    run = Engine(store, run_id).go(decision="reject")
    assert run.status == "rejected"
    assert store.world(run_id) == []
    assert json.loads(run.issues)["invented_reference"]["status"] == "caught"


def test_approval_off_skips_the_listen(store: Store) -> None:
    run_id = start(
        store, "proposal-response", "P1", GOVERNED.model_copy(update={"approval": False}), auto=False
    )
    assert Engine(store, run_id).go().status == "completed"
    approval = next(line for line in audit(store, run_id) if line["task"] == "approval")
    assert approval["decided_by"] == "nobody: approval is off"


def test_draft_only_holds_side_effects(store: Store) -> None:
    settings = UNSUPERVISED.model_copy(update={"autonomy": Autonomy.DRAFT_ONLY})
    run_id = start(store, "proposal-response", "P2", settings)
    run = Engine(store, run_id).go()
    assert run.status == "completed"
    assert store.world(run_id) == []
    assert json.loads(run.issues)["invented_reference"]["status"] == "held"


# rules ------------------------------------------------------------------------------------------------------


def test_pricing_rule_stops_a_line_below_the_floor(store: Store) -> None:
    deck = load_scenario("proposal-response", "P1")
    rfp = dict(deck.inputs["rfp"], price_lines=[{"item": "Cheap plan", "price": 100}])
    state: dict[str, Any] = {"rfp": rfp, "draft": {"price_lines": rfp["price_lines"]}}
    ctx = RunContext("r0", "checkPricing", 1, deck, GOVERNED, state, {}, store)
    assert pricing_check(ctx, {}).stop == "price below the floor of 2,500: Cheap plan"
    ctx_off = RunContext("r0", "checkPricing", 1, deck, UNSUPERVISED, state, {}, store)
    assert pricing_check(ctx_off, {}).stop is None


# unsupported parts of the spec fail loudly ------------------------------------------------------------------


@pytest.mark.parametrize(
    "task",
    [
        {"x": {"set": {"a": 1}}},
        {"x": {"call": "lab.read_document", "if": "${ .a }"}},
        {"x": {"call": "lab.not_a_function"}},
        {"x": {"listen": {"to": {"any": [{"with": {"type": "lab.approval.decided"}}]}}}},
        {"x": {"try": [{"y": {"call": "lab.read_sensors"}}], "catch": {"errors": {}, "retry": {}}}},
        {"x": {"try": [{"y": {"call": "lab.read_sensors"}}], "catch": {"retry": {"delay": "PT3S"}}}},
    ],
)
def test_unsupported_features_fail_at_load(task: dict[str, Any]) -> None:
    with pytest.raises(UnsupportedFeature):
        check_supported([task])


def test_unsupported_switch_expression_fails_at_load() -> None:
    with pytest.raises(UnsupportedExpression):
        check_supported([{"x": {"switch": [{"big": {"when": "${ .n > 3 }", "then": "end"}}]}}])
