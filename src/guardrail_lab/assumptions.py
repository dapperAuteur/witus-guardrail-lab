"""Every simulated number the lab uses, copied from ASSUMPTIONS.md.

ASSUMPTIONS.md is the one place a reader looks to see where a number came from. tests/test_assumptions.py
reads that file and fails if any value here drifts from it.
"""

from __future__ import annotations

ASSUMPTIONS_VERSION = "v2"

# Shared
APPROVER_CATCH_RATE = 0.85  # a person catches 85% of the bad items they review
AI_COST_UNITS = {"fast": 1, "strong": 5}  # per AI call, relative units, not dollars
TASK_SECONDS = 0  # a task takes no time on the simulated clock; only retry waits and people take time

# Per template: minutes for one person to do the whole job by hand (the baseline) ...
MANUAL_MINUTES = {"proposal-response": 120, "facility-inspection": 45}
# ... and minutes for one person to review one item at an approval step.
REVIEW_MINUTES = {"proposal-response": 6, "facility-inspection": 3}

# Facility inspection: the severity rule's list.
SAFETY_TAGS = frozenset({"electrical", "gas", "structural"})
