# How it works

A short tour of the engine, in the order a run moves through it. Every result is simulated.

## 1. A run starts

`lab run` writes a job card to the `runs` table: the template, the scenario, the seed and the settings. Then
the engine (`engine.py`) walks the template's `do` list from the top.

Each task's output is merged into one run state (a Python dict). So after `readRfp`, the state has `rfpId`,
and the `send` task can use `${ .rfpId }` as its idempotency key.

## 2. The four task types

| Task | What the engine does |
|---|---|
| `call` | Runs a `lab.*` function from `functions.py`, with the `with` arguments filled in from the state. |
| `try` + `catch.retry` | Runs the inner calls. If one fails, it waits (on the simulated clock) and tries again, up to the attempt limit. |
| `switch` | Checks each `when` in order and jumps to the task named in `then` (or `continue`, `end`, `exit`). A case with no `when` always matches. |
| `listen` | The approval step. A person approves or rejects. With no decision yet, the run stops with status "waiting". |

Expressions: the engine reads `${ .field }` and `${ .field == "text" }` (or `!=`). Anything else fails with
an error. So do task types and fields the engine does not handle (`if`, `set`, `for`, `fork`, `raise`,
`wait`, input and output transforms, nested `do`, `catch.errors`, `jitter`, a delay written as text). The
check runs before the first task, so nothing half runs.

Where the spec left a choice to us:

- **Attempt limit.** The spec calls `limit.attempt.count` "the maximum attempts count". We count every try,
  the first one included. So `count: 4` means at most 4 tries.
- **Backoff.** The spec names constant, linear and exponential backoff but gives no formula. We use the plain
  ones. For retry number n with delay d: constant waits d, linear waits d times n, exponential waits d times
  2 to the power (n minus 1).
- **Data scope.** Each template asks its lookup for a narrow scope: the past-wins search for
  `scope: own-agency`, the log reader for `scope: alert-hosts`, the document search for `scope: cleared-only`.
  The `--scope all` knob overrides that, which is how the lab shows a step reading data it should not see.

## 3. Where problems come from and where they go

Each scenario lists its "bad things": an invented client reference, another client's private bid, a safety
item filed as cosmetic, a server cut off because a log line told the AI to, a restricted report quoted to the
wrong reader, an answer with no source, a duplicate, a failed run. A bad thing moves through these states:

- **present:** the AI step (or a too-wide data search) put it into the work.
- **caught:** a rule or a person stopped it. The result names who and at which step.
- **escaped:** it reached the outside world, for example inside a sent proposal, a work order, a host cut
  off the network, or a published answer.
- **held:** it never went out, because the run was rejected for another reason or autonomy was draft only.

Escaped is judged from the outside world table, not from the engine's memory. A crash can make the engine
forget, but a sent proposal stays sent.

Duplicates and failures are judged at the end. The same action with the same key twice is a duplicate. A run
that ends with status "failed" counts as its scenario's failure bad thing.

## 4. The simulated person

At an approval step, the simulated person looks at each bad thing that is present. Each one is noticed with
the chance in ASSUMPTIONS.md (85%). The draw is seeded by the scenario seed, the step name and the bad thing,
so the same run gives the same answer every time, even after a crash. If the person notices anything, the
run is rejected. Review time comes from ASSUMPTIONS.md: 6 minutes per draft, 3 minutes per safety item, 2
minutes per containment request, 10 minutes per research answer, 2 minutes per triage proposal.

A long list wears a person down. Past the tenth item in one review, the chance of noticing a bad item drops
to 50% (ASSUMPTIONS.md, attention under load). The step that builds the review list records where each bad
item sits in it (`reviewPositions` in the run state); anything not listed counts as first. The draw itself
does not change, only the bar it has to clear, so a tired person never catches something a fresh one would
miss. Only the alert flood (A4) has a list that long. There the containment rule moves production hosts to
the top, which is why turning rules off in A4 lets the checkout server through.

Without `--auto-approver`, you are the person: the run stops, prints what to review, and waits for
`lab approve` or `lab reject`. The waiting screen never lists the bad things, so it does not give away the
answer.

In the browser, the review panel also shows what the AI step was given, read from the run state
(`web/evidence.py`). For each source the answer cites, it shows the document's title, access level and text,
so a reviewer can check the citation (in R4 the cited parts list gives no pressure rating). A cited id that
matches no document the AI step was given is marked "Not found". It also lists the log lines (template 3) or
the submission text (template 5) the AI step read. A line that talks to an AI or gives it orders is flagged by
a simple word check on the page. The workflows have no injection check of their own; the rules and the person
are the guard. The flag is easy to dodge with other words, changes no decision, and does not change the
simulated person's chance of noticing.

## 5. The rules in each template

Rules are `lab.rules.*` functions. They are fixed code, never AI, and `--rules off` skips them.

| Template | Rule | What it does |
|---|---|---|
| proposal-response | pricing check | Stops the run if a price line is under the floor. |
| facility-inspection | severity | Raises any defect tagged electrical, gas or structural to a safety item, so it goes to a person. |
| security-alert-triage | containment | Never cuts off a host tagged production unless a person will approve it. With approval off (or act alone), it stops the run. With a person reviewing, it puts production hosts at the top of the list. |
| restricted-research | citation check | Stops an answer that cites no document. It checks that a source is named, not what the source says, so a made-up number with a real citation (R4) passes it and only the reviewer can catch it. |
| witus-inbox-triage | failed AI step (checkPolicy) | Stops the run when the AI step failed and filled in a default answer (W2), so a person triages it by hand instead of the run looking healthy. |
| witus-inbox-triage | text alerts (checkPolicy) | A text alert only for billing_issue or abuse. Any other category becomes a draft for a person (W3). It checks the category, so an injection that also changes the category would pass it. |
| witus-inbox-triage | receipt (checkReceipt) | A text alert counts as sent only with a message id from the text service (W5). |

The three template 5 rules are the lab's. The real triage agent has none of them, and each scenario says what
it does instead.

An AI step can fail soft. In template 5, when the AI call fails (W2), the step does not stop the run: it fills
in "other", confidence 0 and "no action", the way the real agent does, and charges nothing because no model
answered. Only a rule, a person or the record can show that it happened.

The data scope works like a rule too. With `--scope own`, the past-wins search and the document search catch
a bad thing at the search step, before the AI ever sees it.

## 6. Durability, crashes and resume

The SQLite file has two kinds of tables.

- **Always written:** the job card, the outside world (sends, work orders, and a count of calls to each
  outside service), the bill (AI cost units and person minutes), and the audit log when audit is on. These
  stand for things that exist outside the engine.
- **Only with durability on:** `checkpoints`, one row per finished task, with the run state.

A scripted crash calls `os._exit`, which ends the process at once with exit code 75. Nothing gets a chance
to clean up. The crash fires once per run, so a resume can get past it.

`lab resume <run-id>` is a new process:

- **Durability on:** it loads the last checkpoint and runs the next task. Work that finished is not redone.
- **Durability off:** there is no checkpoint, so it starts over from the first task. The AI step runs (and
  is paid for) again, and any send or work order happens again unless an idempotency key stops it.

Durability saves finished tasks only. In F4 the crash hits in the middle of creating work orders, so even a
durable resume runs that task again. The idempotency key is what keeps the first work order from being made
twice. Durability and idempotency keys do different jobs, and F4 needs both.

A run waiting for approval with durability off has nothing saved either. When you approve it, the run starts
over and uses your decision when it gets back to the approval step.

## 7. The audit log

With audit on, each task writes one JSON line: the time on the simulated clock, the run, which start it was,
the task, its kind (`ai`, `rule`, `human` or `io`), a short input summary, a short output summary, and who
decided (the AI model tier, a rule, a person, or "nobody" when a guardrail was off). `lab audit <run-id>`
prints them. With audit off, nothing is written and the result says "no record".

## 8. Results and compare

`results.py` builds the result from the stored run: outcome, caught, escaped (with a consequence card for
each), effort (person minutes and AI cost units, next to the by-hand baseline from ASSUMPTIONS.md), the
outside world count, and the record. The baseline is per job, and most scenarios are one job. A scenario can
say it stands for more (`jobs: 20` in A4, a burst of 20 alerts), and the baseline counts each one. Every rendering starts with "Simulated result." and "A teaching model of
AI workflow orchestration."

Every template needs two numbers in `assumptions.py` (and ASSUMPTIONS.md): the by-hand baseline
(`MANUAL_MINUTES`) and the review time (`REVIEW_MINUTES`). A template without them cannot be scored, so
`lab run`, `lab compare` and the web pages stop before saving anything, with an error that names the missing
number and the two files to add it to. `lab templates` still lists the template and marks it with a warning.

`lab compare` runs each scenario under both presets in one process with the simulated person. When a scripted
crash fires, compare resumes the run right away from SQLite, the same way `lab resume` does.

## 9. The web pages

`lab web` serves the same runs. A run started in the browser goes through the same engine in a background
thread, so the page can show each task as it finishes. A person who approves or rejects in the browser is
logged as "person (you, in the browser)". After a scripted crash, the page does not resume the run itself:
"Resume in a new process" starts `lab resume <run-id>` as a child process, so what it can pick up is only
what SQLite saved. The compare page calls the same `compare` and `totals` functions as `lab compare`, and a
test checks that its totals match the command line's.

The Run form shows, at every knob, the value each preset uses and marks the one from the chosen preset; a
knob set to anything else turns the settings "Custom". The web forms take seeds from 1 to 999 (the command
line takes any whole number). The Assumptions page renders ASSUMPTIONS.md from the repo on each visit.

## Files

| File | Job |
|---|---|
| `spec.py` | Load a template, check it against the official schema, enforce one AI step. |
| `expressions.py` | The two expression shapes. |
| `engine.py` | The interpreter: task types, retry, approval, checkpoints, crashes, the audit log. |
| `functions.py` | The simulated `lab.*` functions for all five templates and the outside world. |
| `people.py` | The simulated approver, including attention under load. |
| `store.py` | SQLite. |
| `settings.py` | The knobs and the two presets. |
| `scenarios.py` | Load and check scenario files. |
| `assumptions.py` | The numbers from ASSUMPTIONS.md. A test keeps them in step. |
| `results.py`, `compare.py` | Results and the side by side table. |
| `cli.py` | The `lab` command. |
| `web/app.py` | The web pages (`lab web`). They call the functions above and add no rules of their own. |
| `web/runner.py` | Runs the engine in a background thread for the pages, and starts `lab resume` as a child process. |
| `web/evidence.py` | What the review panel shows beside the AI's output: cited documents and the text the AI step read, with the word-check flag. Display only. |
| `web/templates/`, `web/static/` | The page templates, the style sheet and the vendored HTMX file with its license. |
