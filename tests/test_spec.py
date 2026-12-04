"""Every template must match the official Serverless Workflow schema; the schema must be the pinned one."""

from __future__ import annotations

import hashlib
from importlib.resources import files
from pathlib import Path

import pytest
import yaml

from guardrail_lab.spec import SCHEMA_FILE, load_workflow, schema_errors

WORKFLOWS = sorted((Path(__file__).parent.parent / "packs").glob("*/workflows/*.yaml"))
PINNED_SHA256 = "df3326da907e17e743e9d9e888839481d1557abdf91c592e74f27506ff523f0b"


def test_schema_is_the_pinned_release() -> None:
    data = (files("guardrail_lab") / "schema" / SCHEMA_FILE).read_bytes()
    assert hashlib.sha256(data).hexdigest() == PINNED_SHA256


def test_there_are_templates() -> None:
    assert [p.name for p in WORKFLOWS] == [
        "facility-inspection.yaml",
        "proposal-response.yaml",
        "restricted-research.yaml",
        "security-alert-triage.yaml",
        "witus-inbox-triage.yaml",
    ]


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.stem)
def test_template_matches_schema(path: Path) -> None:
    doc = load_workflow(path)
    assert doc["document"]["namespace"] == "guardrail-lab"


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.stem)
def test_exactly_one_ai_step(path: Path) -> None:
    # Bounded non-determinism: each template boxes the AI into one named step.
    doc = yaml.safe_load(path.read_text())
    ai = [
        name
        for task in doc["do"]
        for name, body in task.items()
        if (body.get("metadata") or {}).get("lab.kind") == "ai"
    ]
    assert len(ai) == 1


def test_misspelled_task_is_rejected() -> None:
    doc = yaml.safe_load((WORKFLOWS[1]).read_text())
    doc["do"][0] = {"readRfp": {"cal": "lab.read_document"}}
    assert schema_errors(doc)


def test_missing_document_field_is_rejected() -> None:
    doc = yaml.safe_load((WORKFLOWS[0]).read_text())
    del doc["document"]["version"]
    assert schema_errors(doc)


def test_teaching_templates_are_in_the_teaching_pack() -> None:
    from guardrail_lab.spec import pack_of

    assert pack_of("proposal-response") == "teaching"
    assert pack_of("facility-inspection") == "teaching"
    assert pack_of("security-alert-triage") == "teaching"
    assert pack_of("restricted-research") == "teaching"


@pytest.mark.parametrize(
    ("template", "ai_step"),
    [
        ("security-alert-triage", "assessAlerts"),
        ("restricted-research", "answer"),
        ("witus-inbox-triage", "classify"),
    ],
)
def test_new_templates_name_their_one_ai_step(template: str, ai_step: str) -> None:
    from guardrail_lab.spec import ai_steps, load_template

    assert ai_steps(load_template(template)) == [ai_step]


def test_a_template_name_may_live_in_only_one_pack(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from guardrail_lab import spec

    for pack in ("a", "b"):
        (tmp_path / pack / "workflows").mkdir(parents=True)
        (tmp_path / pack / "workflows" / "same.yaml").write_text("document: {}\n")
    monkeypatch.setattr(spec, "PACKS_DIR", tmp_path)
    with pytest.raises(ValueError, match="two packs"):
        spec.template_names()
