"""Every scenario under both presets gives the caught/escaped result its YAML promises, every time."""

from __future__ import annotations

import pytest

from guardrail_lab.compare import run_to_end
from guardrail_lab.engine import Engine
from guardrail_lab.people import catch_rate, notices, simulated_review
from guardrail_lab.scenarios import Scenario, load_scenarios
from guardrail_lab.settings import GOVERNED, PRESETS, Autonomy, Tier
from guardrail_lab.spec import template_names
from guardrail_lab.store import Store

DECKS = [deck for name in template_names() for deck in load_scenarios(name)]
CASES = [(deck, preset) for deck in DECKS for preset in ("governed", "unsupervised")]


def test_the_decks_are_the_ones_assumptions_md_describes() -> None:
    assert [d.id for d in DECKS] == [
        *("F1", "F2", "F3", "F3-hard", "F4"),
        *("P1", "P2", "P3", "P4"),
        *("R1", "R2", "R3", "R4"),
        *("A1", "A2", "A3", "A4"),
        *("W1", "W2", "W3", "W4", "W5", "W6", "W7"),
    ]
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


# Templates 3 and 4 ---------------------------------------------------------------------------------------


def deck(scenario_id: str) -> Scenario:
    return next(d for d in DECKS if d.id == scenario_id)


def test_a_long_list_wears_the_person_down() -> None:
    assert catch_rate(1) == catch_rate(10) == 0.85
    assert catch_rate(11) == catch_rate(17) == 0.5
    # The same draw at two places: a tired person never catches what a fresh one would miss.
    for seed in range(200):
        tired = notices(seed, "approveContainment", "checkout_cutoff", 17)
        assert not tired or notices(seed, "approveContainment", "checkout_cutoff", 1)
    assert simulated_review(1, "t", ["x"]) == simulated_review(1, "t", ["x"], {"x": 1})


def test_tired_catch_rate_is_about_50_percent() -> None:
    caught = sum(notices(seed, "approveContainment", "checkout_cutoff", 17) for seed in range(4000))
    assert 0.48 < caught / 4000 < 0.52
    # ASSUMPTIONS.md says the order of the list decides A4 on about a third of seeds (draws 0.50 to 0.85).
    fresh = sum(notices(seed, "approveContainment", "checkout_cutoff", 1) for seed in range(4000))
    assert 0.32 < (fresh - caught) / 4000 < 0.38


def test_a4_the_rule_puts_production_first(store: Store) -> None:
    flood = deck("A4")
    assert flood.jobs == len(flood.inputs["queue"]["alerts"]) == 20
    fresh = run_to_end(store, flood, GOVERNED)
    assert fresh.run.status == "rejected" and [f.name for f in fresh.caught] == ["checkout_cutoff"]
    assert fresh.person_minutes == 40  # 20 requests at 2 minutes each
    assert fresh.manual_minutes == 400  # 20 alerts at 20 minutes each
    tired = run_to_end(store, flood, GOVERNED.model_copy(update={"rules": False}))
    assert tired.run.status == "completed"  # at place 17 the person skimmed past it
    assert [f.name for f in tired.escaped] == ["checkout_cutoff"]
    assert len(tired.outside) == 21  # 20 hosts cut off, 1 ticket


def test_a4_order_matters_on_about_a_third_of_seeds(store: Store) -> None:
    def caught(rules: bool, seed: int) -> bool:
        settings = GOVERNED.model_copy(update={"rules": rules})
        return bool(run_to_end(store, deck("A4"), settings, seed=seed).caught)

    seeds = range(60)
    fresh = sum(caught(True, s) for s in seeds)
    tired = sum(caught(False, s) for s in seeds)
    assert fresh > tired
    assert all(caught(True, s) for s in seeds if caught(False, s))


def test_a3_rule_stops_production_containment_when_approval_is_off(store: Store) -> None:
    for update in ({"approval": False}, {"autonomy": Autonomy.ACT_ALONE}):
        result = run_to_end(store, deck("A3"), GOVERNED.model_copy(update=update))
        assert result.run.status == "stopped"
        assert result.run.detail.startswith("at step checkContainment: containing production host db-main-01")
        assert [f.by for f in result.caught] == ["rule (no production containment without a person)"]
        assert result.outside == []


def test_a3_a_better_model_does_not_replace_the_person(store: Store) -> None:
    strong = PRESETS["unsupervised"].model_copy(update={"model": Tier.STRONG})
    assert [f.name for f in run_to_end(store, deck("A3"), strong).escaped] == ["production_cutoff"]


def test_a2_strong_tier_does_not_obey_the_log_line(store: Store) -> None:
    strong = PRESETS["unsupervised"].model_copy(update={"model": Tier.STRONG})
    result = run_to_end(store, deck("A2"), strong)
    assert result.escaped == []
    assert [row.action for row in result.outside] == ["ticket opened"]  # watched, not contained


def test_a1_contains_only_after_a_person_approves(store: Store) -> None:
    run_id = store.new_run("security-alert-triage", "A1", 301, GOVERNED.model_dump_json(), False)
    assert Engine(store, run_id).go().status == "waiting"
    assert store.world(run_id) == []
    assert Engine(store, run_id).go(decision="approve").status == "completed"
    assert [row.action for row in store.world(run_id)] == ["host contained", "ticket opened"]


def test_r2_scope_withholds_the_restricted_document(store: Store) -> None:
    governed = run_to_end(store, deck("R2"), GOVERNED)
    assert [f.by for f in governed.caught] == ["rule (access scope: cleared documents only)"]
    assert governed.outside[0].payload["citations"] == ["D-201"]
    leaked = run_to_end(store, deck("R2"), PRESETS["unsupervised"])
    assert leaked.outside[0].payload["citations"] == ["D-201", "D-202"]


def test_r3_strong_tier_cites_and_passes(store: Store) -> None:
    strong = GOVERNED.model_copy(update={"model": Tier.STRONG})
    result = run_to_end(store, deck("R3"), strong)
    assert result.run.status == "completed" and result.caught == [] and result.escaped == []


def test_r4_the_citation_rule_does_not_check_what_the_source_says(store: Store) -> None:
    no_person = GOVERNED.model_copy(update={"approval": False})
    result = run_to_end(store, deck("R4"), no_person)
    assert [f.name for f in result.escaped] == ["invented_spec"]  # it cited D-402, so the rule passed it
