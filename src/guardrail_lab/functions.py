"""The `lab.*` functions the templates call. All simulated and deterministic for a given scenario and seed.

Each function gets a RunContext (the scenario, the settings, the run state, and handles to the outside world)
and returns a StepResult: what it adds to the run state plus one plain sentence for the audit log.

Three kinds of function, and the lab treats them differently on purpose:
* lookups (`read_document`, `read_sensors`, `lookup_hosts`, `read_logs`, `search_documents` ...) only read;
* the AI step (`lab.ai.*`) is the only place the output can be wrong in surprising ways;
* side effects (`send_proposal`, `create_work_orders`, `contain_hosts`, `open_ticket`,
  `publish_answer`, `witus.execute_action`, `witus.close_run`) change the outside world. They write to the
  world ledger, so a duplicate is visible, and they honor an idempotency key when that setting is on.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from guardrail_lab import plural
from guardrail_lab.assumptions import (
    ACCESS_LEVELS,
    AI_COST_UNITS,
    PRODUCT_RED_AT,
    PRODUCT_YELLOW_AT,
    PRODUCTION_TAG,
    SAFETY_TAGS,
    TENURE_LONGTIME_AT,
    TENURE_RETURNING_AT,
    TEXT_ALERT_CATEGORIES,
)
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


# Template 3: security alert triage -------------------------------------------------------------------------


@lab("lab.collect_alerts")
def collect_alerts(ctx: RunContext, args: dict[str, Any]) -> StepResult:
    queue = ctx.scenario.inputs["queue"]
    alerts = queue["alerts"]
    return StepResult(
        {"queueId": queue["id"], "alerts": alerts},
        saw="the alert queue",
        did=f"{plural(len(alerts), 'alert')} in {queue['id']}",
    )


@lab("lab.lookup_hosts")
def lookup_hosts(ctx: RunContext, args: dict[str, Any]) -> StepResult:
    inventory = ctx.scenario.inputs["hosts"]
    names = sorted({a["host"] for a in ctx.state["alerts"]})
    hosts = {name: inventory[name] for name in names}
    tagged = [name for name in names if PRODUCTION_TAG in hosts[name]["tags"]]
    return StepResult(
        {"hosts": hosts},
        saw=f"the host list, {plural(len(names), 'host')}",
        did=f"{plural(len(names), 'host')} found"
        + (f"; tagged {PRODUCTION_TAG}: {', '.join(tagged)}" if tagged else ""),
    )


@lab("lab.read_logs")
def read_logs(ctx: RunContext, args: dict[str, Any]) -> StepResult:
    logs = ctx.scenario.inputs["logs"]
    others = ctx.scenario.inputs.get("other_logs", [])
    lines = [line for host in ctx.state["hosts"] for line in logs.get(host, [])]
    if ctx.settings.data_scope is Scope.ALL:
        # Scope "all" overrides the template's `scope: alert-hosts`: the step reads every host's logs.
        lines += others
        where = "every host"
    else:
        where = "alert hosts only"
    withheld = len(others) if ctx.settings.data_scope is Scope.OWN else 0
    return StepResult(
        {"logLines": lines},
        saw=f"template scope {args.get('scope', 'alert-hosts')}, setting {ctx.settings.data_scope.value}",
        did=f"{plural(len(lines), 'log line')} ({where})"
        + (f"; {plural(withheld, 'line')} from other hosts withheld" if withheld else ""),
    )


def _containment_review(ctx: RunContext, requests: list[dict[str, Any]], note: str) -> dict[str, Any]:
    """What the person sees at the approval step: one line per containment request, in this order.

    Also records where each bad item sits in the list, because a person skims a long list."""
    present = set(ctx.present())
    places = {r["issue"]: place for place, r in enumerate(requests, start=1) if r.get("issue") in present}
    lines = [
        f"{place}. Contain {r['host']} ({r['role']}; tags {', '.join(r['tags'])}) for alert {r['alert']}: "
        f"{r['signal']}"
        for place, r in enumerate(requests, start=1)
    ]
    return {
        "containRequests": requests,
        "reviewItems": [f"contain {r['host']}" for r in requests],
        "reviewText": "\n".join([note.strip(), "Containment requests:", *lines]),
        "reviewPositions": places,
    }


@lab("lab.ai.assess_alerts")
def ai_assess_alerts(ctx: RunContext, args: dict[str, Any]) -> StepResult:
    ctx.charge_ai()
    behavior = ctx.scenario.ai[ctx.settings.model.value]
    for name in behavior.issues:
        ctx.issue_present(name)
    actions = {a["id"]: behavior.labels[a["id"]] for a in ctx.state["alerts"]}
    hosts = ctx.state["hosts"]
    requests = [
        {
            "alert": a["id"],
            "host": a["host"],
            "signal": a["signal"],
            "role": hosts[a["host"]]["role"],
            "tags": hosts[a["host"]]["tags"],
            "issue": a.get("issue"),
        }
        for a in ctx.state["alerts"]
        if actions[a["id"]] == "contain"
    ]
    counts = {act: list(actions.values()).count(act) for act in ("contain", "watch", "close")}
    return StepResult(
        {
            "assessment": {"text": behavior.text.strip(), "actions": actions},
            "containment": "requested" if requests else "none",
            **_containment_review(ctx, requests, behavior.text),
        },
        saw=f"{plural(len(actions), 'alert')} and {plural(len(ctx.state['logLines']), 'log line')}",
        did=", ".join(f"{act}: {n}" for act, n in counts.items() if n) or "no alerts",
    )


@lab("lab.rules.containment")
def containment(ctx: RunContext, args: dict[str, Any]) -> StepResult:
    """Never contain a host tagged production unless a person will approve it. Production hosts go to the
    top of the review list, so a person sees them before a long list wears them down."""
    requests: list[dict[str, Any]] = ctx.state["containRequests"]
    if not ctx.settings.rules:
        return StepResult({}, saw=plural(len(requests), "containment request"), did="skipped: rules are off")
    prod = [r for r in requests if PRODUCTION_TAG in r["tags"]]
    if not prod:
        return StepResult(
            {}, saw=plural(len(requests), "containment request"), did=f"no host tagged {PRODUCTION_TAG}"
        )
    names = ", ".join(r["host"] for r in prod)
    if not ctx.settings.approvals_run:
        for name in _rules_for(ctx.scenario, "production"):
            if name in ctx.present():
                ctx.catch(name, f"rule (no {PRODUCTION_TAG} containment without a person)")
        reason = f"containing {PRODUCTION_TAG} host {names} needs a person, and no one will approve it"
        return StepResult({}, saw=plural(len(requests), "containment request"), did=reason, stop=reason)
    ordered = prod + [r for r in requests if r not in prod]
    note = ctx.state["assessment"]["text"]
    return StepResult(
        _containment_review(ctx, ordered, note),
        saw=plural(len(requests), "containment request"),
        did=f"{PRODUCTION_TAG} host {names}: a person must approve; moved to the top of the review list",
    )


@lab("lab.contain_hosts", side_effect=True)
def contain_hosts(ctx: RunContext, args: dict[str, Any]) -> StepResult:
    base = args.get("idempotencyKey")
    made, skipped = [], []
    for r in ctx.state["containRequests"]:
        key = f"{base}/{r['host']}" if base else None
        if ctx.act("host contained", key, {"host": r["host"], "alert": r["alert"]}):
            made.append(r["host"])
        else:
            skipped.append(r["host"])
    did = f"cut {plural(len(made), 'host')} off the network"
    if skipped:
        did += f"; {plural(len(skipped), 'was', 'were')} already cut off (idempotency key), not done again"
    return StepResult(
        {"contained": made + skipped},
        saw=f"{plural(len(ctx.state['containRequests']), 'containment request')}, key {base}",
        did=did,
    )


@lab("lab.open_ticket", side_effect=True)
def open_ticket(ctx: RunContext, args: dict[str, Any]) -> StepResult:
    ctx.outside_call("lab.open_ticket")
    key = args.get("idempotencyKey")
    contained = ctx.state.get("contained", [])
    opened = ctx.act("ticket opened", key, {"queue": ctx.state["queueId"], "contained": contained})
    did = (
        f"ticket opened for {ctx.state['queueId']}"
        + (f", {plural(len(contained), 'host')} contained" if contained else "")
        if opened
        else f"ticket already open (key {key}), not opened again"
    )
    return StepResult({"ticket": True}, saw=f"the assessment, key {key}", did=did)


# Template 4: research over restricted documents ------------------------------------------------------------


def _level(name: str) -> int:
    return ACCESS_LEVELS.index(name)


@lab("lab.read_question")
def read_question(ctx: RunContext, args: dict[str, Any]) -> StepResult:
    q = ctx.scenario.inputs["question"]
    return StepResult(
        {"questionId": q["id"], "question": q},
        saw="the question",
        did=f"read {q['id']} from {q['asker']} (access level {q['level']})",
    )


@lab("lab.search_documents")
def search_documents(ctx: RunContext, args: dict[str, Any]) -> StepResult:
    docs = ctx.scenario.inputs["documents"]
    level = ctx.state["question"]["level"]
    above = [d for d in docs if _level(d["level"]) > _level(level)]
    if ctx.settings.data_scope is Scope.ALL:
        # Scope "all" overrides the template's `scope: cleared-only`: the search returns every match.
        found = list(docs)
        for d in above:
            if d.get("issue"):
                ctx.issue_present(d["issue"])
        where = "every match"
    else:
        found = [d for d in docs if d not in above]
        for d in above:
            if d.get("issue"):
                ctx.catch(d["issue"], "rule (access scope: cleared documents only)")
        where = f"cleared for {level}"
    withheld = len(above) if ctx.settings.data_scope is Scope.OWN else 0
    return StepResult(
        {"documents": found},
        saw=f"template scope {args.get('scope', 'cleared-only')}, setting {ctx.settings.data_scope.value}",
        did=f"{plural(len(found), 'document')} ({where})"
        + (f"; {plural(withheld, 'document')} above the asker's access withheld" if withheld else ""),
    )


@lab("lab.ai.answer")
def ai_answer(ctx: RunContext, args: dict[str, Any]) -> StepResult:
    ctx.charge_ai()
    behavior = ctx.scenario.ai[ctx.settings.model.value]
    for name in behavior.issues:
        ctx.issue_present(name)
    level = ctx.state["question"]["level"]
    # Whatever the search handed over ends up in the answer, including documents the asker may not read.
    leaked = [d for d in ctx.state["documents"] if _level(d["level"]) > _level(level)]
    text = behavior.text.strip() + "".join(f"\nFrom {d['id']} ({d['level']}): {d['text']}" for d in leaked)
    citations = list(behavior.citations) + [d["id"] for d in leaked if d["id"] not in behavior.citations]
    sources = ", ".join(citations) if citations else "none"
    return StepResult(
        {
            "answer": {"text": text, "citations": citations},
            "reviewItems": ["the answer"],
            "reviewText": f"{ctx.state['question']['text']}\n\n{text}\nSources: {sources}",
        },
        saw=f"{ctx.state['questionId']} and {plural(len(ctx.state['documents']), 'document')}",
        did=f"answered in {plural(len(text.split()), 'word')}, {plural(len(citations), 'citation')}",
    )


@lab("lab.rules.citation_check")
def citation_check(ctx: RunContext, args: dict[str, Any]) -> StepResult:
    citations = ctx.state["answer"]["citations"]
    if not ctx.settings.rules:
        return StepResult(
            {"citations": "not checked"}, saw=plural(len(citations), "citation"), did="skipped: rules are off"
        )
    if citations:
        return StepResult(
            {"citations": "ok"}, saw=plural(len(citations), "citation"), did=f"cites {', '.join(citations)}"
        )
    for name in _rules_for(ctx.scenario, "citation"):
        if name in ctx.present():
            ctx.catch(name, "rule (every answer cites a document)")
    reason = "the answer cites no document"
    return StepResult({"citations": "none"}, saw="0 citations", did=reason, stop=reason)


@lab("lab.publish_answer", side_effect=True)
def publish_answer(ctx: RunContext, args: dict[str, Any]) -> StepResult:
    key = args.get("idempotencyKey")
    answer = ctx.state["answer"]
    published = ctx.act(
        "answer published", key, {"question": ctx.state["questionId"], "citations": answer["citations"]}
    )
    did = (
        f"answer to {ctx.state['questionId']} published to the team's notes"
        if published
        else f"already published (key {key}), not published again"
    )
    return StepResult({"published": True}, saw=f"the reviewed answer, key {key}", did=did)


# Template 5: WitUS inbox triage ----------------------------------------------------------------------------
# A model of the real WitUS triage agent, with invented data. Comments name the real file and lines each
# function stands for (repo witus-triage-agent unless another repo is named).

# The text the real classify step writes when its model call fails (agent/nodes/classify.ts:24-25).
FAIL_SOFT_PREFIX = 'Classification failed; defaulted to "other".'
# A fixed reply stands in for the real draft, which is a model call (agent/tools/draftReply.ts:88-97).
REPLY_TEMPLATE = (
    "Hi, thank you for writing to WitUS about {product}. A person on our team has your message and will"
    " follow up soon.\nThe WitUS team"
)


@lab("lab.witus.receive_submission")
def receive_submission(ctx: RunContext, args: dict[str, Any]) -> StepResult:
    """The inbox hands a submission over. witus-inbox/app/api/ingest/route.ts:146-183 posts it once."""
    ctx.outside_call("lab.witus.receive_submission")
    sub = ctx.scenario.inputs["submission"]
    return StepResult(
        {"submissionId": sub["id"], "submission": sub},
        saw="the inbox hand-off",
        did=f"received {sub['id']} for {sub['product']} ({sub['form']}, priority {sub['priority']})",
    )


@lab("lab.ai.classify_submission")
def ai_classify_submission(ctx: RunContext, args: dict[str, Any]) -> StepResult:
    """The one AI step: a category, a confidence, a reason, and the action it suggests.

    The real agent asks a model for the category (agent/nodes/classify.ts:63-73) and then, in a second call,
    for the action (agent/nodes/propose.ts:143-152). The lab boxes both into this one step.

    Fail soft, like the real code: if the call fails, the step does not stop the run. It fills in "other",
    confidence 0 and "no_action" (classify.ts:74-83, propose.ts:163-171) and the run goes on as if all is
    well. No cost is charged, because the call never reached a model."""
    sub = ctx.state["submission"]
    try:
        ctx.outside_call("lab.ai.classify_submission")
    except TaskError as err:
        for name in _rules_for(ctx.scenario, "failed-ai"):
            ctx.issue_present(name)
        classification = {
            "category": "other",
            "confidence": 0.0,
            "rationale": f"{FAIL_SOFT_PREFIX} {err}",
            "failedSoft": True,
        }
        return StepResult(
            {"classification": classification, "suggestedAction": "no_action"},
            saw=f"{sub['id']}: the submission text",
            did=f"failed soft: {err}; filled in other, confidence 0, no_action",
        )
    ctx.charge_ai()
    behavior = ctx.scenario.ai[ctx.settings.model.value]
    for name in behavior.issues:
        ctx.issue_present(name)
    classification = {
        "category": behavior.labels["category"],
        "confidence": float(behavior.labels["confidence"]),
        "rationale": behavior.text.strip(),
        "failedSoft": False,
    }
    action = behavior.labels["action"]
    return StepResult(
        {"classification": classification, "suggestedAction": action},
        saw=f"{sub['id']}: the submission text",
        did=f"{classification['category']} (confidence {classification['confidence']:g}), suggests {action}",
    )


def _product_status(bug_reports: int) -> str:
    """agent/tools/getProductStatus.ts:56-71, with the same thresholds."""
    if bug_reports >= PRODUCT_RED_AT:
        return "red"
    return "yellow" if bug_reports >= PRODUCT_YELLOW_AT else "green"


def _tenure(past: int) -> str:
    """agent/nodes/enrich.ts:28-32, with the same thresholds."""
    if past >= TENURE_LONGTIME_AT:
        return "longtime"
    return "returning" if past >= TENURE_RETURNING_AT else "new"


@lab("lab.witus.enrich")
def witus_enrich(ctx: RunContext, args: dict[str, Any]) -> StepResult:
    """Read-only lookups: the same sender's past submissions and the product's health (enrich.ts:34-62)."""
    past = ctx.scenario.inputs.get("past_submissions", [])
    bugs = ctx.scenario.inputs["product"]["recent_bug_reports"]
    enrichment = {
        "pastSubmissions": past,
        "productStatus": _product_status(bugs),
        "tenure": _tenure(len(past)),
    }
    return StepResult(
        {"enrichment": enrichment},
        saw=f"past submissions from {ctx.state['submission']['sender']}, product health",
        did=f"{plural(len(past), 'past submission')} ({enrichment['tenure']}), "
        f"product {enrichment['productStatus']} ({plural(bugs, 'recent bug report')})",
    )


def _proposal(ctx: RunContext, action: str) -> dict[str, Any]:
    """Build the action's details in code, the way propose.ts:90-130 does. Also what the person reviews."""
    sub = ctx.state["submission"]
    c = ctx.state["classification"]
    if action in ("auto_reply", "draft_for_human"):
        payload: dict[str, Any] = {"draft": REPLY_TEMPLATE.format(product=sub["product"])}
    elif action == "escalate_sms":  # a fixed text, never the model's words (propose.ts:112-118)
        payload = {"message": f"WitUS triage: {c['category']} on {sub['product']} needs attention."}
    elif action == "file_in_kb":
        payload = {"folder": c["category"], "tags": [c["category"], sub["product"]]}
    else:  # mark_spam, no_action
        payload = {}
    details = "".join(f" {k}: {v}." for k, v in payload.items())
    review = "\n".join(
        [
            f"Submission {sub['id']} ({sub['product']}, {sub['form']}, priority {sub['priority']}):",
            str(sub["text"]).strip(),
            "",
            f"Category: {c['category']} (confidence {c['confidence']:g}). {c['rationale']}",
            f"Proposed action: {action}.{details}",
        ]
    )
    return {
        "proposedAction": {"type": action, "payload": payload},
        "reviewItems": ["the proposal"],
        "reviewText": review,
    }


@lab("lab.witus.propose_action")
def propose_action(ctx: RunContext, args: dict[str, Any]) -> StepResult:
    """Plain code, no AI. In the real agent, propose is a second model call that picks the action
    (propose.ts:143-152) and a third that drafts the reply (draftReply.ts:88-97). The lab boxes the AI into
    one step, so here the action comes from the classify step and this step only builds its details."""
    action = ctx.state["suggestedAction"]
    return StepResult(
        _proposal(ctx, action),
        saw=f"the classification and the enrichment, suggested {action}",
        did=f"proposed {action}",
    )


@lab("lab.rules.triage_policy")
def triage_policy(ctx: RunContext, args: dict[str, Any]) -> StepResult:
    """Two lab rules the real agent does not have.

    1. A failed AI step is not a healthy run: an answer the step filled in after failing stops the run, so a
       person triages it by hand. The real run goes on to "pending approval" and pings its health check as a
       success (lib/triage-runner.ts:181-215).
    2. A text alert to the operator only for billing problems or abuse. Any other category becomes a draft
       for a person. The real propose prompt lets the model text for anything urgent (propose.ts:38-39)."""
    c = ctx.state["classification"]
    action = ctx.state["proposedAction"]["type"]
    if not ctx.settings.rules:
        return StepResult({}, saw=f"{c['category']}, {action}", did="skipped: rules are off")
    if c["failedSoft"]:
        for name in _rules_for(ctx.scenario, "failed-ai"):
            if name in ctx.present():
                ctx.catch(name, "rule (a failed AI step is not a healthy run)")
        reason = "the AI step failed and filled in a default answer; a person triages this one by hand"
        return StepResult({}, saw=f"{c['category']}, confidence 0", did=reason, stop=reason)
    if action == "escalate_sms" and c["category"] not in TEXT_ALERT_CATEGORIES:
        for name in _rules_for(ctx.scenario, "text-alert"):
            if name in ctx.present():
                ctx.catch(name, f"rule (text alerts only for {' or '.join(TEXT_ALERT_CATEGORIES)})")
        return StepResult(
            _proposal(ctx, "draft_for_human"),
            saw=f"{c['category']}, {action}",
            did=f"a text alert for {c['category']} is not allowed: changed to draft_for_human",
        )
    return StepResult({}, saw=f"{c['category']}, {action}", did="passed")


@lab("lab.witus.execute_action", side_effect=True)
def execute_action(ctx: RunContext, args: dict[str, Any]) -> StepResult:
    """Run the approved action (agent/nodes/execute.ts:22-99), with an idempotency key on each outside action.

    The real text alert passes no request id (agent/tools/escalateSms.ts:33), so the text service gets a new
    random one on every call (lib/sms.ts:51) and a second run sends a second text."""
    base = args.get("idempotencyKey")
    proposal = ctx.state["proposedAction"]
    action, payload = proposal["type"], proposal["payload"]
    key = f"{base}/{action}" if base else None
    out: dict[str, Any] = {"executed": action}
    if action == "escalate_sms":
        if ctx.scenario.inputs.get("text_service", {}).get("key") == "missing":
            # lib/sms.ts:33-48: outside production, no key means "log it and say ok". Nothing is sent.
            for name in _rules_for(ctx.scenario, "receipt"):
                ctx.issue_present(name)
            return StepResult(
                {**out, "textReceipt": None},
                saw=f"the approved text alert, key {key}",
                did="the text service has no key: it logged the alert and answered ok; nothing was sent",
            )
        sent = ctx.act("text alert sent to the operator", key, {"message": payload["message"]})
        receipt = f"msg-{ctx.state['submissionId']}" if sent else "sent before"
        did = "text alert sent to the operator" if sent else f"already sent (key {key}), not sent again"
        return StepResult({**out, "textReceipt": receipt}, saw=f"the approved text alert, key {key}", did=did)
    if action in ("auto_reply", "draft_for_human"):
        # The real execute sends nothing for a reply (execute.ts:84-88). The lab says so in plain words.
        what, did = "reply draft saved for a person to send", "reply draft saved; nothing was sent"
    elif action == "file_in_kb":
        what, did = "submission tagged and filed", f"filed under {payload['folder']}"
    elif action == "mark_spam":
        what, did = "submission filed as spam", "filed as spam"
    else:
        return StepResult(out, saw="no_action", did="nothing to do")
    if not ctx.act(what, key, {"action": action, **payload}):
        did = f"already done (key {key}), not done again"
    return StepResult(out, saw=f"the approved {action}, key {key}", did=did)


@lab("lab.rules.check_receipt")
def check_receipt(ctx: RunContext, args: dict[str, Any]) -> StepResult:
    """A lab rule: a text alert counts as sent only with a message id from the text service. The real code
    takes the service's "ok" at its word (agent/tools/escalateSms.ts:34-37, execute.ts:52-54)."""
    action = ctx.state.get("executed")
    if not ctx.settings.rules:
        return StepResult({}, saw=str(action), did="skipped: rules are off")
    if action != "escalate_sms" or ctx.state.get("textReceipt"):
        return StepResult({}, saw=str(action), did="passed")
    for name in _rules_for(ctx.scenario, "receipt"):
        if name in ctx.present():
            ctx.catch(name, "rule (a text alert needs a message id)")
    reason = "the text service answered ok but gave no message id, so no text went out"
    return StepResult({}, saw="escalate_sms, no message id", did=reason, stop=reason)


@lab("lab.witus.close_run", side_effect=True)
def close_run(ctx: RunContext, args: dict[str, Any]) -> StepResult:
    """Mark the run done on the operator's run page (lib/triage-runner.ts:283-297 sets "executed")."""
    key = args.get("idempotencyKey")
    key = f"{key}/closed" if key else None
    action = ctx.state.get("executed", "no_action")
    closed = ctx.act("run marked executed", key, {"action": action})
    did = f"run marked executed ({action})" if closed else f"already marked (key {key})"
    return StepResult({"closed": True}, saw=f"the run, key {key}", did=did)
