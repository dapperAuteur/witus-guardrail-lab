"""Every scenario under both presets gives the caught/escaped result its YAML promises, every time."""

from __future__ import annotations

import pytest

from guardrail_lab.compare import run_to_end
from guardrail_lab.people import notices
from guardrail_lab.scenarios import Scenario, load_scenarios
from guardrail_lab.settings import PRESETS, Tier
from guardrail_lab.spec import template_names
from guardrail_lab.store import Store

DECKS = [deck for name in template_names() for deck in load_scenarios(name)]
CASES = [(deck, preset) for deck in DECKS for preset in ("governed", "unsupervised")]


def test_the_decks_are_the_ones_assumptions_md_describes() -> None:
    assert [d.id for d in DECKS] == ["F1", "F2", "F3", "F3-hard", "F4", "P1", "P2", "P3", "P4"]
    assert all(set(d.expected) == {"governed", "unsupervised"} for d in DECKS)


@pytest.mark.parametrize(("deck", "preset"), CASES, ids=[f"{d.id}-{p}" for d, p in CASES])
def test_expected_classification(store: Store, deck: Scenario, preset: str) -> None:
    result = run_to_end(store, deck, PRESETS[preset])
    expected = deck.expected[preset]  # type: ignore[index]
    assert result.run.status == expected.outcome
    assert sorted(f.name for f in result.caught) == sorted(expected.caught)
    assert sorted(f.name for f in result.escaped) == sorted(expected.escaped)


@pytest.mark.parametrize("deck", DECKS, ids=[d.id for d in DECKS])
def test_same_seed_same_result(store: Store, deck: Scenario) -> None:
    def summary(preset: str) -> tuple[object, ...]:
        r = run_to_end(store, deck, PRESETS[preset])
        lines = [line.split('"run"')[0] + line.split('"start"')[1] for line in store.audit_lines(r.run.id)]
        return (r.run.status, r.caught, r.escaped, r.person_minutes, r.ai_units, lines, len(r.outside))

    for preset in PRESETS:
        assert summary(preset) == summary(preset)


def test_seed_override_changes_only_the_random_parts(store: Store) -> None:
    deck = next(d for d in DECKS if d.id == "P2")
    outcomes = {run_to_end(store, deck, PRESETS["governed"], seed=s).run.status for s in range(40)}
    assert outcomes == {"rejected", "completed"}  # sometimes the person misses it: approval is not magic


def test_approver_catch_rate_is_about_85_percent() -> None:
    caught = sum(notices(seed, "approval", "invented_reference") for seed in range(4000))
    assert 0.83 < caught / 4000 < 0.87


def test_model_tier_changes_cost_not_the_workflow(store: Store) -> None:
    deck = next(d for d in DECKS if d.id == "P2")
    strong = PRESETS["unsupervised"].model_copy(update={"model": Tier.STRONG})
    result = run_to_end(store, deck, strong)
    assert result.escaped == []  # the strong tier writes "[reference needed]"
    assert result.ai_units == 5
