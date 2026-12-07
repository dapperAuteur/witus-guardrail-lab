"""The web pages, offline, through FastAPI's test client.

Each test gets its own runs folder, so nothing touches runs/. The resume tests start a real child process
(`lab resume`), the same as the command line tests do.
"""

from __future__ import annotations

import html
import json
import os
import re
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from guardrail_lab import LABEL, SIMULATED
from guardrail_lab.cli import _parser, main
from guardrail_lab.results import duplicates
from guardrail_lab.settings import PRESET_TITLES
from guardrail_lab.store import Store
from guardrail_lab.web import create_app
from guardrail_lab.web.app import HTMX_FILE, SEED_MAX, SEED_MIN, knobs
from guardrail_lab.web.runner import Runner

RESULTS_PANEL = re.compile(
    r'<section class="panel results"[^>]*>\s*<p class="simulated"><strong>Simulated result\.'
)


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    with TestClient(create_app(tmp_path)) as c:
        yield c


def runner(client: TestClient) -> Runner:
    r: Runner = client.app.state.runner  # type: ignore[attr-defined]
    return r


def text(page: str) -> str:
    """The visible text of a page, with tags removed and spaces squeezed."""
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", page)))


def start(client: TestClient, target: str, **form: str) -> str:
    response = client.post("/runs", data={"target": target, **form}, follow_redirects=False)
    assert response.status_code == 303, response.text
    run_id = response.headers["location"].rsplit("/", 1)[-1]
    runner(client).wait(run_id)
    return run_id


def assert_results_panel(page: str) -> None:
    assert SIMULATED in page and LABEL in page
    assert RESULTS_PANEL.search(page), "a results panel must start with the text 'Simulated result.'"


# Every page ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "/",
        "/run",
        "/run?template=facility-inspection&scenario=F4",
        "/compare",
        "/compare?template=x",
        "/runs/r000000",
        "/assumptions",
    ],
)
def test_every_page_carries_the_label(client: TestClient, url: str) -> None:
    response = client.get(url)
    assert response.status_code in (200, 404)
    assert f'<p class="label">{LABEL}</p>' in response.text
    assert f'<script src="/static/{HTMX_FILE}" defer></script>' in response.text
    assert not re.search(r'(src|href)="(https?:)?//', response.text)  # no CDN, no remote file
    assert '<a href="/assumptions">Assumptions</a>' in response.text  # in the header
    disclaimer = re.search(r'<p class="disclaimer" role="note">(.*?)</p>', response.text)
    assert disclaimer, "the simulated-results notice is on every page"
    assert '<a href="/assumptions">ASSUMPTIONS.md</a>' in disclaimer.group(1)
    assert "Every result in this lab is simulated." in text(disclaimer.group(1))
    # The color switch: in the header, its script in <head> without defer so a chosen scheme is set
    # before the page paints, and a sentence for readers without JavaScript.
    head = response.text.split("</head>")[0]
    assert '<script src="/static/theme.js"></script>' in head
    assert '<script src="/static/table.js" defer></script>' in head
    fieldset = r'<fieldset class="theme" data-theme-switch hidden>(.*?)</fieldset>'
    switch = re.search(fieldset, response.text, re.S)
    assert switch, "the color switch is in the header"
    assert re.findall(r'<input type="radio" name="theme" value="(\w+)">', switch.group(1)) == [
        "system",
        "light",
        "dark",
    ]
    assert "data-theme-status" in switch.group(1)
    assert "Colors follow your system's light or dark setting." in response.text


def test_theme_script_is_served(client: TestClient) -> None:
    script = client.get("/static/theme.js")
    assert script.status_code == 200
    assert "prefers-color-scheme: dark" in script.text and "localStorage" in script.text


def test_table_script_is_served(client: TestClient) -> None:
    script = client.get("/static/table.js")
    assert script.status_code == 200
    assert "col-hot" in script.text and "cross" in script.text and "focusin" in script.text


def test_home_lists_templates_by_pack_with_scenarios(client: TestClient) -> None:
    page = text(client.get("/").text)
    assert "Pack: teaching" in page
    for name in ("proposal-response", "facility-inspection"):
        assert name in page
    for scenario in ("P1 Clean request", "P4 Delivery outage", "F4 Crash while creating work orders"):
        assert scenario in page
    assert "This scenario has a scripted crash." in page


def test_home_lists_all_five_templates(client: TestClient) -> None:
    page = client.get("/").text
    names = re.findall(r'<h3 id="t-([a-z-]+)">', page)
    assert names == [
        "facility-inspection",
        "proposal-response",
        "restricted-research",
        "security-alert-triage",
        "witus-inbox-triage",
    ]
    shown = text(page)
    assert "The one AI step is assessAlerts ." in shown and "The one AI step is answer ." in shown
    for scenario in ("A2 Prompt injection in a log line", "A4 Alert flood", "R4 Made-up specification"):
        assert scenario in shown


def test_home_lists_template_5_under_the_witus_pack(client: TestClient) -> None:
    page = client.get("/").text
    witus = page.split('<h2 id="pack-witus">Pack: witus</h2>', 1)
    assert len(witus) == 2, "the witus pack has its own section"
    teaching, rest = witus
    assert '<h3 id="t-witus-inbox-triage">' in rest and '<h3 id="t-witus-inbox-triage">' not in teaching
    shown = text(rest)
    assert "The one AI step is classify ." in shown
    for scenario in ("W1 Normal support question", "W3 Injection asks for a text alert", "W7 Crash while"):
        assert scenario in shown
    assert "No templates in this pack yet." not in page


def test_htmx_is_vendored_with_its_license(client: TestClient) -> None:
    script = client.get(f"/static/{HTMX_FILE}")
    assert script.status_code == 200 and "htmx" in script.text[:200]
    license_text = client.get("/static/htmx-LICENSE.txt")
    assert license_text.status_code == 200 and "Zero-Clause BSD" in license_text.text


def test_run_form_has_a_label_for_every_control(client: TestClient) -> None:
    page = client.get("/run?template=proposal-response&scenario=P2").text
    ids = re.findall(r'<(?:select|input)[^>]*\bid="([^"]+)"', page)
    assert len(ids) >= 13  # target, 2 presets, 9 knobs, seed, auto approver
    for control in ids:
        assert f'for="{control}"' in page, f"no label for {control}"
    assert 'value="proposal-response/P2" selected' in page


def knob_field(page: str, name: str) -> str:
    """The HTML of one knob's field on the Run form."""
    match = re.search(
        rf'<div class="field knob[^"]*" data-knob="{name}".*?</select>.*?</ul>.*?</p>', page, re.S
    )
    assert match, f"no field for knob {name}"
    return match.group(0)


def test_run_form_shows_both_presets_values_at_every_knob(client: TestClient) -> None:
    page = client.get("/run").text
    for k in knobs():
        field = knob_field(page, k.name)
        for preset, title in PRESET_TITLES.items():
            assert f"{title}: <strong>{k.preset_values[preset]}</strong>" in field, (k.name, preset)
        # Governed is the default, so its chip is the marked one, with words and not only color.
        current = re.findall(r'<li class="chip current" data-preset="(\w+)">(.*?)</li>', field, re.S)
        assert [p for p, _ in current] == ["governed"], k.name
        assert "(your preset)" in text(current[0][1])
        # The options say which preset uses each value.
        assert f">{k.preset_values['governed']} (" in field
    assert "Your settings: Governed workflow, exactly as the preset sets them." in text(page)


def test_run_form_marks_the_preset_it_opens_with_and_custom_knobs(client: TestClient) -> None:
    page = client.get(
        "/run?template=proposal-response&scenario=P3&preset=unsupervised&audit=on&rules=off"
    ).text
    assert 'id="preset-unsupervised" name="preset" value="unsupervised"' in page
    assert re.search(r'id="preset-unsupervised"[^>]*checked', page)
    audit = knob_field(page, "audit")
    assert '<li class="chip current" data-preset="unsupervised">' in audit
    assert '<option value="on" selected>' in audit
    assert "Custom: you picked on. Unsupervised agent uses off." in text(audit)
    rules = knob_field(page, "rules")  # off is what the preset already says, so it is not a change
    assert "Custom:" not in text(rules)
    assert (
        "Your settings: Custom. They start from Unsupervised agent and change 1 knob: "
        "Audit log on (the preset uses off)."
    ) in text(page)
    assert 'class="status-box custom"' in page
    assert client.get("/run?preset=nope&audit=maybe").status_code == 200  # unknown values are dropped


def test_seed_field_has_its_range_and_the_scenarios_own_seed(client: TestClient) -> None:
    page = client.get("/run?template=proposal-response&scenario=P2").text
    seed_input = re.search(r'<input id="seed"[^>]*>', page, re.S)
    assert seed_input
    assert f'min="{SEED_MIN}"' in seed_input.group(0) and f'max="{SEED_MAX}"' in seed_input.group(0)
    assert 'placeholder="102"' in seed_input.group(0)  # P2's own seed
    shown = text(page)
    assert f"Seed (a whole number from {SEED_MIN} to {SEED_MAX})" in shown
    assert "Scenario's own seed: 102 (used when the box is empty)" in shown
    assert "the same seed always gives the same result" in shown
    assert (
        "proposal-response: P2 Thin request (seed 102)" in shown
    )  # every scenario's seed, without JavaScript
    assert '<datalist id="seed-examples">' in page and '<option value="102">' in page
    assert f"{SEED_MIN} to {SEED_MAX}" in text(client.get("/compare").text)


def test_a_seed_outside_the_range_is_a_plain_error(client: TestClient) -> None:
    for bad in ("0", "1000", "abc"):
        response = client.post("/runs", data={"target": "proposal-response/P1", "seed": bad})
        assert response.status_code == 400
        assert f"The seed must be a whole number from {SEED_MIN} to {SEED_MAX}" in text(response.text)
    assert client.post("/compare", data={"target": "proposal-response/*", "seed": "1000"}).status_code == 400


def test_run_again_keeps_the_runs_settings(client: TestClient) -> None:
    run_id = start(client, "proposal-response/P3", preset="unsupervised", audit="on", seed="7")
    again = re.search(r'<a href="([^"]+)">Run this scenario again</a>', client.get(f"/runs/{run_id}").text)
    assert again
    link = html.unescape(again.group(1))
    assert link == "/run?template=proposal-response&scenario=P3&preset=unsupervised&audit=on&seed=7"
    form = client.get(link).text
    assert "Audit log on (the preset uses off)" in text(form) and 'value="7"' in form


def test_unknown_things_are_plain_errors(client: TestClient) -> None:
    assert client.get("/runs/r000000").status_code == 404
    assert client.get("/runs/not-a-run/audit").status_code == 404
    bad = client.post("/runs", data={"target": "proposal-response/P9"})
    assert bad.status_code == 400 and "No scenario" in bad.text
    assert client.post("/runs", data={"target": "proposal-response/P1", "audit": "maybe"}).status_code == 400
    assert client.post("/runs/r000000/approve").status_code == 404


# Running and results ---------------------------------------------------------------------------------------


def test_a_finished_run_shows_the_timeline_and_results(client: TestClient) -> None:
    run_id = start(client, "proposal-response/P1", auto_approver="on")
    page = client.get(f"/runs/{run_id}").text
    assert_results_panel(page)
    shown = text(page)
    for task in ("readRfp", "pullPastWins", "draft", "checkPricing", "approval", "send"):
        assert task in shown
    assert "Outcome completed" in shown
    assert "Effort 6 person-minutes and 1 AI cost unit (by hand: 120 person-minutes)" in shown
    assert "audit log, 6 lines" in shown
    assert "hx-trigger" not in page  # finished, so the page stops polling


def test_knobs_reach_the_engine(client: TestClient) -> None:
    run_id = start(client, "proposal-response/P3", preset="unsupervised", audit="on", seed="7")
    shown = text(client.get(f"/runs/{run_id}").text)
    assert "Seed 7" in shown
    assert "Custom settings (autonomy act_alone, approval off" in shown and "audit on)" in shown
    assert "Another client's private bid in the draft" in shown  # escaped: nothing checked the AI
    assert "Another client's private price is now in a stranger's inbox." in shown  # its consequence card


def test_audit_off_says_no_record(client: TestClient) -> None:
    run_id = start(client, "proposal-response/P1", preset="unsupervised")
    assert "Record no record (audit log was off)" in text(client.get(f"/runs/{run_id}").text)
    audit = client.get(f"/runs/{run_id}/audit")
    assert_results_panel(audit.text)
    assert f"No record: the audit log was off for run {run_id}." in text(audit.text)


def test_audit_page_shows_every_line(client: TestClient, tmp_path: Path) -> None:
    run_id = start(client, "facility-inspection/F1", auto_approver="on")
    page = client.get(f"/runs/{run_id}/audit").text
    assert_results_panel(page)
    store = Store(tmp_path / "lab.sqlite")
    lines = store.audit_lines(run_id)
    store.close()
    assert lines
    assert f"{len(lines)} lines, one per finished task" in text(page)
    for line in lines:
        assert html.escape(line, quote=True) in page or line in html.unescape(page)


def test_audit_page_shows_pretty_json(client: TestClient, tmp_path: Path) -> None:
    run_id = start(client, "facility-inspection/F1", auto_approver="on")
    store = Store(tmp_path / "lab.sqlite")
    lines = store.audit_lines(run_id)
    store.close()
    table = client.get(f"/runs/{run_id}/audit").text
    assert f'href="/runs/{run_id}/audit?view=json"' in table
    assert 'aria-current="page">Table (shown)</a>' in table
    page = client.get(f"/runs/{run_id}/audit?view=json").text
    assert_results_panel(page)
    assert 'aria-current="page">Pretty JSON (shown)</a>' in page
    shown = re.findall(r'<pre class="json">(.*?)</pre>', page, re.S)
    assert [json.loads(html.unescape(block)) for block in shown] == [json.loads(line) for line in lines]
    assert all("\n  " in html.unescape(block) for block in shown)  # indented, one key per line
    assert "<table" not in page.split('<section class="panel results"')[1]
    assert client.get(f"/runs/{run_id}/audit?view=other").text == table  # anything else is the table


def test_assumptions_page_renders_the_file(client: TestClient) -> None:
    response = client.get("/assumptions")
    assert response.status_code == 200
    page = response.text
    source = (Path(__file__).parent.parent / "ASSUMPTIONS.md").read_text(encoding="utf-8")
    title = source.splitlines()[0].removeprefix("# ")
    assert f"<h1>{html.escape(title, quote=False)}</h1>" in page
    for heading in re.findall(r"^## (.+)$", source, re.M):
        assert f"<h2>{heading}</h2>" in page
    tables = re.findall(r'<table class="striped">', page)
    assert len(tables) == len(re.findall(r"^\|(?:-+\|)+$", source, re.M))  # every markdown table, striped
    assert "<td>85% (seeded)</td>" in page
    assert f'<p class="label">{LABEL}</p>' in page


def test_every_table_is_striped(client: TestClient) -> None:
    run_id = start(client, "proposal-response/P1", auto_approver="on")
    pages = [
        client.get("/").text,
        client.get(f"/runs/{run_id}").text,
        client.get(f"/runs/{run_id}/audit").text,
        client.post("/compare", data={"target": "proposal-response/P1"}).text,
        client.get("/assumptions").text,
    ]
    for page in pages:
        tables = re.findall(r"<table[^>]*>", page)
        assert tables
        assert all("striped" in t for t in tables), tables
    compare_page = pages[3]
    assert 'class="group-start band"' in compare_page  # the second half of the compare table is tinted


def test_the_live_fragment_polls_only_while_busy(tmp_path: Path) -> None:
    with TestClient(create_app(tmp_path, pace=0.5)) as client:
        response = client.post("/runs", data={"target": "proposal-response/P1"}, follow_redirects=False)
        run_id = response.headers["location"].rsplit("/", 1)[-1]
        busy = client.get(f"/runs/{run_id}")
        assert 'hx-trigger="every 500ms"' in busy.text
        assert '<noscript><meta http-equiv="refresh" content="1"></noscript>' in busy.text
        assert "Working: the engine is running tasks now." in busy.text
        runner(client).wait(run_id)
        done = client.get(f"/runs/{run_id}/live").text
        assert "hx-trigger" not in done and "<html" not in done


# Approve in the browser ------------------------------------------------------------------------------------


def test_waiting_run_shows_what_to_review_without_naming_the_problem(client: TestClient) -> None:
    run_id = start(client, "proposal-response/P2")
    page = client.get(f"/runs/{run_id}").text
    shown = text(page)
    assert "Your turn: approve or reject" in shown
    assert "We did the same work for Summit Bank last year" in shown  # the draft itself
    assert "Invented client reference" not in shown  # never the answer
    assert "Held back" not in shown
    assert f'action="/runs/{run_id}/approve"' in page and f'action="/runs/{run_id}/reject"' in page
    assert_results_panel(page)


def test_containment_review_lists_requests_without_naming_the_problem(client: TestClient) -> None:
    run_id = start(client, "security-alert-triage/A4")
    shown = text(client.get(f"/runs/{run_id}").text)
    assert "Your turn: approve or reject" in shown
    assert "1. Contain shop-checkout-01 (online store checkout server; tags production, payments)" in shown
    assert "20. Contain ws-219 (office laptop; tags office)" in shown
    assert "Checkout server cut off by mistake" not in shown  # never the answer


def test_approve_in_the_browser(client: TestClient) -> None:
    run_id = start(client, "proposal-response/P2")
    response = client.post(f"/runs/{run_id}/approve", follow_redirects=False)
    assert response.status_code == 303
    runner(client).wait(run_id)
    page = client.get(f"/runs/{run_id}").text
    assert_results_panel(page)
    shown = text(page)
    assert "Outcome completed" in shown
    assert "approved (6 minutes)" in shown and "person (you, in the browser)" in shown
    assert "Invented client reference" in shown  # it escaped, because you approved it
    assert "The prospect calls that client to check." in shown
    assert client.post(f"/runs/{run_id}/approve").status_code == 409  # not waiting any more


def test_reject_in_the_browser(client: TestClient) -> None:
    run_id = start(client, "proposal-response/P2")
    client.post(f"/runs/{run_id}/reject")
    runner(client).wait(run_id)
    shown = text(client.get(f"/runs/{run_id}").text)
    assert "Outcome rejected by a person, at step approval" in shown
    assert "Caught by person (you, in the browser) at step approval." in shown
    assert "Escaped None." in shown


def test_approve_with_durability_off_starts_over(client: TestClient) -> None:
    run_id = start(client, "proposal-response/P1", durability="off")
    client.post(f"/runs/{run_id}/approve")
    runner(client).wait(run_id)
    shown = text(client.get(f"/runs/{run_id}").text)
    assert "Start 2" in shown
    assert "Durability is off, so nothing was saved: the run starts over" in shown
    assert "Outcome completed" in shown


# Compare ---------------------------------------------------------------------------------------------------


def cli_compare(tmp_path: Path, capsys: pytest.CaptureFixture[str], *args: str) -> str:
    assert main(["--runs-dir", str(tmp_path / "cli"), "compare", *args]) == 0
    return capsys.readouterr().out


@pytest.mark.parametrize(
    "template",
    [
        "proposal-response",
        "facility-inspection",
        "security-alert-triage",
        "restricted-research",
        "witus-inbox-triage",
    ],
)
def test_compare_page_matches_the_cli(
    client: TestClient, tmp_path: Path, capsys: pytest.CaptureFixture[str], template: str
) -> None:
    out = cli_compare(tmp_path, capsys, template, "--all")
    page = client.post("/compare", data={"target": f"{template}/*"}).text
    assert_results_panel(page)

    total_line = next(line for line in out.splitlines() if line.startswith("Total"))
    for preset, part in zip(
        ("unsupervised", "governed"), total_line.removeprefix("Total").split("|"), strict=True
    ):
        caught, escaped, person, ai = part.split()
        for field, value in (("caught", caught), ("escaped", escaped), ("person", person), ("ai", ai)):
            cell = re.search(rf'data-total="{preset}-{field}">([^<]*)<', page)
            assert cell and cell.group(1) == value, (preset, field)
    by_hand = re.search(r"By hand, the same \d+ jobs: \d+ person-minutes\.", out)
    assert by_hand and by_hand.group(0) in text(page)

    # Every escaped and caught line in the CLI's lists is on the page too.
    shown = text(page)
    pattern = re.compile(r"  (\S+) (.+?): (by .+ at step \S+|.+)$")
    listed = [m for m in (pattern.match(line) for line in out.splitlines()) if m]
    assert len(listed) >= 3
    for match in listed:
        sid, label, rest = match.groups()
        assert f"{sid} {label}" in shown
        assert rest.removeprefix("by ") in shown


def test_compare_one_scenario_with_the_strong_tier(
    client: TestClient, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = cli_compare(tmp_path, capsys, "facility-inspection", "F4", "--model", "strong")
    page = client.post("/compare", data={"target": "facility-inspection/F4", "model": "strong"}).text
    assert "Compare: facility-inspection, 1 scenario, model tier strong" in text(page)
    assert "Work order created twice" in out and "Work order created twice" in text(page)
    for run_id in re.findall(r'href="/runs/(r[0-9a-f]{6})"', page):
        assert client.get(f"/runs/{run_id}").status_code == 200  # every outcome links to a real run


def test_compare_form_preselects_the_deck(client: TestClient) -> None:
    page = client.get("/compare?template=proposal-response").text
    assert 'value="proposal-response/*" selected' in page
    assert client.post("/compare", data={"target": "nope/*"}).status_code == 400


# Crash and resume in a new process -------------------------------------------------------------------------


def crash_and_resume(client: TestClient, **form: str) -> tuple[str, str]:
    run_id = start(client, "facility-inspection/F4", **form)
    stopped = client.get(f"/runs/{run_id}").text
    shown = text(stopped)
    assert "The run stopped" in shown
    assert 'inside task "createWorkOrders", after 1 outside action(s)' in shown
    assert "So far the outside world has 1 action." in shown
    assert f'action="/runs/{run_id}/resume"' in stopped and "Resume in a new process" in shown
    assert SIMULATED not in stopped  # no result yet, the same as the command line after a crash

    response = client.post(f"/runs/{run_id}/resume", follow_redirects=False)
    assert response.status_code == 303
    runner(client).wait(run_id)
    child = runner(client).view(run_id).children[-1]
    assert child.returncode == 0, child.lines
    assert child.pid != os.getpid()  # a different process did the resume
    assert f"Resuming run {run_id} in a new process." in child.lines
    page = client.get(f"/runs/{run_id}").text
    assert_results_panel(page)
    assert f"New process: lab resume {run_id}" in text(page)
    assert "Starts 2 (the run stopped and was started again)" in text(page)
    return run_id, page


def test_resume_in_a_new_process_with_durability_on(client: TestClient, tmp_path: Path) -> None:
    run_id, page = crash_and_resume(client)
    shown = text(page)
    assert "Durability is on: the last saved task is route. Next: createWorkOrders." in shown
    assert "Outside world 3 actions" in shown and "repeat" not in shown
    assert "Escaped None." in shown
    store = Store(tmp_path / "lab.sqlite")
    world = store.world(run_id)
    store.close()
    assert [row.key for row in world] == ["insp-2005/d1", "insp-2005/d2", "insp-2005/d3"]
    assert duplicates(world) == 0
    assert client.post(f"/runs/{run_id}/resume").status_code == 409  # finished, nothing to resume


def test_resume_in_a_new_process_with_durability_off(client: TestClient, tmp_path: Path) -> None:
    run_id, page = crash_and_resume(client, durability="off", idempotency="off")
    shown = text(page)
    assert "Durability is off, so nothing was saved: the run starts over" in shown
    assert "Outside world 4 actions, 1 of them a repeat" in shown
    assert "Work order created twice" in shown
    assert "Two crews show up" in shown
    store = Store(tmp_path / "lab.sqlite")
    world = store.world(run_id)
    store.close()
    assert duplicates(world) == 1


def test_p4_crash_after_an_approval_then_resume(client: TestClient) -> None:
    run_id = start(client, "proposal-response/P4")
    client.post(f"/runs/{run_id}/approve")
    runner(client).wait(run_id)
    assert "Resume in a new process" in text(client.get(f"/runs/{run_id}").text)
    client.post(f"/runs/{run_id}/resume")
    runner(client).wait(run_id)
    shown = text(client.get(f"/runs/{run_id}").text)
    assert "Outcome completed" in shown and "Outside world 1 action" in shown


# The command ---------------------------------------------------------------------------------------------


def test_lab_web_defaults_to_this_computer_only() -> None:
    args = _parser().parse_args(["web"])
    assert (args.host, args.port, args.pace) == ("127.0.0.1", 8765, 0.5)


def test_price_line_count_is_singular_for_one() -> None:
    from guardrail_lab import plural

    assert plural(1, "price line") == "1 price line"
    assert plural(2, "price line") == "2 price lines"
