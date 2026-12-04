# WitUS Guardrail Lab

**A teaching model of AI workflow orchestration.** Every result it shows is **simulated** (see
[ASSUMPTIONS.md](ASSUMPTIONS.md)). It is not affiliated with any company and does not copy any product.

## What it is for

A small lab for learning why companies put guardrails around AI workflows: human approval steps, AI confined to
named steps, runs that survive a crash, limits on what data each step sees, and an audit trail. You run a
realistic workflow, turn a guardrail off, and see what gets caught, what slips through, and what it costs.

## The open standard underneath

Workflows are written in the **CNCF Serverless Workflow DSL**, an open specification, pinned to release
**v1.0.3**. The official JSON Schema is vendored in `src/guardrail_lab/schema/` (Apache 2.0, see its NOTICE)
and every template is validated against it in the tests. The lab's AI steps and approvals are its own simple
conventions on top of the spec: an AI step is a `call` task with `metadata: {lab.kind: ai}`, and a human
approval is a `listen` task waiting for a `lab.approval.decided` event.

## Status

Phase 0 of the build plan: templates 1 (proposal response) and 2 (facility inspection) are written and
validated; the engine, web pages and videos come next.

## Quick start

```bash
uv sync
uv run pytest           # templates match the official schema; the schema is the pinned release
uv run ruff check . && uv run mypy
```
