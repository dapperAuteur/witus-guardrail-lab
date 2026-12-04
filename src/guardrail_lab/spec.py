"""Load workflow templates and validate them against the official Serverless Workflow schema.

The schema is vendored (see schema/NOTICE.md) so validation works offline and cannot drift.
"""

from __future__ import annotations

from functools import cache
from importlib.resources import files
from pathlib import Path
from typing import Any, cast

import yaml
from jsonschema import Draft202012Validator

SPEC_VERSION = "1.0.3"
SCHEMA_FILE = f"serverless-workflow-{SPEC_VERSION}.yaml"


@cache
def validator() -> Draft202012Validator:
    text = (files("guardrail_lab") / "schema" / SCHEMA_FILE).read_text(encoding="utf-8")
    return Draft202012Validator(yaml.safe_load(text))


def load_workflow(path: Path) -> dict[str, Any]:
    """Parse a workflow YAML file. Raises ValueError listing every schema error."""
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(doc, dict):
        raise ValueError(f"{path.name}: not a YAML mapping")
    problems = schema_errors(doc)
    if problems:
        raise ValueError(
            f"{path.name} does not match Serverless Workflow {SPEC_VERSION}:\n" + "\n".join(problems)
        )
    return cast(dict[str, Any], doc)


def schema_errors(doc: dict[str, Any]) -> list[str]:
    errors = sorted(validator().iter_errors(doc), key=lambda e: list(e.absolute_path))
    return [
        f"  at {'/'.join(str(p) for p in e.absolute_path) or '(root)'}: {e.message[:200]}" for e in errors
    ]
