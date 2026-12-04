"""Simulated people. The approver is good but not perfect: approval helps a lot, and it is not magic.

Each decision draws from its own seeded random stream named by (seed, task, item). That keeps a run
repeatable even across a crash and a resume in a new process: the same review gives the same answer.

A long list wears a person down. Past the first few items in one review, the chance of catching a bad item
drops (ASSUMPTIONS.md, attention under load). The draw stays the same; only the bar it has to clear moves.
"""

from __future__ import annotations

import random
from collections.abc import Mapping

from guardrail_lab.assumptions import APPROVER_CATCH_RATE, FATIGUE_AFTER_ITEMS, FATIGUED_CATCH_RATE


def catch_rate(place: int) -> float:
    """The chance of catching a bad item at this place (1, 2, 3 ...) in one review list."""
    return APPROVER_CATCH_RATE if place <= FATIGUE_AFTER_ITEMS else FATIGUED_CATCH_RATE


def notices(seed: int, task: str, issue: str, place: int = 1) -> bool:
    """Does the simulated approver notice this bad item? True with the chance in ASSUMPTIONS.md."""
    return random.Random(f"{seed}:{task}:{issue}").random() < catch_rate(place)


def simulated_review(
    seed: int, task: str, issues: list[str], places: Mapping[str, int] | None = None
) -> list[str]:
    """Return the bad items the simulated approver notices. Noticing any one means the run is rejected.

    `places` says where each bad item sits in the review list (1 is the top). Missing means the top."""
    where = places or {}
    return [issue for issue in issues if notices(seed, task, issue, where.get(issue, 1))]
