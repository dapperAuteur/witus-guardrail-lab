"""The command line's compare output must stay byte for byte the same as it was before the web pages.

The snapshots in tests/snapshots/ were taken from `lab compare` on main before Phase 2 changed any code.
The web pages share the same data functions, so a change that moves a number shows up here first.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from guardrail_lab.cli import main

SNAPSHOTS = Path(__file__).parent / "snapshots"


@pytest.mark.parametrize(
    ("snapshot", "args"),
    [
        ("compare-proposal-response-all.txt", ["compare", "proposal-response", "--all"]),
        ("compare-facility-inspection-all.txt", ["compare", "facility-inspection", "--all"]),
        (
            "compare-facility-inspection-F4-strong.txt",
            ["compare", "facility-inspection", "F4", "--model", "strong"],
        ),
    ],
)
def test_compare_output_is_unchanged(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], snapshot: str, args: list[str]
) -> None:
    assert main(["--runs-dir", str(tmp_path), *args]) == 0
    assert capsys.readouterr().out == (SNAPSHOTS / snapshot).read_text(encoding="utf-8")
