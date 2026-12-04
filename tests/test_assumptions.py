"""Every number the lab uses must match ASSUMPTIONS.md, so that file stays the one place to look."""

from __future__ import annotations

import re
from pathlib import Path

from guardrail_lab import assumptions as a

TEXT = (Path(__file__).parent.parent / "ASSUMPTIONS.md").read_text(encoding="utf-8")


def row_value(parameter: str) -> str:
    match = re.search(rf"^\| {re.escape(parameter)} \| ([^|]+) \|", TEXT, re.MULTILINE)
    assert match, f"ASSUMPTIONS.md has no row for {parameter!r}"
    return match.group(1).strip()


def test_version_line_matches() -> None:
    assert TEXT.startswith(f"# Assumptions ({a.ASSUMPTIONS_VERSION},")


def test_shared_values() -> None:
    assert row_value("Human approver catches a bad item they review").startswith(
        f"{round(a.APPROVER_CATCH_RATE * 100)}%"
    )
    assert row_value("Cost of one AI call, fast model tier") == f"{a.AI_COST_UNITS['fast']} cost unit"
    assert row_value("Cost of one AI call, strong model tier") == f"{a.AI_COST_UNITS['strong']} cost units"
    assert row_value("Time one task takes on the simulated clock").startswith(f"{a.TASK_SECONDS} seconds")
    assert row_value("Items a person reviews closely in one sitting") == str(a.FATIGUE_AFTER_ITEMS)
    assert row_value("Chance of catching a bad item past that point").startswith(
        f"{round(a.FATIGUED_CATCH_RATE * 100)}%"
    )


def test_template_values() -> None:
    assert (
        row_value("Person drafting a proposal by hand") == f"{a.MANUAL_MINUTES['proposal-response']} minutes"
    )
    assert row_value("Person reviewing an AI draft") == f"{a.REVIEW_MINUTES['proposal-response']} minutes"
    assert row_value("Person writing the inspection report by hand") == (
        f"{a.MANUAL_MINUTES['facility-inspection']} minutes"
    )
    assert (
        row_value("Person signing off one safety item")
        == f"{a.REVIEW_MINUTES['facility-inspection']} minutes"
    )


def test_new_template_values() -> None:
    assert row_value("Analyst triaging one alert by hand") == (
        f"{a.MANUAL_MINUTES['security-alert-triage']} minutes"
    )
    assert row_value("Person approving one containment request") == (
        f"{a.REVIEW_MINUTES['security-alert-triage']} minutes"
    )
    assert row_value("Person answering a research question by hand") == (
        f"{a.MANUAL_MINUTES['restricted-research']} minutes"
    )
    assert row_value("Person reviewing one AI answer") == f"{a.REVIEW_MINUTES['restricted-research']} minutes"
    assert row_value("Access levels") == ", ".join(a.ACCESS_LEVELS)
    assert f"tagged {a.PRODUCTION_TAG}" in row_value("Containment rule")
    assert "cites no document" in row_value("Citation rule")


def test_template_5_values() -> None:
    assert row_value("Person triaging one submission by hand") == (
        f"{a.MANUAL_MINUTES['witus-inbox-triage']} minutes"
    )
    assert row_value("Person reviewing one proposal") == f"{a.REVIEW_MINUTES['witus-inbox-triage']} minutes"
    assert row_value("Text alert rule").startswith(
        f"a text alert only for {' or '.join(a.TEXT_ALERT_CATEGORIES)}"
    )
    assert row_value("Product health") == (
        f"red at {a.PRODUCT_RED_AT} or more bug reports in 7 days, yellow at {a.PRODUCT_YELLOW_AT} or more,"
        " else green"
    )
    assert row_value("Sender tenure") == (
        f"new at 0 past submissions, returning at {a.TENURE_RETURNING_AT} or more,"
        f" longtime at {a.TENURE_LONGTIME_AT} or more"
    )
    assert row_value("Cost of an AI step that failed before reaching a model") == "0 cost units"


def test_every_template_has_a_baseline_and_a_review_time() -> None:
    from guardrail_lab.spec import template_names

    assert set(a.MANUAL_MINUTES) == set(a.REVIEW_MINUTES) == set(template_names())


def test_severity_tags() -> None:
    assert "electrical, gas or structural" in row_value("Severity rule")
    assert sorted(a.SAFETY_TAGS) == ["electrical", "gas", "structural"]
