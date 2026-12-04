"""Scenario decks: the inputs, AI behavior, outages and crashes that make each run teach something.

A scenario is a YAML file under packs/<pack>/scenarios/<template>/. It says what goes in, how each model
tier behaves at the AI step, what breaks and when, and which bad things can happen. The `expected` block
records what each preset should produce at the scenario's seed; the tests hold the lab to it."""

from __future__ import annotations

from functools import cache
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from guardrail_lab.spec import PACKS_DIR, pack_of


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class TierBehavior(_Model):
    """What one model tier produces at the AI step for this scenario."""

    text: str = ""  # proposal drafts, alert assessments, research answers
    labels: dict[str, str] = {}  # defect id -> label, or alert id -> action (contain, watch, close)
    citations: list[str] = []  # restricted research: the document ids the answer cites
    issues: list[str] = []  # bad things this output carries


class Crash(_Model):
    """A scripted process crash. It fires once per run, on the first time the run reaches it."""

    after_task: str | None = None  # dies right after this task is saved
    in_task: str | None = None  # dies inside this task ...
    after_side_effects: int = 0  # ... right after this many outside actions

    @model_validator(mode="after")
    def _one_shape(self) -> Crash:
        if (self.after_task is None) == (self.in_task is None):
            raise ValueError("crash needs exactly one of after_task or in_task")
        if self.in_task is not None and self.after_side_effects < 1:
            raise ValueError("in_task crashes need after_side_effects of 1 or more")
        return self


class BadThing(_Model):
    label: str
    consequence: str  # the plain consequence card shown when it escapes
    kind: Literal["content", "duplicate", "failure"] = "content"
    rule: str | None = (
        None  # which rule can catch it: pricing, severity, production, citation, failed-ai, ...
    )
    # ... text-alert or receipt (the data-scope steps catch their own items by name)


class Expected(_Model):
    outcome: str
    caught: list[str] = []
    escaped: list[str] = []


class Scenario(_Model):
    id: str
    title: str
    kind: str
    template: str
    seed: int
    summary: str
    jobs: int = Field(default=1, ge=1)  # by-hand jobs this stands for (a burst of 20 alerts is 20 jobs)
    inputs: dict[str, Any]
    ai: dict[Literal["fast", "strong"], TierBehavior]
    outages: dict[str, int | Literal["never"]] = {}  # function name -> calls that fail before it works
    crash: Crash | None = None
    bad_things: dict[str, BadThing] = {}
    expected: dict[Literal["governed", "unsupervised"], Expected] = {}

    @model_validator(mode="after")
    def _names_exist(self) -> Scenario:
        if set(self.ai) != {"fast", "strong"}:
            raise ValueError(f"{self.id}: ai needs both tiers, fast and strong")
        named = [i for tier in self.ai.values() for i in tier.issues]
        named += [i for e in self.expected.values() for i in (*e.caught, *e.escaped)]
        missing = sorted({i for i in named if i not in self.bad_things})
        if missing:
            raise ValueError(f"{self.id}: unknown bad things {missing}")
        return self

    def first_of_kind(self, kind: str) -> tuple[str, BadThing] | None:
        for name, thing in self.bad_things.items():
            if thing.kind == kind:
                return name, thing
        return None


def scenario_files(template: str) -> list[Path]:
    return sorted((PACKS_DIR / pack_of(template) / "scenarios" / template).glob("*.yaml"))


def load_scenarios(template: str) -> list[Scenario]:
    return list(_decks(template))


@cache  # parsed once per process; Scenario models are frozen
def _decks(template: str) -> tuple[Scenario, ...]:
    decks = [
        Scenario.model_validate(yaml.safe_load(p.read_text(encoding="utf-8")))
        for p in scenario_files(template)
    ]
    for deck in decks:
        if deck.template != template:
            raise ValueError(f"{deck.id} says template {deck.template!r} but lives under {template!r}")
    return tuple(sorted(decks, key=lambda d: d.id))


def load_scenario(template: str, scenario_id: str) -> Scenario:
    for deck in load_scenarios(template):
        if deck.id.lower() == scenario_id.lower():
            return deck
    known = ", ".join(d.id for d in load_scenarios(template)) or "none"
    raise KeyError(f"No scenario {scenario_id!r} for {template}. Known: {known}")
