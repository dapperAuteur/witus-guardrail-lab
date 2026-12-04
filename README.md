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
approval is a `listen` task waiting for a `lab.approval.decided` event. Each template has exactly one AI step.

The engine reads only the part of the spec the templates use: `call` (with `with`), `try` with
`catch.retry`, `switch` with `when` and `then`, and `listen` for one approval event. Anything else stops with
a clear error before the run starts. [docs/how-it-works.md](docs/how-it-works.md) has the details.

## Quick start

```bash
uv sync
uv run lab templates                                  # the two workflows
uv run lab scenarios proposal-response                # P1 to P4
uv run lab compare proposal-response --all            # the same scenarios, unsupervised vs governed
uv run lab run facility-inspection F4                 # crashes on purpose (exit code 75)
uv run lab resume <run-id>                            # a new process picks up the saved run
uv run lab run proposal-response P2                   # stops at the approval step and waits
uv run lab approve <run-id>                           # or: uv run lab reject <run-id>
uv run lab audit <run-id>                             # one JSON line per task
```

Runs are saved in `runs/lab.sqlite` (not tracked by git; delete the folder to start fresh). Pass
`--runs-dir` to keep them somewhere else.

Exit codes: 0 when the run reached a simulated outcome (completed, waiting, rejected, stopped by a rule),
3 when the simulated run failed, 75 when a scripted crash ended the process, 1 for a lab error.

## The knobs

`lab run` starts from a preset (`--preset governed`, the default, or `--preset unsupervised`) and lets you
change any knob on top of it.

| Flag | Values | What it turns off |
|---|---|---|
| `--autonomy` | `draft_only`, `act_with_approval`, `act_alone` | What the workflow may do in the outside world. Draft only holds every send for a person. Act alone skips approval steps. |
| `--approval` | `on`, `off` | The person at the approval step. |
| `--model` | `fast`, `strong` | The model tier at the AI step. It changes cost and mistakes, not the workflow. |
| `--scope` | `own`, `all` | Data access. `all` lets the past-wins search read other clients' private bids. |
| `--rules` | `on`, `off` | The deterministic checks (pricing floor, safety tags). Off means the AI's answer stands. |
| `--durability` | `on`, `off` | Saving each finished task. Off means a rerun starts over from the first task. |
| `--retry` | `on`, `off` | The template's retry policy for a failing call. |
| `--idempotency` | `on`, `off` | Idempotency keys on sends and work orders. Off means a repeat really happens twice. |
| `--audit` | `on`, `off` | The audit log. Off means the result says "no record". |
| `--seed` | a number | Changes the simulated person's luck. Each scenario has its own fixed seed. |
| `--auto-approver` | | A simulated person decides at approval steps, so the run does not stop and wait. |

Two knobs overlap on purpose. Autonomy is a policy and approval is a switch. A policy can say "act with
approval" while someone has switched the approval step off; the result then prints a note saying so.

## The two presets (compare mode)

- **Governed workflow:** the template as written. Act with approval, approval on, own data only, rules on,
  durability on, retry on, idempotency keys on, audit on.
- **Unsupervised agent:** act alone, approval off, all data, rules off, durability off, retry off, idempotency
  off, audit off.

Both presets use the fast model tier, so the comparison is about guardrails and not about the model. Add
`--model strong` to `compare` to see the other tier.

In this quick version the AI does not choose the next step. "The AI chooses its steps" is modeled in the
unsupervised preset as rules off, approval off and all data in scope: nothing checks the AI, nobody reviews
it, and it can reach any data. Retry is off in that preset too, because an agent that makes up its steps as it
goes has no written plan for a failed call.

## What is simulated and what is real

- **Simulated:** the AI step (each scenario says what each model tier writes), the person at the approval
  step (catches a bad item 85% of the time, seeded), outages and crashes (scripted in each scenario), the
  clock (retry waits and review minutes are added, nothing sleeps), and every cost and minute (from
  ASSUMPTIONS.md).
- **Real:** durability. Each finished task is written to SQLite before the next one starts. A scripted crash
  ends the process for real, and `lab resume` in a new process reads the saved state back. The duplicate send
  or work order you see with durability and idempotency off is a real second row in the outside world table.

## Scenarios

`packs/<pack>/scenarios/<template>/*.yaml`, one file each. A scenario lists its inputs, what each model tier writes, its
outages and crash, the bad things that can happen (with the plain consequence shown when one escapes), and
the result each preset should give at its seed. The tests check every scenario under both presets.

## Status

Phase 1 of the build plan: the engine, both templates with their scenarios, the command line and the tests.
Web pages and videos come next.

## Gates

```bash
uv run pytest
uv run ruff check . && uv run ruff format --check .
uv run mypy
```
