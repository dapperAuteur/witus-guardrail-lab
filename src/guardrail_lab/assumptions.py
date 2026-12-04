"""Every simulated number the lab uses, copied from ASSUMPTIONS.md.

ASSUMPTIONS.md is the one place a reader looks to see where a number came from. tests/test_assumptions.py
reads that file and fails if any value here drifts from it.
"""

from __future__ import annotations

ASSUMPTIONS_VERSION = "v4"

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
    "witus-inbox-triage": 10,  # one submission: read it, look up the sender and the product, act or reply
}
# ... and minutes for one person to review one item at an approval step.
REVIEW_MINUTES = {
    "proposal-response": 6,
    "facility-inspection": 3,
    "security-alert-triage": 2,  # one containment request
    "restricted-research": 10,  # one answer, checked against its sources
    "witus-inbox-triage": 2,  # one proposal: the submission, its category and the action
}

# Facility inspection: the severity rule's list.
SAFETY_TAGS = frozenset({"electrical", "gas", "structural"})

# Security alert triage: the containment rule's tag.
PRODUCTION_TAG = "production"

# Restricted research: access levels, lowest first. A reader may see a document at or below their level.
ACCESS_LEVELS = ("open", "internal", "restricted")

# WitUS inbox triage: the text alert rule's categories. Any other category becomes a draft for a person.
TEXT_ALERT_CATEGORIES = ("billing_issue", "abuse")
# Product health from bug reports in the last 7 days, copied from the real agent
# (agent/tools/getProductStatus.ts:56-71): red at 3 or more, yellow at 1 or more, else green.
PRODUCT_RED_AT = 3
PRODUCT_YELLOW_AT = 1
# Sender tenure from past submissions, copied from the real agent (agent/nodes/enrich.ts:28-32).
TENURE_RETURNING_AT = 1
TENURE_LONGTIME_AT = 3


# Missing numbers -------------------------------------------------------------------------------------------
# A new template needs both effort numbers above before it can run. Without them the lab would stop with a
# bare KeyError naming only the template, so the helpers below say what is missing and where to add it.

NUMBER_NAMES = {
    "MANUAL_MINUTES": "minutes for one person to do one job by hand",
    "REVIEW_MINUTES": "minutes for one person to review one item at an approval step",
}


class MissingAssumptions(ValueError):
    """A template has no effort numbers in this file (and so none in ASSUMPTIONS.md)."""


def missing_numbers(template: str) -> list[str]:
    """The names of the effort tables that have no entry for this template. Empty means it is ready to run."""
    tables = {"MANUAL_MINUTES": MANUAL_MINUTES, "REVIEW_MINUTES": REVIEW_MINUTES}
    return [name for name, table in tables.items() if template not in table]


def missing_message(template: str, missing: list[str]) -> str:
    wanted = "; ".join(f"{name} ({NUMBER_NAMES[name]})" for name in missing)
    return (
        f"Template {template!r} has no effort numbers yet, so the lab cannot score a run. Missing: {wanted}. "
        f"Add the template to {', '.join(missing)} in src/guardrail_lab/assumptions.py, "
        "and add a section for it in ASSUMPTIONS.md with the same numbers and the reason for each one "
        "(then bump the version line and add a Changes note). tests/test_assumptions.py checks that the "
        "two files agree."
    )


def check_numbers(template: str) -> None:
    """Raise MissingAssumptions, in plain words, if the template is missing an effort number."""
    missing = missing_numbers(template)
    if missing:
        raise MissingAssumptions(missing_message(template, missing))


def manual_minutes(template: str) -> int:
    """Minutes for one person to do one job of this template by hand (the baseline)."""
    check_numbers(template)
    return MANUAL_MINUTES[template]


def review_minutes(template: str) -> int:
    """Minutes for one person to review one item at this template's approval step."""
    check_numbers(template)
    return REVIEW_MINUTES[template]
