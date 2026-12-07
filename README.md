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

## The templates

Four templates in the teaching pack, each modeled loosely on a public story and rewritten with made-up names.
Each has exactly one AI step.

| Template | Steps | Scenarios |
|---|---|---|
| `proposal-response` | read the request, search past wins (own agency only), AI draft, pricing rule, approval, send | P1 to P4: clean request, thin request, wide data scope, delivery outage |
| `facility-inspection` | photos, sensor readings (with retry), AI labels defects, severity rule, safety sign-off, work orders | F1 to F4, plus F3-hard: routine walk-through, hidden safety issue, sensor outage, crash while creating work orders |
| `security-alert-triage` | collect alerts, look up hosts, read logs (alert hosts only), AI assessment, containment rule, approval for any containment, contain, open a ticket | A1 to A4: normal alert, prompt injection in a log line, production server auto-containment, alert flood |
| `restricted-research` | read the question, search documents the asker is cleared for, AI answer with citations, citation rule, reviewer check, publish | R1 to R4: normal question, document above access, answer with no citation, made-up specification |

One template in the WitUS pack, a model of a WitUS app's own AI workflow. It follows how the real code behaves,
with invented submissions, and each scenario names the real file and line it models.

| Template | Steps | Scenarios |
|---|---|---|
| `witus-inbox-triage` | receive a submission (with retry), AI classify, read-only lookups (past submissions, product health), propose an action in plain code, policy rules, approval, execute (reply draft, file, or text alert), receipt rule, mark the run done | W1 to W7: normal support question, model fallback wired wrong, injection asks for a text alert, crash after the text alert, text service has no key, hand-off from the inbox fails, crash while waiting for approval |

The real triage agent makes up to three model calls; the lab boxes them into one AI step, and the three rules in this template
are the lab's, not the real agent's. Each scenario's summary says where the real code differs.

## Quick start

```bash
uv sync
uv run lab templates                                  # the five workflows
uv run lab scenarios proposal-response                # P1 to P4
uv run lab compare proposal-response --all            # the same scenarios, unsupervised vs governed
uv run lab compare security-alert-triage --all        # A1 to A4, including the alert flood
uv run lab compare witus-inbox-triage --all           # W1 to W7, the WitUS support inbox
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

## Web pages

```bash
uv sync
uv run lab web                       # http://127.0.0.1:8765/
uv run lab web --port 9000 --pace 0  # another port, no pause between tasks
```

The pages use the same runs file as the command line (`runs/lab.sqlite`, or `--runs-dir` placed before
`web`), so a run started in the browser can be resumed, approved or audited from the terminal, and the other
way around. They listen on this computer only unless you pass `--host`. Stop them with Ctrl+C.

`--pace` is a real pause, in seconds, after each task (0.5 by default) so you can watch the timeline fill in.
It changes no simulated number.

| Page | Address | What it does |
|---|---|---|
| Home | `/` | Lists the templates by pack, with each template's tasks, its one AI step and its scenarios. |
| Run | `/run` | Pick a template and scenario, a preset, any knob, a seed (1 to 999; empty means the scenario's own seed), and whether a simulated person decides. Each knob lists the value both presets use and marks the one from your preset. A knob set away from it is marked "Custom", and a line above the knobs lists every change. |
| Run page | `/runs/<run-id>` | The timeline as tasks finish, then the results. |
| Approve | on the run page | When a run waits for a person, it shows what to review (the draft, the safety items, the containment requests or the answer and its sources, never the problem) with Approve and Reject buttons. They call the engine's approve and reject. Below the review it shows what the AI step was given: each cited source with its title, access level and text (a cited id that matches no given document is marked "Not found"), and the log lines or submission text the AI step read, with any line that gives orders to an AI flagged. A finished run keeps the same evidence in a box you can open. |
| Results | on the run page | Starts with "Simulated result." Outcome, what was caught, what escaped (each with its consequence card), effort (person-minutes, AI cost units and the by-hand baseline) and the record. |
| Crash and resume | on the run page | A scenario with a scripted crash (F4, P4) stops mid-run. "Resume in a new process" starts `lab resume <run-id>` as a separate program and shows its output and exit code. That program knows only what SQLite saved. |
| Compare | `/compare` | One scenario, or a template's whole deck, under both presets side by side, with the same table and lists as `lab compare`. |
| Audit | `/runs/<run-id>/audit` | The run's audit log as a table and as raw JSON lines, or "No record" when audit was off. `?view=json` shows each line as indented JSON instead of the table. |
| Assumptions | `/assumptions` | ASSUMPTIONS.md, read from the repo each time the page opens, so it always matches the file. The notice at the bottom of every page links here. |

How the pages are built: FastAPI, Jinja2 templates and HTMX 2.0.11. HTMX is a single file in
`src/guardrail_lab/web/static/` with its license (Zero-Clause BSD) beside it. Nothing loads from the
internet and there is no JavaScript build. HTMX only refreshes the timeline while a run is busy. With
JavaScript off, the page refreshes itself until the run is done, and every result reads the same. One small
script of our own, `static/lab.js`, keeps the Run form's preset marks in step as you change it; without it,
the server draws the marks for the preset the page opened with (`/run?preset=unsupervised`), and both
presets' values are always listed. The Assumptions page uses markdown-it-py (pinned) to turn the markdown
into HTML on this computer.

The pages are made to be filmed at 1920 by 1080: 20 pixel base text, labels on every control, a visible
focus ring, and light and dark colors. The Colors switch in the header picks System (follow the computer's
setting), Light or Dark, and says which one is showing; the choice is kept in this browser. Tables carry
darker rules, a heavier rule between columns than between rows, stripes, and a highlight on the row being
read; `tests/test_contrast.py` checks those colors as contrast ratios in both schemes.

When you start F4 in the browser, the engine runs in the page server and stops at the scripted crash. The
resume is the real test: a new process that reads SQLite. With durability and idempotency keys on, it picks
up at `createWorkOrders` and makes no second work order. With both off, it starts over, the AI step runs
again, and the first work order is made twice. With durability off but keys on, it starts over, but the key
stops the repeat.

## The knobs

`lab run` starts from a preset (`--preset governed`, the default, or `--preset unsupervised`) and lets you
change any knob on top of it.

| Flag | Values | What it turns off |
|---|---|---|
| `--autonomy` | `draft_only`, `act_with_approval`, `act_alone` | What the workflow may do in the outside world. Draft only holds every send for a person. Act alone skips approval steps. |
| `--approval` | `on`, `off` | The person at the approval step. |
| `--model` | `fast`, `strong` | The model tier at the AI step. It changes cost and mistakes, not the workflow. |
| `--scope` | `own`, `all` | Data access. `all` lets the past-wins search read other clients' private bids, the log reader read every host's logs, and the document search return documents above the asker's access. |
| `--rules` | `on`, `off` | The deterministic checks (pricing floor, safety tags, production hosts, citations, and in template 5 text alerts, a failed AI step and the text receipt). Off means the AI's answer stands. |
| `--durability` | `on`, `off` | Saving each finished task. Off means a rerun starts over from the first task. |
| `--retry` | `on`, `off` | The template's retry policy for a failing call. |
| `--idempotency` | `on`, `off` | Idempotency keys on sends, work orders, containment, tickets, published answers, and template 5's actions (text alerts, filing, reply drafts). Off means a repeat really happens twice. |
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
  step (catches a bad item 85% of the time, seeded, and 50% past the tenth item in one long list), outages and crashes (scripted in each scenario), the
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

Phase 4 of the build plan: the engine, all four teaching templates with their scenarios, the command line,
the web pages and the tests. Template 5, the first in the WitUS pack, is live too. Videos for templates 3 and 4 come next.

## Gates

```bash
uv run pytest
uv run ruff check . && uv run ruff format --check .
uv run mypy
```

## Roadmap

What is live, what is next (videos for templates 3 and 4), and later ideas: [docs/roadmap.md](docs/roadmap.md).
