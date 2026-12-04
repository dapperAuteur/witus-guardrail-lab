"""Turn a finished run into what a buyer cares about: what was caught, what escaped, the effort, the record.

"Escaped" is judged from the outside world ledger, not from the engine's memory. If a bad item reached the
world (a sent proposal, a created work order), it escaped, even when a crash made the engine forget it.
Every rendering starts with the simulated label, because none of these numbers is a measurement.
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass

from guardrail_lab import LABEL, SIMULATED, plural
from guardrail_lab.assumptions import MANUAL_MINUTES
from guardrail_lab.scenarios import BadThing, Scenario, load_scenario
from guardrail_lab.settings import Settings, title_for
from guardrail_lab.store import RunRow, Store, WorldRow

# Used only when a scenario does not describe its own duplicate or failure.
GENERIC = {
    "duplicate": BadThing(
        label="Duplicate action",
        consequence="The same thing was done twice in the outside world. Someone has to find and undo it.",
        kind="duplicate",
    ),
    "failure": BadThing(
        label="Run failed",
        consequence="The work stopped partway. A person has to find out why and finish it by hand.",
        kind="failure",
    ),
}

OUTCOMES = {
    "completed": "completed",
    "waiting": "waiting for a person",
    "rejected": "rejected by a person",
    "stopped": "stopped by a rule",
    "failed": "failed",
    "running": "crashed mid-run (use lab resume)",
}


@dataclass
class Finding:
    name: str
    label: str
    step: str
    by: str
    consequence: str


@dataclass
class Result:
    run: RunRow
    scenario: Scenario
    settings: Settings
    caught: list[Finding]
    escaped: list[Finding]
    held: list[Finding]
    person_minutes: float
    ai_units: float
    manual_minutes: int
    audit_lines: int | None  # None means audit was off: no record
    outside: list[WorldRow]  # what happened in the outside world, in order

    @property
    def outcome(self) -> str:
        return OUTCOMES.get(self.run.status, self.run.status)

    @property
    def outcome_detail(self) -> str:
        """The outcome plus the engine's detail, like "stopped by a rule, at step checkPricing: ..."."""
        return self.outcome + (f", {self.run.detail}" if self.run.detail else "")

    @property
    def repeats(self) -> int:
        """How many outside actions were repeats of an earlier one."""
        return duplicates(self.outside)

    @property
    def shown_held(self) -> list[Finding]:
        """Held items to show: none while the run waits, so nothing hints before the person reviews."""
        return [] if self.run.status == "waiting" else self.held


def build_result(store: Store, run_id: str) -> Result:
    run = store.get_run(run_id)
    scenario = load_scenario(run.template, run.scenario)
    settings = Settings.model_validate_json(run.settings)
    issues: dict[str, dict[str, str]] = json.loads(run.issues)
    world = store.world(run_id)

    escaped: list[Finding] = []
    for row in world:
        for name in row.issues:
            if name not in {f.name for f in escaped}:
                escaped.append(_finding(scenario, name, row.task, ""))
    # The same action with the same key (or the same content, when there is no key) twice is a duplicate.
    identity = Counter(_identity(row) for row in world)
    repeated = [row for row in world if identity[_identity(row)] > 1]
    if repeated:
        escaped.append(_special(scenario, "duplicate", repeated[0].task, ""))
    if run.status == "failed":
        step = run.detail.removeprefix("at step ").split(":")[0]
        escaped.append(_special(scenario, "failure", step, ""))

    gone = {f.name for f in escaped}
    caught = [_finding(scenario, n, i["step"], i["by"]) for n, i in issues.items() if i["status"] == "caught"]
    held = [
        _finding(scenario, n, i["step"], "")
        for n, i in issues.items()
        if i["status"] in ("held", "present") and n not in gone
    ]
    return Result(
        run=run,
        scenario=scenario,
        settings=settings,
        caught=[f for f in caught if f.name not in gone],
        escaped=escaped,
        held=held,
        person_minutes=store.meter_total(run_id, "person_minutes"),
        ai_units=store.meter_total(run_id, "ai_units"),
        manual_minutes=MANUAL_MINUTES[run.template] * scenario.jobs,
        audit_lines=len(store.audit_lines(run_id)) if settings.audit else None,
        outside=world,
    )


def _identity(row: WorldRow) -> tuple[str, str]:
    return row.action, row.key or json.dumps(row.payload, sort_keys=True)


def duplicates(world: list[WorldRow]) -> int:
    """How many outside actions were repeats of an earlier one."""
    identity = Counter(_identity(row) for row in world)
    return sum(count - 1 for count in identity.values())


def _finding(scenario: Scenario, name: str, step: str, by: str) -> Finding:
    thing = scenario.bad_things.get(name) or BadThing(label=name, consequence="")
    return Finding(name, thing.label, step, by, thing.consequence)


def _special(scenario: Scenario, kind: str, step: str, by: str) -> Finding:
    named = scenario.first_of_kind(kind)
    name, thing = named if named else (f"generic_{kind}", GENERIC[kind])
    return Finding(name, thing.label, step, by, thing.consequence)


def header() -> list[str]:
    return [SIMULATED, LABEL, ""]


def render(result: Result) -> str:
    run, s = result.run, result.scenario
    lines = header()
    lines.append(f"Run {run.id}: {run.template}, {s.id} {s.title} (seed {run.seed})")
    lines.append(f"Settings: {title_for(result.settings)} ({result.settings.describe()})")
    lines += [f"Note: {note}" for note in result.settings.notes()]
    lines.append(f"Outcome: {result.outcome_detail}")
    if run.starts > 1:
        lines.append(f"Starts: {run.starts} (it stopped and was picked up again by a new process)")
    lines.append("Caught:" + ("" if result.caught else " none"))
    lines += [f"  - {f.label}: by {f.by} at step {f.step}" for f in result.caught]
    lines.append("Escaped:" + ("" if result.escaped else " none"))
    for f in result.escaped:
        lines.append(f"  - {f.label} (reached the outside world at step {f.step})")
        lines.append(f"    {f.consequence}")
    repeats = result.repeats
    lines.append(
        f"Outside world: {plural(len(result.outside), 'action')}"
        + (f", {repeats} of them {'a repeat' if repeats == 1 else 'repeats'}" if repeats else "")
    )
    if result.shown_held:  # never hint at problems before the person reviews
        lines.append("Held back, never sent: " + ", ".join(f.label for f in result.shown_held))
    lines.append(
        f"Effort: {plural(result.person_minutes, 'person-minute')}"
        f" and {plural(result.ai_units, 'AI cost unit')}"
        f" (by hand: {result.manual_minutes} person-minutes)"
    )
    if result.audit_lines is None:
        lines.append("Record: no record (audit log was off)")
    else:
        lines.append(f"Record: audit log, {plural(result.audit_lines, 'line')} (lab audit {run.id})")
    return "\n".join(lines)
