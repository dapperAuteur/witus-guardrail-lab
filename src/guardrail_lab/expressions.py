"""A tiny reader for the runtime expressions our templates use.

The Serverless Workflow spec writes expressions in jq. A full jq engine is more than a teaching lab needs, so
we support only two shapes and refuse anything else with a clear error:

    ${ .a.b }               read a value from the run state
    ${ .a == "text" }       compare a state value with a quoted string (also !=)

Refusing loudly matters: an engine that quietly guesses what an expression means is the kind of surprise the
lab is built to show.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

_PATH = r"\.[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*"
_READ = re.compile(rf"^\$\{{\s*({_PATH})\s*\}}$")
_COMPARE = re.compile(rf'^\$\{{\s*({_PATH})\s*(==|!=)\s*"([^"]*)"\s*\}}$')


class UnsupportedExpression(ValueError):
    """The expression uses jq features the lab does not support."""


def is_expression(value: object) -> bool:
    return isinstance(value, str) and value.strip().startswith("${")


def evaluate(expression: str, state: Mapping[str, Any]) -> Any:
    """Evaluate one `${ ... }` expression against the run state."""
    text = expression.strip()
    if match := _READ.match(text):
        return _lookup(match.group(1), state)
    if match := _COMPARE.match(text):
        path, op, literal = match.groups()
        equal = _lookup(path, state) == literal
        return equal if op == "==" else not equal
    raise UnsupportedExpression(
        f"Unsupported expression {expression!r}. The lab reads only `${{ .field }}` and "
        f'`${{ .field == "value" }}` (or !=). See docs/how-it-works.md.'
    )


def resolve(value: Any, state: Mapping[str, Any]) -> Any:
    """Evaluate every expression inside a value (used for a task's `with` arguments)."""
    if is_expression(value):
        return evaluate(value, state)
    if isinstance(value, dict):
        return {key: resolve(item, state) for key, item in value.items()}
    if isinstance(value, list):
        return [resolve(item, state) for item in value]
    return value


def _lookup(path: str, state: Mapping[str, Any]) -> Any:
    # Like jq, a missing field reads as null (None) instead of raising.
    current: Any = state
    for part in path.lstrip(".").split("."):
        if not isinstance(current, Mapping):
            return None
        current = current.get(part)
    return current
