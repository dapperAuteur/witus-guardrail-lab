"""Load workflow templates and validate them against the official Serverless Workflow schema.

The schema is vendored (see schema/NOTICE.md) so validation works offline and cannot drift. On top of the
schema, the lab adds one rule of its own: every template has exactly one AI step, so the unpredictable part of
the workflow is boxed into one named place.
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

# The lab runs from its source tree (uv installs it in editable mode), so the folders sit beside src/.
REPO_ROOT = Path(__file__).resolve().parents[2]
# Templates come in packs: packs/<pack>/workflows/<template>.yaml and packs/<pack>/scenarios/<template>/.
# "teaching" holds the generic templates; "witus" holds models of the WitUS apps' own workflows.
PACKS_DIR = REPO_ROOT / "packs"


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


def ai_steps(doc: dict[str, Any]) -> list[str]:
    """Names of the tasks marked `metadata: {lab.kind: ai}`, searched through nested `try` blocks too."""
    found: list[str] = []

    def walk(tasks: list[dict[str, Any]]) -> None:
        for task in tasks:
            for name, body in task.items():
                if (body.get("metadata") or {}).get("lab.kind") == "ai":
                    found.append(name)
                if "try" in body:
                    walk(body["try"])

    walk(doc["do"])
    return found


def _template_paths() -> dict[str, Path]:
    paths: dict[str, Path] = {}
    for path in sorted(PACKS_DIR.glob("*/workflows/*.yaml")):
        if path.stem in paths:
            raise ValueError(f"Template name {path.stem!r} is in two packs: {paths[path.stem]} and {path}")
        paths[path.stem] = path
    return paths


def template_names() -> list[str]:
    return sorted(_template_paths())


def pack_of(name: str) -> str:
    """The pack a template belongs to (the folder name under packs/)."""
    path = _template_paths().get(name)
    if path is None:
        raise KeyError(f"No template {name!r}. Known: {', '.join(template_names())}")
    return path.parent.parent.name


@cache  # every start, resume and compare row loads the same files; parse and validate each once per process
def load_template(name: str) -> dict[str, Any]:
    """Load a template by name, check the schema, and enforce the exactly-one-AI-step rule.

    The result is cached and shared, so callers must not change it."""
    path = _template_paths().get(name)
    if path is None:
        raise KeyError(f"No template {name!r}. Known: {', '.join(template_names())}")
    doc = load_workflow(path)
    steps = ai_steps(doc)
    if len(steps) != 1:
        raise ValueError(f"{name}: a template needs exactly one AI step, found {len(steps)}: {steps}")
    return doc
