"""Shared fixtures. Every test gets its own SQLite file, so nothing touches runs/."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from guardrail_lab.store import Store


@pytest.fixture
def store(tmp_path: Path) -> Iterator[Store]:
    s = Store(tmp_path / "lab.sqlite")
    yield s
    s.close()
