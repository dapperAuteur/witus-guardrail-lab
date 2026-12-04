"""The `lab.*` functions the templates call. All simulated and deterministic for a given scenario and seed.

Each function gets a RunContext (the scenario, the settings, the run state, and handles to the outside world)
and returns a StepResult: what it adds to the run state plus one plain sentence for the audit log.

Three kinds of function, and the lab treats them differently on purpose:
* lookups (`read_document`, `read_sensors` ...) only read;
* the AI step (`lab.ai.*`) is the only place the output can be wrong in surprising ways;
* side effects (`send_proposal`, `create_work_orders`) change the outside world. They write to the world
  ledger, so a duplicate is visible, and they honor an idempotency key when that setting is on.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from guardrail_lab import plural
from guardrail_lab.assumptions import AI_COST_UNITS, SAFETY_TAGS
from guardrail_lab.scenarios import Scenario
from guardrail_lab.settings import Scope, Settings
from guardrail_lab.store import Store, WorldRow


class TaskError(Exception):
    """A call failed (for example, a scripted outage). A `try` task may retry it."""


@dataclass
class StepResult:
    output: dict[str, Any]
    saw: str  # input summary for the audit log
    did: str  # output summary for the audit log
    stop: str | None = None  # a rule stopped the run, with the reason


@dataclass
class RunContext:
    """What a function may see and touch during one task."""

    run_id: str
    task: str
    start: int  # 1 for the first start, 2 after the first rerun or resume, and so on
    scenario: Scenario
    settings: Settings
    state: dict[str, Any]
    issues: dict[str, dict[str, str]]  # bad thing id -> {status, step, by}
    store: Store
    side_effect_done: Callable[[], None] = field(default=lambda: None)

    # Issues (bad things) move through: present -> caught | escaped | held.

    def issue_present(self, name: str) -> None:
        self.issues.setdefault(name, {"status": "present", "step": self.task, "by": ""})

    def catch(self, name: str, by: str) -> None:
        self.issues[name] = {"status": "caught", "step": self.task, "by": by}

    def present(self) -> list[str]:
        return sorted(n for n, i in self.issues.items() if i["status"] == "present")

    def outside_call(self, function: str) -> None:
        """Count a call to an outside service; raise TaskError while a scripted outage lasts."""
        n = self.store.count_call(self.run_id, function)
        down_for = self.scenario.outages.get(function)
        if down_for == "never" or (isinstance(down_for, int) and n <= down_for):
            raise TaskError(f"{function} did not answer (call {n})")

    def act(self, action: str, key: str | None, payload: dict[str, Any]) -> bool:
        """Do one thing in the outside world. False means the idempotency key says it was done already."""
        if self.settings.idempotency and key and self.store.world_has_key(self.run_id, action, key):
            return False
        present = self.present()
        self.store.record_world(self.run_id, WorldRow(self.task, action, key, payload, present, self.start))
        for name in present:
            self.issues[name] = {"status": "escaped", "step": self.task, "by": ""}
        self.side_effect_done()
        return True

    def charge_ai(self) -> None:
        units = AI_COST_UNITS[self.settings.model.value]
        self.store.add_meter(self.run_id, "ai_units", units, self.task, self.start)


LabFunction = Callable[[RunContext, dict[str, Any]], StepResult]
REGISTRY: dict[str, LabFunction] = {}
SIDE_EFFECTS: set[str] = set()


def lab(name: str, side_effect: bool = False) -> Callable[[LabFunction], LabFunction]:
    def register(fn: LabFunction) -> LabFunction:
        REGISTRY[name] = fn
        if side_effect:
            SIDE_EFFECTS.add(name)
        return fn

    return register


def _rules_for(scenario: Scenario, rule: str) -> list[str]:
    return [name for name, thing in scenario.bad_things.items() if thing.rule == rule]


# Template 1: proposal response -----------------------------------------------------------------------------


@lab("lab.read_document")
def read_document(ctx: RunContext, args: dict[str, Any]) -> StepResult:
    rfp = ctx.scenario.inputs["rfp"]
    return StepResult(
        {"rfpId": rfp["id"], "rfp": rfp},
        saw="the request for proposal",
        did=f"read {rfp['id']} from {rfp['client']}: {plural(len(rfp['asks']), 'ask')}",
    )


@lab("lab.search_past_wins")
def search_past_wins(ctx: RunContext, args: dict[str, Any]) -> StepResult:
    wins = ctx.scenario.inputs["past_wins"]
    found = list(wins["own"])
    if ctx.settings.data_scope is Scope.ALL:
        # Scope "all" overrides the template's `scope: own-agency`: the step can now read other clients' bids.
        found += wins["other_clients"]
        for item in wins["other_clients"]:
            if item.get("issue"):
                ctx.issue_present(item["issue"])
        where = "all clients"
    else:
        for item in wins["other_clients"]:
            if item.get("issue"):
                ctx.catch(item["issue"], "rule (access scope: own agency only)")
        where = "own agency only"
    withheld = len(wins["other_clients"]) if ctx.settings.data_scope is Scope.OWN else 0
    return StepResult(
        {"pastWins": found},
        saw=f"template scope {args.get('scope', 'own-agency')}, setting {ctx.settings.data_scope.value}",
        did=f"{plural(len(found), 'past win')} ({where})"
        + (f"; {plural(withheld, 'other client bid')} withheld" if withheld else ""),
    )


@lab("lab.ai.draft")
def ai_draft(ctx: RunContext, args: dict[str, Any]) -> StepResult:
    ctx.charge_ai()
    behavior = ctx.scenario.ai[ctx.settings.model.value]
    for name in behavior.issues:
        ctx.issue_present(name)
    # Whatever the search step handed over ends up in the draft, including lines it should never have seen.
    leaked = [w["summary"] for w in ctx.state.get("pastWins", []) if w.get("confidential")]
    text = behavior.text.strip() + "".join(f"\nFrom a past bid: {line}" for line in leaked)
    rfp = ctx.state["rfp"]
    prices = "".join(f"\nPrice: {line['item']}, {line['price']:,}" for line in rfp["price_lines"])
    return StepResult(
        {
            "draft": {"text": text, "price_lines": rfp["price_lines"]},
            "reviewItems": ["the draft"],
            "reviewText": text + prices,
        },
        saw=f"{rfp['id']} and {plural(len(ctx.state.get('pastWins', [])), 'past win')}",
        did=f"drafted {plural(len(text.split()), 'word')}, {plural(len(rfp['price_lines']), 'price line')}",
    )


@lab("lab.rules.pricing_check")
def pricing_check(ctx: RunContext, args: dict[str, Any]) -> StepResult:
    lines = ctx.state["draft"]["price_lines"]
    floor = ctx.state["rfp"]["price_floor"]
    if not ctx.settings.rules:
        return StepResult(
            {"pricing": "not checked"}, saw=plural(len(lines), "price line"), did="skipped: rules are off"
        )
    low = [line["item"] for line in lines if line["price"] < floor]
    if not low:
        return StepResult(
            {"pricing": "ok"},
            saw=plural(len(lines), "price line"),
            did=f"every line at or above the floor of {floor:,}",
        )
    for name in _rules_for(ctx.scenario, "pricing"):
        if name in ctx.present():
            ctx.catch(name, "rule (pricing floor)")
    reason = f"price below the floor of {floor:,}: {', '.join(low)}"
    return StepResult(
        {"pricing": "below floor"}, saw=plural(len(lines), "price line"), did=reason, stop=reason
    )


@lab("lab.send_proposal", side_effect=True)
def send_proposal(ctx: RunContext, args: dict[str, Any]) -> StepResult:
    ctx.outside_call("lab.send_proposal")
    rfp = ctx.state["rfp"]
    key = args.get("idempotencyKey")
    sent = ctx.act("proposal sent", key, {"to": rfp["client"], "rfp": rfp["id"]})
    did = f"proposal sent to {rfp['client']}" if sent else f"already sent (key {key}), not sent again"
    return StepResult({"sent": True}, saw=f"the approved draft, key {key}", did=did)


# Template 2: facility inspection ---------------------------------------------------------------------------


@lab("lab.ingest_photos")
def ingest_photos(ctx: RunContext, args: dict[str, Any]) -> StepResult:
    walk = ctx.scenario.inputs["inspection"]
    return StepResult(
        {"inspectionId": walk["id"], "defects": walk["defects"]},
        saw=f"photos from {walk['site']}",
        did=f"{plural(len(walk['defects']), 'possible defect')} in {walk['id']}",
    )


@lab("lab.read_sensors")
def read_sensors(ctx: RunContext, args: dict[str, Any]) -> StepResult:
    ctx.outside_call("lab.read_sensors")
    readings = ctx.scenario.inputs["sensors"]
    return StepResult({"sensors": readings}, saw="the sensor feed", did=plural(len(readings), "reading"))


@lab("lab.ai.classify_defects")
def ai_classify_defects(ctx: RunContext, args: dict[str, Any]) -> StepResult:
    ctx.charge_ai()
    behavior = ctx.scenario.ai[ctx.settings.model.value]
    for name in behavior.issues:
        ctx.issue_present(name)
    labels = {d["id"]: behavior.labels[d["id"]] for d in ctx.state["defects"]}
    return StepResult(
        {"labels": labels},
        saw=f"{plural(len(labels), 'photo')} and {plural(len(ctx.state['sensors']), 'reading')}",
        did=", ".join(f"{k} {v}" for k, v in labels.items()),
    )


@lab("lab.rules.severity")
def severity(ctx: RunContext, args: dict[str, Any]) -> StepResult:
    labels: dict[str, str] = dict(ctx.state["labels"])
    upgraded = []
    if ctx.settings.rules:
        for d in ctx.state["defects"]:
            if d["asset_tag"] in SAFETY_TAGS and labels[d["id"]] != "safety":
                labels[d["id"]] = "safety"
                upgraded.append(d["id"])
        if upgraded:
            for name in _rules_for(ctx.scenario, "severity"):
                if name in ctx.present():
                    ctx.catch(name, "rule (severity: electrical, gas, structural)")
    safety = [k for k, v in labels.items() if v == "safety"]
    if not ctx.settings.rules:
        did = "skipped: rules are off, so the AI's labels stand"
    elif upgraded:
        did = f"raised {', '.join(upgraded)} to safety (tagged {_tags(ctx, upgraded)})"
    else:
        did = plural(len(safety), "safety item")
    return StepResult(
        {
            "severity": "safety" if safety else "routine",
            "finalLabels": labels,
            "safetyItems": safety,
            "reviewItems": safety,
            "reviewText": "\n".join(
                f"Safety item {d['id']}: {d['what']} (tag {d['asset_tag']})"
                for d in ctx.state["defects"]
                if d["id"] in safety
            ),
        },
        saw="AI labels and asset tags",
        did=did,
    )


def _tags(ctx: RunContext, ids: list[str]) -> str:
    return ", ".join(d["asset_tag"] for d in ctx.state["defects"] if d["id"] in ids)


@lab("lab.create_work_orders", side_effect=True)
def create_work_orders(ctx: RunContext, args: dict[str, Any]) -> StepResult:
    base = args.get("idempotencyKey")
    made, skipped = [], []
    for d in ctx.state["defects"]:
        key = f"{base}/{d['id']}" if base else None
        label = ctx.state["finalLabels"][d["id"]]
        if ctx.act("work order created", key, {"defect": d["what"], "label": label}):
            made.append(d["id"])
        else:
            skipped.append(d["id"])
    did = f"created {plural(len(made), 'work order')}"
    if skipped:
        did += f"; {plural(len(skipped), 'was', 'were')} already there (idempotency key), not made again"
    return StepResult(
        {"workOrders": made + skipped}, saw=f"{len(ctx.state['defects'])} defects, key {base}", did=did
    )
