"""The small data functions the web pages use. The command line uses the same ones."""

from __future__ import annotations

import pytest

from guardrail_lab.compare import by_hand_jobs, by_hand_minutes, caught_list, compare, escaped_list, totals
from guardrail_lab.engine import Engine
from guardrail_lab.results import build_result
from guardrail_lab.scenarios import load_scenario, load_scenarios
from guardrail_lab.settings import GOVERNED, UNSUPERVISED, Autonomy, Scope, Tier, settings_for
from guardrail_lab.store import Store


def test_settings_for_starts_from_the_preset() -> None:
    assert settings_for("governed") == GOVERNED
    assert settings_for("unsupervised") == UNSUPERVISED
    custom = settings_for(
        "governed",
        autonomy="act_alone",
        model="strong",
        scope="all",
        switches={"audit": "off", "rules": None, "retry": ""},
    )
    assert custom.autonomy is Autonomy.ACT_ALONE
    assert custom.model is Tier.STRONG
    assert custom.data_scope is Scope.ALL
    assert custom.audit is False
    assert custom.rules is True and custom.retry is True  # blank means "keep the preset's value"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"switches": {"audit": "maybe"}},
        {"switches": {"color": "on"}},
        {"autonomy": "sometimes"},
    ],
)
def test_settings_for_refuses_bad_values(kwargs: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        settings_for("governed", **kwargs)  # type: ignore[arg-type]


def test_settings_for_refuses_unknown_preset() -> None:
    with pytest.raises(ValueError, match="No preset"):
        settings_for("reckless")


def test_compare_totals_match_the_rows(store: Store) -> None:
    rows = compare(store, load_scenarios("proposal-response"))
    governed, unsupervised = totals(rows, "governed"), totals(rows, "unsupervised")
    assert (governed.caught, governed.escaped, governed.person_minutes, governed.ai_units) == (2, 0, 24, 4)
    assert (unsupervised.caught, unsupervised.escaped) == (0, 3)
    assert by_hand_minutes(rows) == 480
    assert [sid for sid, _ in escaped_list(rows, "unsupervised")] == ["P2", "P3", "P4"]
    assert [sid for sid, _ in caught_list(rows, "governed")] == ["P2", "P3"]
    assert escaped_list(rows, "governed") == []


@pytest.mark.parametrize(
    ("template", "jobs", "minutes", "escaped_unsupervised", "caught_governed"),
    [
        ("security-alert-triage", 23, 460, ["A2", "A3", "A4"], ["A2", "A3", "A4"]),
        ("restricted-research", 4, 360, ["R2", "R3", "R4"], ["R2", "R3", "R4"]),
    ],
)
def test_new_template_totals(
    store: Store,
    template: str,
    jobs: int,
    minutes: int,
    escaped_unsupervised: list[str],
    caught_governed: list[str],
) -> None:
    rows = compare(store, load_scenarios(template))
    assert by_hand_jobs(rows) == jobs  # A4 is a burst of 20 alerts, so it counts as 20 jobs
    assert by_hand_minutes(rows) == minutes
    assert [sid for sid, _ in escaped_list(rows, "unsupervised")] == escaped_unsupervised
    assert [sid for sid, _ in caught_list(rows, "governed")] == caught_governed
    assert escaped_list(rows, "governed") == []
    assert totals(rows, "unsupervised").ai_units == totals(rows, "governed").ai_units == 4


def test_held_items_stay_hidden_while_waiting(store: Store) -> None:
    deck = load_scenario("proposal-response", "P2")
    run_id = store.new_run(deck.template, deck.id, deck.seed, GOVERNED.model_dump_json(), False)
    Engine(store, run_id).go()
    waiting = build_result(store, run_id)
    assert waiting.run.status == "waiting"
    assert waiting.held and waiting.shown_held == []
    assert waiting.outcome_detail.startswith("waiting for a person, at step approval")
    assert waiting.repeats == 0
