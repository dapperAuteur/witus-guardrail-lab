"""The expression reader handles the two shapes the templates use and refuses everything else."""

from __future__ import annotations

import pytest

from guardrail_lab.expressions import UnsupportedExpression, evaluate, resolve


def test_read_a_field() -> None:
    assert evaluate("${ .inspectionId }", {"inspectionId": "insp-1"}) == "insp-1"
    assert evaluate("${ .a.b }", {"a": {"b": 2}}) == 2


def test_missing_field_reads_as_none() -> None:
    assert evaluate("${ .nope }", {}) is None


def test_compare_with_a_string() -> None:
    assert evaluate('${ .severity == "safety" }', {"severity": "safety"}) is True
    assert evaluate('${ .severity == "safety" }', {"severity": "routine"}) is False
    assert evaluate('${ .severity != "safety" }', {"severity": "routine"}) is True


@pytest.mark.parametrize(
    "text", ["${ .count > 3 }", "${ .a | length }", '${ .a == "x" and .b == "y" }', "${ 1 }"]
)
def test_anything_else_fails_loudly(text: str) -> None:
    with pytest.raises(UnsupportedExpression):
        evaluate(text, {"count": 5, "a": "x", "b": "y"})


def test_resolve_walks_nested_arguments() -> None:
    args = {"key": "${ .id }", "list": ["${ .id }", 3], "plain": "text"}
    assert resolve(args, {"id": "k1"}) == {"key": "k1", "list": ["k1", 3], "plain": "text"}
