"""The interpreter: runs a template's tasks in order, saving each finished task when durability is on.

It understands the small part of Serverless Workflow 1.0.3 the templates use, and refuses anything else:

* `call` (with `with` arguments): runs a `lab.*` function from functions.REGISTRY.
* `try` with `catch.retry`: retries the inner calls with a delay, a backoff and an attempt limit. Waiting
  happens on a simulated clock, so nothing sleeps.
* `switch` with `when`/`then`: jumps to a named task (or continue, end, exit).
* `listen` for one `lab.approval.decided` event: the approval step. A run with no decision yet stops here
  with status "waiting".

Task outputs are merged into one run state dict. The spec's input, output and export transforms, `if`,
`for`, `fork`, `set`, `raise`, `wait` and nested `do` are not supported and fail at load time.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from guardrail_lab import plural
from guardrail_lab.assumptions import REVIEW_MINUTES, TASK_SECONDS
from guardrail_lab.expressions import evaluate, resolve
from guardrail_lab.functions import REGISTRY, SIDE_EFFECTS, RunContext, StepResult, TaskError
from guardrail_lab.people import simulated_review
from guardrail_lab.scenarios import load_scenario
from guardrail_lab.settings import Autonomy, Settings
from guardrail_lab.spec import load_template
from guardrail_lab.store import RunRow, Store

CRASH_EXIT_CODE = 75  # the exit code of a scripted crash (75 is the usual "try again later" code)
APPROVAL_EVENT = "lab.approval.decided"
SUPPORTED_KEYS = {
    "call": {"call", "with", "metadata"},
    "try": {"try", "catch", "metadata"},
    "switch": {"switch", "metadata"},
    "listen": {"listen", "metadata"},
}


class UnsupportedFeature(ValueError):
    """The template uses part of the spec the lab does not interpret."""


class SimulatedCrash(Exception):
    """Raised by the default crash hook. The command line replaces the hook with a real process exit."""


@dataclass
class Event:
    """One finished task, as the audit log and the screen see it."""

    clock: float
    task: str
    kind: str  # ai | rule | human | io
    saw: str
    did: str
    decided_by: str


@dataclass
class Halt:
    status: str  # waiting | rejected | stopped | failed
    detail: str


def check_supported(tasks: list[dict[str, Any]], where: str = "do", inside_try: bool = False) -> None:
    """Fail loudly, before anything runs, on any part of the spec the interpreter does not handle."""
    for task in tasks:
        for name, body in task.items():
            path = f"{where}/{name}"
            kind = next((k for k in SUPPORTED_KEYS if k in body), None)
            if kind is None:
                raise UnsupportedFeature(f"{path}: task type {sorted(body)} is not supported by the lab")
            extra = set(body) - SUPPORTED_KEYS[kind]
            if extra:
                raise UnsupportedFeature(f"{path}: {sorted(extra)} not supported on a {kind} task")
            if inside_try and kind != "call":
                raise UnsupportedFeature(f"{path}: only call tasks are supported inside try")
            if kind == "call" and body["call"] not in REGISTRY:
                raise UnsupportedFeature(f"{path}: no lab function named {body['call']!r}")
            if kind == "try":
                _check_retry(path, body["catch"])
                check_supported(body["try"], path, inside_try=True)
            if kind == "listen" and body["listen"] != {"to": {"one": {"with": {"type": APPROVAL_EVENT}}}}:
                raise UnsupportedFeature(f"{path}: the lab only listens for one {APPROVAL_EVENT} event")
            if kind == "switch":
                for case in body["switch"]:
                    for spec in case.values():
                        if "when" in spec:
                            evaluate(spec["when"], {})  # raises UnsupportedExpression for anything else


def _check_retry(path: str, catch: dict[str, Any]) -> None:
    if set(catch) != {"retry"} or not isinstance(catch["retry"], dict):
        raise UnsupportedFeature(f"{path}: catch supports only an inline retry policy")
    retry = catch["retry"]
    if set(retry) - {"delay", "backoff", "limit"} or set(retry.get("limit", {})) != {"attempt"}:
        raise UnsupportedFeature(f"{path}: retry supports delay, backoff and limit.attempt.count only")
    if set(retry["limit"]["attempt"]) != {"count"}:
        raise UnsupportedFeature(f"{path}: retry limit supports attempt.count only")
    if not isinstance(retry.get("delay", {}), dict):
        raise UnsupportedFeature(f"{path}: write the delay as an object, like {{seconds: 3}}")


def seconds(duration: dict[str, Any]) -> float:
    units = {"days": 86400, "hours": 3600, "minutes": 60, "seconds": 1, "milliseconds": 0.001}
    return float(sum(units[k] * float(v) for k, v in duration.items()))


def backoff_delay(retry: dict[str, Any], retry_number: int) -> float:
    """Wait before retry number n (1, 2, 3 ...). The spec names the backoff kinds but not the formulas, so the
    lab picks the plain ones: constant = d, linear = d * n, exponential = d * 2^(n - 1)."""
    base = seconds(retry.get("delay", {}))
    kind = next(iter(retry.get("backoff", {"constant": {}})))
    if kind == "linear":
        return base * retry_number
    if kind == "exponential":
        return base * 2.0 ** (retry_number - 1)
    return base


def kind_of(function: str) -> str:
    if function.startswith("lab.ai."):
        return "ai"
    if function.startswith("lab.rules."):
        return "rule"
    return "io"


class Engine:
    """Runs one stored run forward. Make a new Engine for every start, resume, approve or reject."""

    def __init__(
        self,
        store: Store,
        run_id: str,
        crash: Callable[[str], None] | None = None,
        on_event: Callable[[Event], None] | None = None,
        on_note: Callable[[str], None] | None = None,
        person: str = "person (you, at the command line)",
    ) -> None:
        self.store = store
        self.person = person  # who decided, in the audit log, when a real person approves or rejects
        self.run = store.get_run(run_id)
        self.settings = Settings.model_validate_json(self.run.settings)
        self.scenario = load_scenario(self.run.template, self.run.scenario)
        workflow = load_template(self.run.template)
        check_supported(workflow["do"])
        self.tasks: list[tuple[str, dict[str, Any]]] = [(n, b) for t in workflow["do"] for n, b in t.items()]
        self.crash_hook = crash or _raise_crash
        self.on_event = on_event or (lambda event: None)
        self.on_note = on_note or (lambda note: None)
        self.state: dict[str, Any] = {}
        self.issues: dict[str, dict[str, str]] = {}
        self.index = 0
        self.clock = self.run.clock
        self.start = self.run.starts + 1
        self.crash_fired = self.run.crash_fired
        self.decision = self.run.pending_decision
        self.side_effects_here = 0
        self.task = ""

    # Running ---------------------------------------------------------------------------------------------

    def go(self, decision: str | None = None) -> RunRow:
        """Start or continue the run until it finishes, waits for a person, or fails."""
        if decision:
            self.decision = decision
            self.store.update_run(self.run.id, pending_decision=decision)
        self.store.update_run(self.run.id, starts=self.start, status="running", detail="")
        self._load_saved_point()
        while self.index < len(self.tasks):
            name, body = self.tasks[self.index]
            self.task, self.side_effects_here = name, 0
            try:
                step = self._run_task(name, body)
            except TaskError as err:
                return self._finish("failed", f"at step {name}: {err}")
            if isinstance(step, Halt):
                return self._finish(step.status, step.detail)
            if self.settings.durability:
                self.store.save_checkpoint(self.run.id, name, step, self.state, self.issues)
            self.index = step
            crash = self.scenario.crash
            if crash and crash.after_task == name:
                self._crash(f'right after task "{name}" was finished')
        detail = (
            "draft only: nothing was sent, a person finishes by hand" if not self.settings.may_act else ""
        )
        return self._finish("completed", detail)

    def _load_saved_point(self) -> None:
        if self.start == 1:
            return
        saved = self.store.last_checkpoint(self.run.id) if self.settings.durability else None
        if saved:
            self.state, self.issues, self.index = saved.state, saved.issues, saved.next_index
            following = (
                self.tasks[self.index][0] if self.index < len(self.tasks) else "nothing, every task is done"
            )
            self.on_note(f"Durability is on: the last saved task is {saved.task}. Next: {following}.")
        elif self.settings.durability:
            self.on_note("Durability is on, but no task was saved yet: starting from the first task.")
        else:
            self.on_note("Durability is off, so nothing was saved: the run starts over from the first task.")

    def _run_task(self, name: str, body: dict[str, Any]) -> int | Halt:
        if "call" in body:
            result = self._invoke(body)
            self._emit(name, kind_of(body["call"]), result.saw, result.did, self._decider(body["call"]))
            return Halt("stopped", f"at step {name}: {result.stop}") if result.stop else self.index + 1
        if "try" in body:
            return self._try(name, body)
        if "switch" in body:
            return self._switch(name, body)
        return self._listen(name)

    def _invoke(self, body: dict[str, Any]) -> StepResult:
        function = body["call"]
        args = resolve(body.get("with", {}), self.state)
        if function in SIDE_EFFECTS and not self.settings.may_act:
            for name in self._present():
                self.issues[name] = {"status": "held", "step": self.task, "by": ""}
            return StepResult({}, saw=function, did="held for a person: autonomy is draft_only")
        ctx = RunContext(
            run_id=self.run.id,
            task=self.task,
            start=self.start,
            scenario=self.scenario,
            settings=self.settings,
            state=self.state,
            issues=self.issues,
            store=self.store,
            side_effect_done=self._side_effect_done,
        )
        result = REGISTRY[function](ctx, args)
        self.state.update(result.output)
        self._tick(TASK_SECONDS)
        return result

    def _try(self, name: str, body: dict[str, Any]) -> int | Halt:
        retry = body["catch"]["retry"] if self.settings.retry else None
        limit = retry["limit"]["attempt"]["count"] if retry else 1  # the spec: "the maximum attempts count"
        inner = [b for task in body["try"] for b in task.values()]
        function = inner[0]["call"]
        tries, waited = 0, 0.0
        while True:
            tries += 1
            try:
                results = [self._invoke(b) for b in inner]
                break
            except TaskError as err:
                if retry is None or tries >= limit:
                    why = "retry is off" if retry is None else f"gave up after {tries} tries"
                    self._emit(name, kind_of(function), function, f"failed: {err} ({why})", "system")
                    raise TaskError(f"{err}; {why}") from err
                delay = backoff_delay(retry, tries)
                self._tick(delay)
                waited += delay
        did = "; ".join(r.did for r in results)
        if tries > 1:
            did += f" (worked on try {tries}, after waiting {waited:g} s on the simulated clock)"
        self._emit(name, kind_of(function), "; ".join(r.saw for r in results), did, self._decider(function))
        stop = next((r.stop for r in results if r.stop), None)
        return Halt("stopped", f"at step {name}: {stop}") if stop else self.index + 1

    def _switch(self, name: str, body: dict[str, Any]) -> int:
        for case in body["switch"]:
            for case_name, spec in case.items():
                when = spec.get("when")
                if when is None or evaluate(when, self.state) is True:
                    target = spec["then"]
                    self._emit(
                        name,
                        "rule",
                        when or "otherwise",
                        f"case {case_name}: go to {target}",
                        "rule (switch)",
                    )
                    return self._jump(target)
        self._emit(name, "rule", "no case matched", "continue", "rule (switch)")
        return self.index + 1

    def _jump(self, target: str) -> int:
        if target == "continue":
            return self.index + 1
        if target in ("end", "exit"):
            return len(self.tasks)
        for i, (name, _) in enumerate(self.tasks):
            if name == target:
                return i
        raise UnsupportedFeature(f"switch target {target!r} is not a task in the top-level do list")

    def _listen(self, name: str) -> int | Halt:
        items = self.state.get("reviewItems") or []
        if not self.settings.approvals_run:
            why = "approval is off" if not self.settings.approval else "autonomy act_alone skips approval"
            self._emit(
                name, "human", plural(len(items), "item"), "skipped, no one reviewed", f"nobody: {why}"
            )
            return self.index + 1
        if self.run.auto_approver:
            places = self.state.get("reviewPositions") or {}  # where each bad item sits in a long list
            noticed = simulated_review(self.run.seed, name, self._present(), places)
            decision, by = ("reject" if noticed else "approve"), "person (simulated)"
        elif self.decision:
            decision, by = self.decision, self.person
            noticed = self._present() if decision == "reject" else []
        else:
            if self.settings.durability:
                self.store.save_checkpoint(
                    self.run.id, f"{name} (waiting)", self.index, self.state, self.issues
                )
            review = "\n".join(f"    {line}" for line in str(self.state.get("reviewText", "")).splitlines())
            self.on_note(f"Waiting for a person at step {name}. What they review:\n{review}")
            how = f"lab approve {self.run.id}  or  lab reject {self.run.id}"
            return Halt("waiting", f"at step {name}, {plural(len(items), 'item')} to review. Next: {how}")
        minutes = REVIEW_MINUTES[self.run.template] * len(items)
        self.store.add_meter(self.run.id, "person_minutes", minutes, name, self.start)
        self._tick(minutes * 60)
        self.decision = None
        self.store.update_run(self.run.id, pending_decision=None)
        if decision == "reject":
            for issue in self._present():
                self.issues[issue] = (
                    {"status": "caught", "step": name, "by": by}
                    if issue in noticed
                    else {"status": "held", "step": name, "by": ""}
                )
            self._emit(name, "human", plural(len(items), "item"), f"rejected ({minutes} minutes)", by)
            return Halt("rejected", f"at step {name}")
        self._emit(name, "human", plural(len(items), "item"), f"approved ({minutes} minutes)", by)
        return self.index + 1

    # Helpers ---------------------------------------------------------------------------------------------

    def _present(self) -> list[str]:
        return sorted(n for n, i in self.issues.items() if i["status"] == "present")

    def _decider(self, function: str) -> str:
        kind = kind_of(function)
        if kind == "ai":
            return f"AI model, {self.settings.model.value} tier (simulated)"
        if kind == "rule":
            return "rule" if self.settings.rules else "nobody: rules are off"
        if function in SIDE_EFFECTS and self.settings.autonomy is Autonomy.DRAFT_ONLY:
            return "policy: draft only"
        return "system"

    def _side_effect_done(self) -> None:
        self.side_effects_here += 1
        crash = self.scenario.crash
        if crash and crash.in_task == self.task and crash.after_side_effects == self.side_effects_here:
            self._crash(f'inside task "{self.task}", after {self.side_effects_here} outside action(s)')

    def _crash(self, where: str) -> None:
        if self.crash_fired:  # a scripted crash happens once per run, so a resume can get past it
            return
        self.crash_fired = True
        self.store.update_run(self.run.id, crash_fired=1)
        self.crash_hook(where)

    def _tick(self, secs: float) -> None:
        if secs:
            self.clock += secs
            self.store.update_run(self.run.id, clock=self.clock)

    def _emit(self, task: str, kind: str, saw: str, did: str, decided_by: str) -> None:
        event = Event(self.clock, task, kind, saw, did, decided_by)
        if self.settings.audit:
            line = {
                "time": clock_text(event.clock),  # simulated clock
                "run": self.run.id,
                "start": self.start,
                "task": task,
                "kind": kind,
                "input": saw,
                "output": did,
                "decided_by": decided_by,
            }
            self.store.append_audit(self.run.id, line)
        self.on_event(event)

    def _finish(self, status: str, detail: str) -> RunRow:
        self.store.update_run(self.run.id, status=status, detail=detail, issues=json.dumps(self.issues))
        return self.store.get_run(self.run.id)


def clock_text(secs: float) -> str:
    s = int(secs)
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"


def _raise_crash(where: str) -> None:
    raise SimulatedCrash(where)
