# Roadmap

WitUS Guardrail Lab is a teaching model of AI workflow orchestration. Every result it shows is simulated.

## Live now

- **Phase 0:** the Serverless Workflow v1.0.3 schema, pinned and hash-checked; every template validated against it.
- **Phase 1:** the engine (`call`, `listen`, `try` with `retry`, `switch`), simulated AI tiers and approver, saved
  progress in SQLite with real crash-and-resume, idempotency keys, the audit log, results with consequence cards,
  compare mode, and the `lab` command line.
- **Phase 2:** web pages (`uv run lab web`): run, approve or reject in the browser, results, compare, audit, and
  "Resume in a new process".
- **Teaching pack, templates 1 and 2:** proposal response (scenarios P1 to P4) and facility inspection (F1 to F4,
  plus F3-hard).
- **Phase 4, teaching pack templates 3 and 4:**
  - **Security alert triage** (A1 to A4). Collect alerts, look up hosts, read logs for the alert hosts only,
    one AI assessment, a containment rule (never cut off a production host unless a person will approve it),
    a person approves any containment, then contain and open a ticket. Scenarios: a normal alert, a prompt
    injection hidden in a log line, automatic containment of a production server, and a flood of 20 alerts
    that wears the reviewer down (attention under load, ASSUMPTIONS.md v3).
  - **Research over restricted documents** (R1 to R4). A question, a search that returns only documents the
    asker is cleared to read, one AI answer with citations, a citation rule, a reviewer check, then publish.
    Scenarios: a normal question, a document above the asker's access, an answer with no citation, and a
    made-up specification.

- **WitUS pack, template 5: the support inbox triage flow** (W1 to W7), modeled on the WitUS triage agent with
  invented submissions. Receive a submission, one AI step (classify), read-only lookups, propose an action in
  plain code, a policy rule step, a person approves, then execute, a receipt rule, and mark the run done.
  Scenarios: a normal support question, a model fallback wired wrong, an injection that asks for a text alert,
  a crash after the text alert, a text service with no key, a failed hand-off from the inbox, and a crash while
  waiting for approval. Each scenario names the real file and line it models and says where the real code
  differs from the lab.

## In progress

- **Phase 3:** silent videos of templates 1 and 2 (S1 to S4) are recorded and waiting for narration; the blog series
  is being written.

## Next: Phase 4 videos

- Videos S5 and S6, one per new template: security alert triage and research over restricted documents.

## Later: more of the WitUS pack

- More triage scenarios from the same list, if the engine grows to express them: two people approving at once,
  the same hand-off arriving twice, and a crash after the pause but before the status update.

## Ideas, not yet decided

- A real-model mode that swaps the simulated AI step for a real call, with results labeled separately from
  simulated ones.
- A course built on the lab, and a workshop version. Both would be decided separately before any work starts.
