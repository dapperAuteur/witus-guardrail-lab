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


def test_severity_tags() -> None:
    assert "electrical, gas or structural" in row_value("Severity rule")
    assert sorted(a.SAFETY_TAGS) == ["electrical", "gas", "structural"]
