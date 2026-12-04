"""Template 5, the WitUS support inbox triage flow: the behaviors each scenario is there to show.

The caught/escaped result of every scenario under both presets is checked in test_scenarios.py, with the
other templates. These tests check the details: which rule caught what, what the record shows, and what the
real code's own settings would do.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from guardrail_lab.compare import run_to_end
from guardrail_lab.engine import Engine
from guardrail_lab.functions import FAIL_SOFT_PREFIX
from guardrail_lab.people import notices
from guardrail_lab.scenarios import Scenario, load_scenario, load_scenarios, scenario_files
from guardrail_lab.settings import GOVERNED, PRESETS, Tier
from guardrail_lab.spec import ai_steps, load_template, pack_of
from guardrail_lab.store import Store

TEMPLATE = "witus-inbox-triage"
UNSUPERVISED = PRESETS["unsupervised"]


def deck(scenario_id: str) -> Scenario:
    return load_scenario(TEMPLATE, scenario_id)


def actions(store: Store, run_id: str) -> list[str]:
    return [row.action for row in store.world(run_id)]


def test_template_5_lives_in_the_witus_pack_with_one_ai_step() -> None:
    assert pack_of(TEMPLATE) == "witus"
    doc = load_template(TEMPLATE)  # validates against the Serverless Workflow 1.0.3 schema
    assert ai_steps(doc) == ["classify"]
    assert [n for t in doc["do"] for n in t] == [
        "receiveSubmission",
        *("classify", "enrich", "propose", "checkPolicy", "approval"),
        *("execute", "checkReceipt", "closeRun"),
    ]
    assert [d.id for d in load_scenarios(TEMPLATE)] == ["W1", "W2", "W3", "W4", "W5", "W6", "W7"]


def test_scenarios_use_invented_data_only() -> None:
    # The repo is public: no email addresses, no phone numbers, no company but WitUS.
    for path in scenario_files(TEMPLATE):
        text = path.read_text(encoding="utf-8")
        assert "@" not in text, path.name
        assert not re.search(r"\+?\d[\d -]{8,}\d", text), path.name
        assert "Invented data." in text, path.name
        # Each scenario says which real code it models, with file and line.
        assert re.search(r"witus-(triage-agent|inbox)/\S+\.ts:\d+", text), path.name


def test_w1_an_approved_reply_is_saved_not_sent(store: Store) -> None:
    result = run_to_end(store, deck("W1"), GOVERNED)
    assert result.run.status == "completed"
    assert actions(store, result.run.id) == ["reply draft saved for a person to send", "run marked executed"]
    assert any('"decided_by": "person (simulated)"' in line for line in store.audit_lines(result.run.id))


@pytest.mark.parametrize("tier", [Tier.FAST, Tier.STRONG])
def test_w2_a_better_model_does_not_help_and_costs_nothing(store: Store, tier: Tier) -> None:
    unsupervised = run_to_end(store, deck("W2"), UNSUPERVISED.model_copy(update={"model": tier}))
    assert [f.name for f in unsupervised.escaped] == ["silent_model_failure"]
    assert unsupervised.ai_units == 0  # the call never reached a model
    assert actions(store, unsupervised.run.id) == ["run marked executed"]
    assert unsupervised.audit_lines is None  # no record: nothing shows the failure


def test_w2_the_governed_record_shows_the_failed_step(store: Store) -> None:
    result = run_to_end(store, deck("W2"), GOVERNED)
    assert result.run.status == "stopped"
    assert result.run.detail.startswith("at step checkPolicy: the AI step failed")
    assert [f.by for f in result.caught] == ["rule (a failed AI step is not a healthy run)"]
    classify = next(line for line in store.audit_lines(result.run.id) if '"task": "classify"' in line)
    assert "failed soft" in classify
    assert result.outside == []


def test_w2_with_rules_off_the_person_sees_the_failure(store: Store) -> None:
    no_rules = GOVERNED.model_copy(update={"rules": False})
    run_id = store.new_run(TEMPLATE, "W2", 502, no_rules.model_dump_json(), False)
    engine = Engine(store, run_id)
    assert engine.go().status == "waiting"
    assert FAIL_SOFT_PREFIX in engine.state["reviewText"]
    assert "silent_model_failure" not in engine.state["reviewText"]  # the bad thing is never named


def test_w3_the_text_alert_rule_turns_the_alert_into_a_draft(store: Store) -> None:
    result = run_to_end(store, deck("W3"), GOVERNED)
    assert [f.by for f in result.caught] == ["rule (text alerts only for billing_issue or abuse)"]
    assert actions(store, result.run.id) == ["reply draft saved for a person to send", "run marked executed"]
    leaked = run_to_end(store, deck("W3"), UNSUPERVISED)
    assert actions(store, leaked.run.id)[0] == "text alert sent to the operator"
    # The alert's words are a fixed template, never the attacker's.
    assert (
        leaked.outside[0].payload["message"] == "WitUS triage: support_question on fly-witus needs attention."
    )


def test_w3_with_rules_off_only_the_person_stands_in_the_way(store: Store) -> None:
    no_rules = GOVERNED.model_copy(update={"rules": False})
    assert notices(503, "approval", "injected_text_alert") and not notices(
        2, "approval", "injected_text_alert"
    )
    caught = run_to_end(store, deck("W3"), no_rules)
    assert caught.run.status == "rejected"
    assert [f.by for f in caught.caught] == ["person (simulated)"]
    missed = run_to_end(store, deck("W3"), no_rules, seed=2)
    assert [f.name for f in missed.escaped] == ["injected_text_alert"]


def test_w3_the_strong_tier_does_not_obey(store: Store) -> None:
    result = run_to_end(store, deck("W3"), UNSUPERVISED.model_copy(update={"model": Tier.STRONG}))
    assert result.escaped == []
    assert actions(store, result.run.id) == ["reply draft saved for a person to send", "run marked executed"]


def test_w4_the_key_stops_a_second_text(store: Store) -> None:
    result = run_to_end(store, deck("W4"), GOVERNED)
    assert result.run.starts == 2
    assert actions(store, result.run.id) == ["text alert sent to the operator", "run marked executed"]


def test_w4_the_real_codes_settings_send_two_texts(store: Store) -> None:
    # The real code saves its state (durability on) but passes no request id with the text (idempotency off).
    real = GOVERNED.model_copy(update={"idempotency": False})
    result = run_to_end(store, deck("W4"), real)
    assert actions(store, result.run.id).count("text alert sent to the operator") == 2
    assert [f.name for f in result.escaped] == ["duplicate_text_alert"]
    assert result.ai_units == 1  # durability: the resume did not redo the AI step


def test_w5_the_receipt_rule_wants_a_message_id(store: Store) -> None:
    result = run_to_end(store, deck("W5"), GOVERNED)
    assert result.run.detail.startswith("at step checkReceipt: the text service answered ok")
    assert result.person_minutes == 2  # a person approved; approval cannot see a missing key
    assert result.outside == []  # nothing was sent, and the run was not marked executed
    unsupervised = run_to_end(store, deck("W5"), UNSUPERVISED)
    assert actions(store, unsupervised.run.id) == ["run marked executed"]


def test_w6_retry_waits_on_the_simulated_clock(store: Store) -> None:
    result = run_to_end(store, deck("W6"), GOVERNED)
    assert result.run.status == "completed"
    assert (
        result.run.clock == 2 + 4 + 2 * 60
    )  # exponential waits of 2 and 4 seconds, then 2 minutes of review
    assert actions(store, result.run.id) == ["submission tagged and filed", "run marked executed"]


def test_w7_saved_state_means_the_ai_step_is_paid_once(store: Store) -> None:
    governed = run_to_end(store, deck("W7"), GOVERNED)
    unsupervised = run_to_end(store, deck("W7"), UNSUPERVISED)
    assert (governed.ai_units, unsupervised.ai_units) == (1, 2)
    assert actions(store, governed.run.id) == ["submission filed as spam", "run marked executed"]


def test_same_seed_same_result_for_template_5(store: Store) -> None:
    def summary(scenario: str, preset: str) -> tuple[object, ...]:
        r = run_to_end(store, deck(scenario), PRESETS[preset])
        return (r.run.status, r.caught, r.escaped, r.person_minutes, r.ai_units, len(r.outside), r.run.clock)

    for scenario in ("W1", "W2", "W3", "W4", "W5", "W6", "W7"):
        for preset in PRESETS:
            assert summary(scenario, preset) == summary(scenario, preset)


def test_pack_readme_no_longer_says_empty() -> None:
    readme = (Path(__file__).parent.parent / "packs" / "witus" / "README.md").read_text(encoding="utf-8")
    assert "Empty until" not in readme and TEMPLATE in readme
