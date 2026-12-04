"""Compare mode: the same scenarios run under "Unsupervised agent" and "Governed workflow", side by side.

Compare runs everything in one process with the simulated approver. When a scripted crash fires, it resumes
the run right away. The resume reads its state back from SQLite, exactly as `lab resume` in a new process
would, so the numbers match what you get by hand.
"""

from __future__ import annotations

from dataclasses import dataclass

from guardrail_lab.engine import Engine, SimulatedCrash
from guardrail_lab.results import Result, build_result, header
from guardrail_lab.scenarios import Scenario
from guardrail_lab.settings import PRESET_TITLES, PRESETS, Settings, Tier
from guardrail_lab.store import Store


def run_to_end(store: Store, scenario: Scenario, settings: Settings, seed: int | None = None) -> Result:
    run_id = store.new_run(
        scenario.template,
        scenario.id,
        scenario.seed if seed is None else seed,
        settings.model_dump_json(),
        True,
    )
    for _ in range(3):  # a scripted crash fires once per run, so one resume is enough; 3 is a safety cap
        try:
            Engine(store, run_id).go()
            break
        except SimulatedCrash:
            continue
    return build_result(store, run_id)


@dataclass
class Row:
    scenario: Scenario
    results: dict[str, Result]  # preset name -> result


def compare(
    store: Store, scenarios: list[Scenario], model: Tier | None = None, seed: int | None = None
) -> list[Row]:
    rows = []
    for scenario in scenarios:
        results = {}
        for name, preset in PRESETS.items():
            settings = preset.model_copy(update={"model": model}) if model else preset
            results[name] = run_to_end(store, scenario, settings, seed)
        rows.append(Row(scenario, results))
    return rows


def render_compare(template: str, rows: list[Row]) -> str:
    names = list(PRESETS)
    first = rows[0].results[names[0]]
    width = max(len(f"{r.scenario.id} {r.scenario.title}") for r in rows) + 2
    cell = "{:<10}{:>7}{:>8}{:>8}{:>6}{:>10}"

    def cells(r: Result | None) -> str:
        if r is None:
            return cell.format("Outcome", "Caught", "Escaped", "Person", "AI", "Record")
        record = "none" if r.audit_lines is None else f"{r.audit_lines} lines"
        values = (
            r.run.status,
            len(r.caught),
            len(r.escaped),
            f"{r.person_minutes:g}m",
            f"{r.ai_units:g}u",
            record,
        )
        return cell.format(*values)

    lines = header()
    lines.append(f"Compare: {template}, {len(rows)} scenarios, model tier {first.settings.model.value}")
    lines.append("")
    lines.append(" " * width + " | ".join(f"{PRESET_TITLES[n]:<49}" for n in names).rstrip())
    lines.append(f"{'Scenario':<{width}}" + " | ".join(cells(None) for _ in names))
    for row in rows:
        label = f"{row.scenario.id} {row.scenario.title}"
        lines.append(f"{label:<{width}}" + " | ".join(cells(row.results[n]) for n in names))
    totals = []
    for n in names:
        rs = [row.results[n] for row in rows]
        totals.append(
            cell.format(
                "",
                sum(len(r.caught) for r in rs),
                sum(len(r.escaped) for r in rs),
                f"{sum(r.person_minutes for r in rs):g}m",
                f"{sum(r.ai_units for r in rs):g}u",
                "",
            )
        )
    lines.append((f"{'Total':<{width}}" + " | ".join(totals)).rstrip())
    by_hand = sum(row.results[names[0]].manual_minutes for row in rows)
    lines.append(
        f"By hand, the same {len(rows)} jobs: {by_hand} person-minutes."
        " m = person-minutes, u = AI cost units."
    )
    for n in names:
        lines.append("")
        lines.append(f"{PRESET_TITLES[n]}, what escaped:")
        escaped = [(row.scenario.id, f) for row in rows for f in row.results[n].escaped]
        lines += [f"  {sid} {f.label}: {f.consequence}" for sid, f in escaped] or ["  nothing"]
        caught = [(row.scenario.id, f) for row in rows for f in row.results[n].caught]
        if caught:
            lines.append(f"{PRESET_TITLES[n]}, what was caught:")
            lines += [f"  {sid} {f.label}: by {f.by} at step {f.step}" for sid, f in caught]
    return "\n".join(lines)
