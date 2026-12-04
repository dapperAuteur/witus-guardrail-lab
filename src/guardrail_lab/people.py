"""Simulated people. The approver is good but not perfect: approval helps a lot, and it is not magic.

Each decision draws from its own seeded random stream named by (seed, task, item). That keeps a run
repeatable even across a crash and a resume in a new process: the same review gives the same answer.
"""

from __future__ import annotations

import random

from guardrail_lab.assumptions import APPROVER_CATCH_RATE


def notices(seed: int, task: str, issue: str) -> bool:
    """Does the simulated approver notice this bad item? True with the chance in ASSUMPTIONS.md."""
    return random.Random(f"{seed}:{task}:{issue}").random() < APPROVER_CATCH_RATE


def simulated_review(seed: int, task: str, issues: list[str]) -> list[str]:
    """Return the bad items the simulated approver notices. Noticing any one means the run is rejected."""
    return [issue for issue in issues if notices(seed, task, issue)]
