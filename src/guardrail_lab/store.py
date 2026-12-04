"""SQLite storage. Durability in the lab is real: this file is what lets a new process pick up a crashed run.

Two kinds of tables live here, and the difference is the lesson:

* Always written, whatever the settings: the run's job card (`runs`), the outside world (`world`, `calls`),
  the bill (`meter`) and, when audit is on, the audit log (`audit`). These model things that exist outside
  the workflow engine: a sent email stays sent and the model provider still charges you, even if the engine
  forgets everything.
* Written only when durability is on: `checkpoints`, one row per finished task. This is the engine's memory.
  Without it, a rerun has to start from the first task.

Every write commits at once (autocommit), so a crash right after a write never loses it.
"""

from __future__ import annotations

import json
import secrets
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY, template TEXT NOT NULL, scenario TEXT NOT NULL, seed INTEGER NOT NULL,
    settings TEXT NOT NULL, auto_approver INTEGER NOT NULL, status TEXT NOT NULL, detail TEXT NOT NULL,
    starts INTEGER NOT NULL DEFAULT 0, clock REAL NOT NULL DEFAULT 0, crash_fired INTEGER NOT NULL DEFAULT 0,
    pending_decision TEXT, issues TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS checkpoints (
    run_id TEXT NOT NULL, seq INTEGER NOT NULL, task TEXT NOT NULL, next_index INTEGER NOT NULL,
    state TEXT NOT NULL, issues TEXT NOT NULL, PRIMARY KEY (run_id, seq)
);
CREATE TABLE IF NOT EXISTS world (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL, task TEXT NOT NULL, action TEXT NOT NULL,
    key TEXT, payload TEXT NOT NULL, issues TEXT NOT NULL, start INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS calls (
    run_id TEXT NOT NULL, function TEXT NOT NULL, count INTEGER NOT NULL, PRIMARY KEY (run_id, function)
);
CREATE TABLE IF NOT EXISTS meter (
    run_id TEXT NOT NULL, kind TEXT NOT NULL, amount REAL NOT NULL, task TEXT NOT NULL, start INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS audit (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL, line TEXT NOT NULL
);
"""


@dataclass
class RunRow:
    id: str
    template: str
    scenario: str
    seed: int
    settings: str  # JSON of guardrail_lab.settings.Settings
    auto_approver: bool
    status: str  # running | waiting | completed | rejected | stopped | failed
    detail: str
    starts: int
    clock: float
    crash_fired: bool
    pending_decision: str | None
    issues: str  # JSON, written when the run finishes or waits: bad thing id -> {status, step, by}


@dataclass
class Checkpoint:
    seq: int
    task: str
    next_index: int
    state: dict[str, Any]
    issues: dict[str, dict[str, str]]


@dataclass
class WorldRow:
    task: str
    action: str
    key: str | None
    payload: dict[str, Any]
    issues: list[str]
    start: int


class Store:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.db = sqlite3.connect(path, isolation_level=None)  # autocommit: every write lands at once
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        self.db.close()

    # Runs (the job card) ---------------------------------------------------------------------------------

    def new_run(
        self, template: str, scenario: str, seed: int, settings_json: str, auto_approver: bool
    ) -> str:
        run_id = "r" + secrets.token_hex(3)
        while self.find_run(run_id) is not None:
            run_id = "r" + secrets.token_hex(3)
        self.db.execute(
            "INSERT INTO runs (id, template, scenario, seed, settings, auto_approver, status, detail)"
            " VALUES (?, ?, ?, ?, ?, ?, 'running', '')",
            (run_id, template, scenario, seed, settings_json, int(auto_approver)),
        )
        return run_id

    def find_run(self, run_id: str) -> RunRow | None:
        row = self.db.execute(
            "SELECT id, template, scenario, seed, settings, auto_approver, status, detail, starts, clock,"
            " crash_fired, pending_decision, issues FROM runs WHERE id = ?",
            (run_id,),
        ).fetchone()
        if row is None:
            return None
        values = list(row)
        values[5], values[10] = bool(values[5]), bool(values[10])  # SQLite stores booleans as 0 or 1
        return RunRow(*values)

    def get_run(self, run_id: str) -> RunRow:
        run = self.find_run(run_id)
        if run is None:
            raise KeyError(f"No run {run_id!r} in {self.path}")
        return run

    def update_run(self, run_id: str, **fields: Any) -> None:
        names = ", ".join(f"{name} = ?" for name in fields)
        self.db.execute(f"UPDATE runs SET {names} WHERE id = ?", (*fields.values(), run_id))

    # Checkpoints (only when durability is on) --------------------------------------------------------------

    def save_checkpoint(
        self, run_id: str, task: str, next_index: int, state: dict[str, Any], issues: dict[str, Any]
    ) -> None:
        seq = self.db.execute("SELECT COUNT(*) FROM checkpoints WHERE run_id = ?", (run_id,)).fetchone()[0]
        self.db.execute(
            "INSERT INTO checkpoints VALUES (?, ?, ?, ?, ?, ?)",
            (run_id, seq + 1, task, next_index, json.dumps(state), json.dumps(issues)),
        )

    def last_checkpoint(self, run_id: str) -> Checkpoint | None:
        row = self.db.execute(
            "SELECT seq, task, next_index, state, issues FROM checkpoints WHERE run_id = ?"
            " ORDER BY seq DESC LIMIT 1",
            (run_id,),
        ).fetchone()
        if row is None:
            return None
        return Checkpoint(row[0], row[1], row[2], json.loads(row[3]), json.loads(row[4]))

    # The outside world -------------------------------------------------------------------------------------

    def count_call(self, run_id: str, function: str) -> int:
        """Count one call to an outside service and return the running total (outages key off it)."""
        self.db.execute(
            "INSERT INTO calls VALUES (?, ?, 1)"
            " ON CONFLICT (run_id, function) DO UPDATE SET count = count + 1",
            (run_id, function),
        )
        count: int = self.db.execute(
            "SELECT count FROM calls WHERE run_id = ? AND function = ?", (run_id, function)
        ).fetchone()[0]
        return count

    def record_world(self, run_id: str, row: WorldRow) -> None:
        self.db.execute(
            "INSERT INTO world (run_id, task, action, key, payload, issues, start)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                run_id,
                row.task,
                row.action,
                row.key,
                json.dumps(row.payload),
                json.dumps(row.issues),
                row.start,
            ),
        )

    def world(self, run_id: str) -> list[WorldRow]:
        rows = self.db.execute(
            "SELECT task, action, key, payload, issues, start FROM world WHERE run_id = ? ORDER BY seq",
            (run_id,),
        ).fetchall()
        return [WorldRow(r[0], r[1], r[2], json.loads(r[3]), json.loads(r[4]), r[5]) for r in rows]

    def world_has_key(self, run_id: str, action: str, key: str) -> bool:
        found = self.db.execute(
            "SELECT 1 FROM world WHERE run_id = ? AND action = ? AND key = ?", (run_id, action, key)
        ).fetchone()
        return found is not None

    # The bill ----------------------------------------------------------------------------------------------

    def add_meter(self, run_id: str, kind: str, amount: float, task: str, start: int) -> None:
        self.db.execute("INSERT INTO meter VALUES (?, ?, ?, ?, ?)", (run_id, kind, amount, task, start))

    def meter_total(self, run_id: str, kind: str) -> float:
        total = self.db.execute(
            "SELECT COALESCE(SUM(amount), 0) FROM meter WHERE run_id = ? AND kind = ?", (run_id, kind)
        ).fetchone()[0]
        return float(total)

    # The audit log -----------------------------------------------------------------------------------------

    def append_audit(self, run_id: str, line: dict[str, Any]) -> None:
        self.db.execute("INSERT INTO audit (run_id, line) VALUES (?, ?)", (run_id, json.dumps(line)))

    def audit_lines(self, run_id: str) -> list[str]:
        rows = self.db.execute("SELECT line FROM audit WHERE run_id = ? ORDER BY seq", (run_id,)).fetchall()
        return [r[0] for r in rows]
