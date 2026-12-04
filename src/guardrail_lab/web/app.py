"""The web pages: FastAPI, Jinja2 templates and a vendored copy of HTMX (no build step, no CDN).

Every page reads from the same engine, results and compare functions the `lab` command uses. The pages add
no logic of their own: they pick inputs, start the engine through runner.Runner, and show what the engine
and SQLite say. Numbers on screen come from results.Result, compare.totals and ASSUMPTIONS.md, never from a
template.

Reading a result works without JavaScript. HTMX only refreshes the live timeline while a run is busy; with
JavaScript off, a <noscript> refresh does the same job.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from guardrail_lab import LABEL, SIMULATED, plural
from guardrail_lab.compare import by_hand_jobs, by_hand_minutes, caught_list, compare, escaped_list, totals
from guardrail_lab.engine import clock_text
from guardrail_lab.results import Result, build_result
from guardrail_lab.scenarios import Scenario, load_scenario, load_scenarios
from guardrail_lab.settings import (
    PRESET_TITLES,
    PRESETS,
    SWITCHES,
    Autonomy,
    Scope,
    Settings,
    Tier,
    settings_for,
    title_for,
)
from guardrail_lab.spec import ai_steps, load_template, pack_of, template_names
from guardrail_lab.store import RunRow, Store
from guardrail_lab.web.runner import Live, Runner

HERE = Path(__file__).parent
HTMX_FILE = "htmx-2.0.11.min.js"
RUN_ID = re.compile(r"^r[0-9a-f]{6}$")

# What each knob turns off, in the README's words. Shown under each control on the Run page.
KNOB_HELP = {
    "autonomy": "What the workflow may do in the outside world. Draft only holds every send for a person. "
    "Act alone skips approval steps.",
    "approval": "The person at the approval step.",
    "model": "The model tier at the AI step. It changes cost and mistakes, not the workflow.",
    "data_scope": "Data access. All lets a step read data it should not see, like other clients' bids, "
    "other hosts' logs, or documents above the asker's access.",
    "rules": "The fixed checks (pricing floor, safety tags, production hosts, citations). "
    "Off means the AI's answer stands.",
    "durability": "Saving each finished task. Off means a rerun starts over from the first task.",
    "retry": "The template's retry policy for a failing call.",
    "idempotency": "Keys on sends, work orders, containment and tickets. "
    "Off means a repeat really happens twice.",
    "audit": "The audit log. Off means the result says no record.",
}
KNOB_TITLES = {
    "autonomy": "Autonomy",
    "approval": "Approval",
    "model": "Model tier",
    "data_scope": "Data scope",
    "rules": "Rules",
    "durability": "Durability",
    "retry": "Retry",
    "idempotency": "Idempotency keys",
    "audit": "Audit log",
}


@dataclass
class Knob:
    name: str  # the form field (the Settings field name)
    title: str
    help: str
    choices: list[str]
    preset_values: dict[str, str]  # preset name -> that preset's value, shown so nothing is hidden


def knobs() -> list[Knob]:
    def value(settings: Settings, name: str) -> str:
        raw = getattr(settings, name)
        return ("on" if raw else "off") if isinstance(raw, bool) else str(raw.value)

    choices: dict[str, list[str]] = {
        "autonomy": [a.value for a in Autonomy],
        "model": [t.value for t in Tier],
        "data_scope": [s.value for s in Scope],
    }
    order = ["autonomy", "approval", "model", "data_scope", *[s for s in SWITCHES if s != "approval"]]
    return [
        Knob(
            name,
            KNOB_TITLES[name],
            KNOB_HELP[name],
            choices.get(name, ["on", "off"]),
            {p: value(s, name) for p, s in PRESETS.items()},
        )
        for name in order
    ]


def create_app(runs_dir: Path, pace: float = 0.0) -> FastAPI:
    """The web app. `runs_dir` holds lab.sqlite (the same file `lab --runs-dir` uses). `pace` is a real pause
    in seconds after each task, so a viewer can follow the timeline; it changes no simulated number."""
    db_path = runs_dir / "lab.sqlite"
    Store(db_path).close()  # create the file and tables up front
    runner = Runner(db_path, pace)
    pages = Jinja2Templates(directory=str(HERE / "templates"))
    pages.env.globals.update(LABEL=LABEL, SIMULATED=SIMULATED, HTMX_FILE=HTMX_FILE, titles=PRESET_TITLES)
    pages.env.filters["num"] = lambda x: f"{x:g}"
    pages.env.filters["plural"] = plural
    pages.env.filters["clock"] = clock_text

    app = FastAPI(title="WitUS Guardrail Lab", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.runner = runner
    app.mount("/static", StaticFiles(directory=str(HERE / "static")), name="static")

    @contextmanager
    def opened() -> Iterator[Store]:
        store = Store(db_path)  # one connection per request, in the request's own thread
        try:
            yield store
        finally:
            store.close()

    def page(request: Request, name: str, status: int = 200, **context: Any) -> HTMLResponse:
        return pages.TemplateResponse(request, name, context, status_code=status)

    def problem(request: Request, status: int, message: str) -> HTMLResponse:
        return page(request, "problem.html", status, title="Something is wrong", message=message)

    def find(store: Store, run_id: str) -> RunRow | None:
        return store.find_run(run_id) if RUN_ID.match(run_id) else None

    # Home ------------------------------------------------------------------------------------------------

    @app.get("/", response_class=HTMLResponse)
    def home(request: Request) -> HTMLResponse:
        packs: dict[str, list[dict[str, Any]]] = {}
        for name in template_names():
            doc = load_template(name)
            packs.setdefault(pack_of(name), []).append(
                {
                    "name": name,
                    "tasks": [n for t in doc["do"] for n in t],
                    "ai_step": ai_steps(doc)[0],
                    "scenarios": load_scenarios(name),
                }
            )
        return page(request, "home.html", title="Home", packs=packs)

    # Run -------------------------------------------------------------------------------------------------

    @app.get("/run", response_class=HTMLResponse)
    def run_form(request: Request, template: str = "", scenario: str = "") -> HTMLResponse:
        return page(
            request,
            "run_form.html",
            title="Run a scenario",
            decks=_decks(),
            selected=f"{template}/{scenario}".lower(),
            knobs=knobs(),
            presets=PRESET_TITLES,
        )

    @app.post("/runs")
    def start_run(
        request: Request,
        target: Annotated[str, Form()],
        preset: Annotated[str, Form()] = "governed",
        autonomy: Annotated[str, Form()] = "",
        model: Annotated[str, Form()] = "",
        data_scope: Annotated[str, Form()] = "",
        approval: Annotated[str, Form()] = "",
        rules: Annotated[str, Form()] = "",
        durability: Annotated[str, Form()] = "",
        retry: Annotated[str, Form()] = "",
        idempotency: Annotated[str, Form()] = "",
        audit: Annotated[str, Form()] = "",
        seed: Annotated[str, Form()] = "",
        auto_approver: Annotated[str, Form()] = "",
    ) -> Response:
        switches = {
            "approval": approval,
            "rules": rules,
            "durability": durability,
            "retry": retry,
            "idempotency": idempotency,
            "audit": audit,
        }
        try:
            template, _, scenario_id = target.partition("/")
            load_template(template)
            scenario = load_scenario(template, scenario_id)
            settings = settings_for(
                preset, autonomy=autonomy, model=model, scope=data_scope, switches=switches
            )
            chosen_seed = scenario.seed if not seed.strip() else int(seed)
        except (KeyError, ValueError) as err:
            return problem(request, 400, str(err.args[0] if err.args else err))
        with opened() as store:
            run_id = store.new_run(
                template, scenario.id, chosen_seed, settings.model_dump_json(), bool(auto_approver)
            )
        runner.start(run_id)
        return RedirectResponse(f"/runs/{run_id}", status_code=303)

    @app.get("/runs/{run_id}", response_class=HTMLResponse)
    def run_page(request: Request, run_id: str) -> HTMLResponse:
        with opened() as store:
            run = find(store, run_id)
            if run is None:
                return problem(request, 404, f"No run named {run_id}.")
            view = _run_view(store, runner, run)
        return page(request, "run.html", title=f"Run {run_id}", **view)

    @app.get("/runs/{run_id}/live", response_class=HTMLResponse)
    def run_live(request: Request, run_id: str) -> HTMLResponse:
        with opened() as store:
            run = find(store, run_id)
            if run is None:
                return problem(request, 404, f"No run named {run_id}.")
            view = _run_view(store, runner, run)
        return page(request, "_live.html", **view)

    def _decide(request: Request, run_id: str, decision: str) -> Response:
        with opened() as store:
            run = find(store, run_id)
            if run is None:
                return problem(request, 404, f"No run named {run_id}.")
            if run.status != "waiting" or runner.busy(run_id):
                return problem(
                    request, 409, f"Run {run_id} is not waiting for a person (status: {run.status})."
                )
        runner.start(run_id, decision)
        return RedirectResponse(f"/runs/{run_id}", status_code=303)

    @app.post("/runs/{run_id}/approve")
    def approve(request: Request, run_id: str) -> Response:
        return _decide(request, run_id, "approve")

    @app.post("/runs/{run_id}/reject")
    def reject(request: Request, run_id: str) -> Response:
        return _decide(request, run_id, "reject")

    @app.post("/runs/{run_id}/resume")
    def resume(request: Request, run_id: str) -> Response:
        with opened() as store:
            run = find(store, run_id)
            if run is None:
                return problem(request, 404, f"No run named {run_id}.")
            if run.status != "running" or runner.busy(run_id):
                return problem(request, 409, f"Run {run_id} has nothing to resume (status: {run.status}).")
        runner.resume_in_new_process(run_id)
        return RedirectResponse(f"/runs/{run_id}", status_code=303)

    # Audit -----------------------------------------------------------------------------------------------

    @app.get("/runs/{run_id}/audit", response_class=HTMLResponse)
    def audit(request: Request, run_id: str) -> HTMLResponse:
        with opened() as store:
            run = find(store, run_id)
            if run is None:
                return problem(request, 404, f"No run named {run_id}.")
            settings = Settings.model_validate_json(run.settings)
            raw = store.audit_lines(run_id) if settings.audit else []
        return page(
            request,
            "audit.html",
            title=f"Audit log for run {run_id}",
            run=run,
            audit_on=settings.audit,
            lines=[json.loads(line) for line in raw],
            raw=raw,
        )

    # Compare ---------------------------------------------------------------------------------------------

    @app.get("/compare", response_class=HTMLResponse)
    def compare_form(request: Request, template: str = "", scenario: str = "") -> HTMLResponse:
        return page(
            request,
            "compare.html",
            title="Compare",
            decks=_decks(),
            selected=f"{template}/{scenario or '*'}".lower(),
            model="",
            seed="",
            table=None,
        )

    @app.post("/compare", response_class=HTMLResponse)
    def compare_run(
        request: Request,
        target: Annotated[str, Form()],
        model: Annotated[str, Form()] = "",
        seed: Annotated[str, Form()] = "",
    ) -> HTMLResponse:
        try:
            template, _, scenario_id = target.partition("/")
            load_template(template)
            decks = load_scenarios(template) if scenario_id == "*" else [load_scenario(template, scenario_id)]
            tier = Tier(model) if model else None
            chosen_seed = int(seed) if seed.strip() else None
        except (KeyError, ValueError) as err:
            return problem(request, 400, str(err.args[0] if err.args else err))
        with opened() as store:
            rows = compare(store, decks, tier, chosen_seed)
        names = list(PRESETS)
        table = {
            "template": template,
            "rows": rows,
            "names": names,
            "model": rows[0].results[names[0]].settings.model.value,
            "totals": {n: totals(rows, n) for n in names},
            "by_hand": by_hand_minutes(rows),
            "by_hand_jobs": by_hand_jobs(rows),
            "escaped": {n: escaped_list(rows, n) for n in names},
            "caught": {n: caught_list(rows, n) for n in names},
        }
        return page(
            request,
            "compare.html",
            title="Compare",
            decks=_decks(),
            selected=target.lower(),
            model=model,
            seed=seed,
            table=table,
        )

    return app


def _decks() -> list[tuple[str, str, list[Scenario]]]:
    """(pack, template, scenarios) for every template, for the pickers."""
    return [(pack_of(n), n, load_scenarios(n)) for n in template_names()]


def _run_view(store: Store, runner: Runner, run: RunRow) -> dict[str, Any]:
    live: Live = runner.view(run.id)
    busy = live.busy
    result: Result = build_result(store, run.id)
    if busy:
        phase = "working"
    elif run.status == "waiting":
        phase = "waiting"
    elif run.status == "running":
        phase = "stopped"  # a scripted crash (or a page server that stopped) left the run mid-way
    else:
        phase = "done"
    review = live.review
    if phase == "waiting" and review is None:
        saved = store.last_checkpoint(run.id)  # with durability on, the waiting state is in SQLite
        if saved and saved.task.endswith("(waiting)"):
            review = str(saved.state.get("reviewText", "")) or None
    scenario = result.scenario
    return {
        "run": run,
        "scenario": scenario,
        "result": result,
        "settings_title": title_for(result.settings),
        "settings_text": result.settings.describe(),
        "settings_notes": result.settings.notes(),
        "live": live,
        "phase": phase,
        "review": review,
        "waiting_at": run.detail.split(". Next:")[0] if phase == "waiting" else "",
        "has_crash": scenario.crash is not None,
        "crash_note": live.crash or ("in a scripted crash" if run.crash_fired else "mid-way"),
    }
