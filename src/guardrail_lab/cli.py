"""The `lab` command. Plain output, one line per task, so a terminal recording reads well.

Exit codes: 0 when the run reached any simulated outcome (completed, waiting, rejected, stopped by a rule),
3 when the simulated run failed, 75 when a scripted crash killed the process, 1 for a lab error.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from guardrail_lab import LABEL
from guardrail_lab.assumptions import check_numbers, missing_numbers
from guardrail_lab.compare import compare, render_compare
from guardrail_lab.engine import CRASH_EXIT_CODE, Engine, Event, clock_text
from guardrail_lab.results import build_result, render
from guardrail_lab.scenarios import load_scenario, load_scenarios
from guardrail_lab.settings import (
    PRESETS,
    SWITCHES,
    Autonomy,
    Scope,
    Settings,
    Tier,
    settings_for,
    title_for,
)
from guardrail_lab.spec import REPO_ROOT, ai_steps, load_template, pack_of, template_names
from guardrail_lab.store import Store

FAILED_EXIT_CODE = 3


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    store = Store(Path(args.runs_dir) / "lab.sqlite")
    try:
        code: int = args.handler(args, store)
        return code
    except (KeyError, ValueError) as err:
        print(f"Error: {err.args[0] if err.args else err}", file=sys.stderr)
        return 1
    finally:
        store.close()


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="lab", description=f"WitUS Guardrail Lab. {LABEL} Every result is simulated."
    )
    p.add_argument(
        "--runs-dir", default=str(REPO_ROOT / "runs"), help="where the SQLite file lives (default: runs/)"
    )
    sub = p.add_subparsers(required=True, metavar="command")

    sub.add_parser("templates", help="list the workflow templates").set_defaults(handler=cmd_templates)

    s = sub.add_parser("scenarios", help="list a template's scenarios")
    s.add_argument("template")
    s.set_defaults(handler=cmd_scenarios)

    r = sub.add_parser("run", help="run one scenario")
    r.add_argument("template")
    r.add_argument("scenario")
    r.add_argument("--preset", choices=list(PRESETS), default="governed")
    r.add_argument("--autonomy", choices=[a.value for a in Autonomy])
    r.add_argument("--model", choices=[t.value for t in Tier])
    r.add_argument("--scope", choices=[s.value for s in Scope])
    for name in SWITCHES:
        r.add_argument(f"--{name}", choices=["on", "off"])
    r.add_argument("--seed", type=int, help="override the scenario's seed")
    r.add_argument(
        "--auto-approver", action="store_true", help="a simulated person decides at approval steps"
    )
    r.set_defaults(handler=cmd_run)

    for name, handler, text in (
        ("resume", cmd_resume, "continue a crashed or failed run in this new process"),
        ("approve", cmd_approve, "approve a run that is waiting for a person"),
        ("reject", cmd_reject, "reject a run that is waiting for a person"),
        ("audit", cmd_audit, "print a run's audit log, one JSON line per task"),
    ):
        c = sub.add_parser(name, help=text)
        c.add_argument("run_id")
        c.set_defaults(handler=handler)

    c = sub.add_parser("compare", help="run scenarios under both presets, side by side")
    c.add_argument("template")
    c.add_argument("scenario", nargs="?")
    c.add_argument("--all", action="store_true", help="every scenario for the template")
    c.add_argument("--model", choices=[t.value for t in Tier], help="model tier for both presets")
    c.add_argument("--seed", type=int)
    c.set_defaults(handler=cmd_compare)

    w = sub.add_parser("web", help="start the web pages (default http://127.0.0.1:8765)")
    w.add_argument("--host", default="127.0.0.1", help="address to listen on (default: this computer only)")
    w.add_argument("--port", type=int, default=8765)
    w.add_argument(
        "--pace",
        type=float,
        default=0.5,
        help="real seconds to pause after each task so you can watch the timeline (default 0.5; 0 = none)",
    )
    w.set_defaults(handler=cmd_web)
    return p


def settings_from(args: argparse.Namespace) -> Settings:
    return settings_for(
        args.preset,
        autonomy=args.autonomy,
        model=args.model,
        scope=args.scope,
        switches={name: getattr(args, name) for name in SWITCHES},
    )


# Commands --------------------------------------------------------------------------------------------------


def cmd_templates(args: argparse.Namespace, store: Store) -> int:
    for name in template_names():
        doc = load_template(name)
        tasks = [n for t in doc["do"] for n in t]
        line = (
            f"[{pack_of(name)}] {name}: {len(tasks)} tasks ({', '.join(tasks)}); AI step: {ai_steps(doc)[0]}"
        )
        missing = missing_numbers(name)
        if missing:  # it loads, but `lab run` would stop: say so here instead of failing later
            line += (
                f"  WARNING: cannot run yet, no effort numbers ({', '.join(missing)})."
                " Add them to src/guardrail_lab/assumptions.py and ASSUMPTIONS.md."
            )
        print(line)
    return 0


def cmd_scenarios(args: argparse.Namespace, store: Store) -> int:
    load_template(args.template)
    for s in load_scenarios(args.template):
        print(f"{s.id:<8} {s.kind:<12} {s.title}")
        print(f"         {s.summary}")
    return 0


def cmd_run(args: argparse.Namespace, store: Store) -> int:
    load_template(args.template)
    check_numbers(args.template)  # before the run is saved, so a template with no numbers leaves no half run
    scenario = load_scenario(args.template, args.scenario)
    settings = settings_from(args)
    seed = scenario.seed if args.seed is None else args.seed
    run_id = store.new_run(args.template, scenario.id, seed, settings.model_dump_json(), args.auto_approver)
    print(f"{LABEL}")
    print(f"Run {run_id}: {args.template}, {scenario.id} {scenario.title} (seed {seed})")
    print(f"Settings: {title_for(settings)} ({settings.describe()})")
    return _drive(store, run_id)


def cmd_resume(args: argparse.Namespace, store: Store) -> int:
    run = store.get_run(args.run_id)
    if run.status == "waiting":
        print(f"Run {run.id} is waiting for a person. Use: lab approve {run.id}  or  lab reject {run.id}")
        return 0
    if run.status not in ("running", "failed"):
        print(f"Run {run.id} already finished ({run.status}). Nothing to resume.")
        return 0
    print(f"Resuming run {run.id} in a new process.")
    return _drive(store, run.id)


def cmd_approve(args: argparse.Namespace, store: Store) -> int:
    return _decide(store, args.run_id, "approve")


def cmd_reject(args: argparse.Namespace, store: Store) -> int:
    return _decide(store, args.run_id, "reject")


def cmd_audit(args: argparse.Namespace, store: Store) -> int:
    run = store.get_run(args.run_id)
    if not Settings.model_validate_json(run.settings).audit:
        print(f"No record: the audit log was off for run {run.id}.")
        return 0
    for line in store.audit_lines(run.id):
        print(line)
    return 0


def cmd_compare(args: argparse.Namespace, store: Store) -> int:
    if not args.all and not args.scenario:
        raise ValueError("name a scenario or pass --all")
    load_template(args.template)
    check_numbers(args.template)
    decks = load_scenarios(args.template) if args.all else [load_scenario(args.template, args.scenario)]
    rows = compare(store, decks, Tier(args.model) if args.model else None, args.seed)
    print(render_compare(args.template, rows))
    return 0


def cmd_web(args: argparse.Namespace, store: Store) -> int:
    import uvicorn  # only the web command needs the web packages

    from guardrail_lab.web import create_app

    app = create_app(Path(args.runs_dir), pace=args.pace)
    print(f"{LABEL} Web pages at http://{args.host}:{args.port}/  (Ctrl+C to stop)")
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
    return 0


# Driving a run ---------------------------------------------------------------------------------------------


def _decide(store: Store, run_id: str, decision: str) -> int:
    run = store.get_run(run_id)
    if run.status != "waiting":
        print(f"Run {run.id} is not waiting for a person (status: {run.status}).")
        return 0
    print(f"You chose {decision} for run {run.id}.")
    return _drive(store, run.id, decision)


def _drive(store: Store, run_id: str, decision: str | None = None) -> int:
    engine = Engine(store, run_id, crash=_crash_now, on_event=_print_event, on_note=print)
    run = engine.go(decision)
    print()
    print(render(build_result(store, run.id)))
    return FAILED_EXIT_CODE if run.status == "failed" else 0


def _print_event(event: Event) -> None:
    print(f"  {clock_text(event.clock)}  {event.task:<18} {event.kind:<6} {event.did}  [{event.decided_by}]")


def _crash_now(where: str) -> None:
    """A real crash: the process ends at once, with no cleanup. What SQLite already has is all there is."""
    print(f"Scripted crash {where}. The process exits now (exit code {CRASH_EXIT_CODE}).", flush=True)
    os._exit(CRASH_EXIT_CODE)


if __name__ == "__main__":
    raise SystemExit(main())
