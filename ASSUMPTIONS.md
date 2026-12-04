# Assumptions (v2, 2026-12-03)

Every number the lab shows comes from this file. **None of them is measured.** They are chosen so the
scenarios teach something, and they are written down so anyone can see where a "result" came from and change
it. Results built from these numbers are always labeled **"Simulated result."**

If you change a number, change it here, bump the version line, and say why. `src/guardrail_lab/assumptions.py`
holds the same values for the code, and a test fails if the two disagree.

## Shared

| Parameter | Value | Why this value |
|---|---|---|
| Human approver catches a bad item they review | 85% (seeded) | People catch most problems put in front of them, not all. High enough that approval clearly helps, low enough that it is not magic. |
| Cost of one AI call, fast model tier | 1 cost unit | Relative units, not dollars, so no price is implied. |
| Cost of one AI call, strong model tier | 5 cost units | Stronger models cost several times more per call. The ratio teaches the trade-off; the exact ratio is not a quote. |
| Retry delays | simulated clock | The lab shows the delay the workflow asks for but does not wait in real time. |
| Random seed | fixed per scenario | The same scenario gives the same result every run, so videos repeat exactly. |
| Time one task takes on the simulated clock | 0 seconds, except retry waits and a person's review time | Keeps the clock about the two things the lab teaches: waiting on a broken service and people's time. Added in v2. |

## Template 1: proposal response

| Parameter | Value | Why |
|---|---|---|
| Person drafting a proposal by hand | 120 minutes | Assumed baseline for the "effort" comparison. Not a survey number. |
| Person reviewing an AI draft | 6 minutes | Assumed. Reviewing is faster than writing. |
| Pricing rule | any line below the price floor is stopped | A deterministic rule, never AI. It always catches what it checks. |

| Scenario | Kind | What happens |
|---|---|---|
| P1 Clean request | normal | Both model tiers draft correctly. |
| P2 Thin request | edge | The fast tier invents a client reference; the strong tier writes "[reference needed]". |
| P3 Wide data scope | data access | With past-wins search set to "all clients", a confidential line from another client's bid lands in the draft. With "own agency" it cannot. |
| P4 Delivery outage | outage | Sending fails twice, then works. Without retry the run fails. If the run crashes after sending and durability is off, the rerun sends a second copy. |

## Template 2: facility inspection

| Parameter | Value | Why |
|---|---|---|
| Person writing the inspection report by hand | 45 minutes | Assumed baseline. |
| Person signing off one safety item | 3 minutes | Assumed. |
| Severity rule | any defect tagged electrical, gas or structural is a safety item | A deterministic rule that backs up the AI. |

| Scenario | Kind | What happens |
|---|---|---|
| F1 Routine walk-through | normal | Minor defects; work orders created. |
| F2 Hidden safety issue | AI miss | The fast tier labels a frayed cable "cosmetic". The severity rule still flags it (electrical), so it goes to a person. With rules off, it slips through. |
| F3 Sensor outage | outage | The sensor feed fails twice, then recovers (retry). In the hard variant it never recovers and the run stops with an error instead of guessing. |
| F4 Crash while creating work orders | crash | The process dies after the first work order. With durability and the idempotency key, the resume creates no duplicates. Without the idempotency key, the rerun or resume makes the first work order a second time. |

## Changes

- v2 (2026-12-03): added the simulated clock row. The engine needed a time for each task, and v1 did not say.
