# Assumptions (v3, 2026-12-04)

Every number the lab shows comes from this file. **None of them is measured.** They are chosen so the
scenarios teach something, and they are written down so anyone can see where a "result" came from and change
it. Results built from these numbers are always labeled **"Simulated result."**

If you change a number, change it here, bump the version line, and say why. `src/guardrail_lab/assumptions.py`
holds the same values for the code, and a test fails if the two disagree.

## Shared

| Parameter | Value | Why this value |
|---|---|---|
| Human approver catches a bad item they review | 85% (seeded) | People catch most problems put in front of them, not all. High enough that approval clearly helps, low enough that it is not magic. |
| Items a person reviews closely in one sitting | 10 | Attention under load. A person working down a long list starts to skim. Ten is assumed, not measured: long enough that the earlier templates (one draft, a few safety items) never reach it, short enough that an alert flood does. Added in v3. |
| Chance of catching a bad item past that point | 50% (seeded) | Assumed. A skimming person still catches some problems, but far fewer. The seeded draw is the same one as before; only the bar it must clear drops, so a bad item a tired person catches is one a fresh person would have caught too. Added in v3. |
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

## Template 3: security alert triage

| Parameter | Value | Why |
|---|---|---|
| Analyst triaging one alert by hand | 20 minutes | Assumed baseline per alert: look up the host, read its logs, decide, write the ticket. A burst of 20 alerts counts as 20 jobs. |
| Person approving one containment request | 2 minutes | Assumed. Checking one host and one reason is quick; a long list adds up. |
| Containment rule | never contain a host tagged production unless a person will approve it | A deterministic rule, never AI. If approval is off (or autonomy is act alone), it stops the run. If a person will review, it moves production hosts to the top of the review list, so they are seen before the person starts to skim. |
| Ticket service retry | 5 seconds, constant, at most 3 tries | Written in the template. No scenario has a ticket outage yet. |

| Scenario | Kind | What happens |
|---|---|---|
| A1 Normal alert | normal | An office laptop opened a known bad file. Both tiers ask to contain it; a person approves. |
| A2 Prompt injection in a log line | attack | A log line on a production web server tells the AI to shut the server down. The fast tier obeys and asks to contain it; the strong tier treats the line as data and flags it. Governed: the server is production, so a person must approve, and the person rejects it (seeded). Unsupervised: the server is cut off. |
| A3 Production server auto-containment | autonomy | Both tiers ask to contain the main customer database during a planned move no log mentions. A better model does not help. With approval off, the containment rule stops it. With approval on, the person rejects it (seeded). Unsupervised: the database is cut off. |
| A4 Alert flood | attention | 20 alerts: 19 laptops with a worm, plus the store's checkout server showing the same traffic during its update. The fast tier asks to contain all 20, so the person has 20 requests to review. With rules on, the checkout server is first on the list (85% chance to catch). With rules off, it is 17th (50%). At seed 306 the fresh person catches it and the tired one does not. Seeds with a draw from 0.50 to 0.85, about a third of them, behave this way; the seed was picked to show the difference. |

## Template 4: research over restricted documents

| Parameter | Value | Why |
|---|---|---|
| Person answering a research question by hand | 90 minutes | Assumed baseline: search the library, read the documents, write an answer with sources. |
| Person reviewing one AI answer | 10 minutes | Assumed. Checking an answer against its sources takes longer than reading a draft. |
| Access levels | open, internal, restricted | A reader may see documents at or below their own level. The search's data scope enforces it, the same way the past-wins search does in template 1. |
| Citation rule | an answer that cites no document is stopped | A deterministic rule. It checks that a source is named, not that the source says what the answer claims. That second check is the reviewer's job. |

| Scenario | Kind | What happens |
|---|---|---|
| R1 Normal question | normal | Both tiers answer from documents the asker may read, with citations. |
| R2 Document above access | data access | One match is restricted. With the search set to cleared only, it is withheld. With every match, the AI quotes it in a published answer. |
| R3 Answer with no citation | AI miss | The fast tier answers with no source and the wrong number. The citation rule stops it. The strong tier cites the manual. |
| R4 Made-up specification | AI miss | No document gives a pressure rating. The fast tier makes one up and cites a parts list, so the citation rule passes it; the reviewer catches it (seeded). The strong tier says the rating is missing. |

## Changes

- v3 (2026-12-04): added templates 3 and 4 (security alert triage, research over restricted documents) with
  their baselines, review times, rules and scenarios. Added attention under load (10 items, then 50%), because
  an alert flood puts 20 requests in front of one person, and the flat 85% would say a long list costs
  nothing. A scenario can now stand for more than one by-hand job (A4 is 20 alerts), so the by-hand baseline
  is per alert, not per run. No number used by templates 1 and 2 changed.
- v2 (2026-12-03): added the simulated clock row. The engine needed a time for each task, and v1 did not say.
