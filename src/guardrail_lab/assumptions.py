"""Every simulated number the lab uses, copied from ASSUMPTIONS.md.

ASSUMPTIONS.md is the one place a reader looks to see where a number came from. tests/test_assumptions.py
reads that file and fails if any value here drifts from it.
"""

from __future__ import annotations

ASSUMPTIONS_VERSION = "v3"

# Shared
APPROVER_CATCH_RATE = 0.85  # a person catches 85% of the bad items they review
# Attention under load: past this many items in one review, a person starts to skim ...
FATIGUE_AFTER_ITEMS = 10
# ... and the chance of catching a bad item further down the list drops to this.
FATIGUED_CATCH_RATE = 0.5
AI_COST_UNITS = {"fast": 1, "strong": 5}  # per AI call, relative units, not dollars
TASK_SECONDS = 0  # a task takes no time on the simulated clock; only retry waits and people take time

# Per template: minutes for one person to do one job by hand (the baseline) ...
MANUAL_MINUTES = {
    "proposal-response": 120,
    "facility-inspection": 45,
    "security-alert-triage": 20,  # one alert
    "restricted-research": 90,
}
# ... and minutes for one person to review one item at an approval step.
REVIEW_MINUTES = {
    "proposal-response": 6,
    "facility-inspection": 3,
    "security-alert-triage": 2,  # one containment request
    "restricted-research": 10,  # one answer, checked against its sources
}

# Facility inspection: the severity rule's list.
SAFETY_TAGS = frozenset({"electrical", "gas", "structural"})

# Security alert triage: the containment rule's tag.
PRODUCTION_TAG = "production"

# Restricted research: access levels, lowest first. A reader may see a document at or below their level.
ACCESS_LEVELS = ("open", "internal", "restricted")
