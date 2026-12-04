"""Runs the engine for the web pages, one background thread per action, so a page can watch the timeline.

The engine is the same one the command line uses. The runner only adds three things:

* a thread, so the page can poll while tasks finish one by one;
* an optional pace (a real pause after each task) so a viewer can follow along; it does not touch the
  simulated clock or any number;
* "Resume in a new process", which starts `lab resume <run-id>` as a real child process. The child reads
  only what SQLite holds, so what it can pick up is exactly what durability saved.

What the runner keeps in memory (the timeline, notes, the child's output) is display state for this page
server. Results always come from SQLite through results.build_result.
"""

from __future__ import annotations

import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from guardrail_lab.engine import Engine, Event, SimulatedCrash
from guardrail_lab.store import Store
from guardrail_lab.web.evidence import Evidence, build_evidence


@dataclass
class Child:
    """A `lab resume` process the page started."""

    command: list[str]  # what the screen shows, for example ["lab", "resume", "r1a2b3c"]
    pid: int
    lines: list[str] = field(default_factory=list)
    returncode: int | None = None


@dataclass
class Live:
    """Display state for one run while this page server is up."""

    events: list[tuple[int, Event]] = field(default_factory=list)  # (start number, event)
    notes: list[str] = field(default_factory=list)
    review: str | None = None  # what the person reviews at a waiting approval step
    evidence: Evidence | None = None  # cited sources and the text the AI step read, from the run state
    crash: str | None = None  # where the scripted crash stopped the run
    error: str | None = None  # a lab error (not a simulated outcome)
    children: list[Child] = field(default_factory=list)
    busy: bool = False


class Runner:
    def __init__(self, db_path: Path, pace: float = 0.0) -> None:
        self.db_path = db_path
        self.pace = pace
        self._live: dict[str, Live] = {}
        self._threads: dict[str, threading.Thread] = {}
        self._lock = threading.Lock()

    # Reading ---------------------------------------------------------------------------------------------

    def view(self, run_id: str) -> Live:
        """A copy of the run's display state, safe to read while a thread is still writing."""
        with self._lock:
            live = self._live.get(run_id, Live())
            return Live(
                events=list(live.events),
                notes=list(live.notes),
                review=live.review,
                evidence=live.evidence,
                crash=live.crash,
                error=live.error,
                children=[Child(c.command, c.pid, list(c.lines), c.returncode) for c in live.children],
                busy=live.busy,
            )

    def busy(self, run_id: str) -> bool:
        with self._lock:
            return run_id in self._live and self._live[run_id].busy

    def wait(self, run_id: str, timeout: float = 60.0) -> None:
        """Block until the run's current action finishes. Tests use it; the pages poll instead."""
        thread = self._threads.get(run_id)
        if thread is not None:
            thread.join(timeout)
            if thread.is_alive():
                raise TimeoutError(f"run {run_id} is still busy after {timeout} s")

    # Actions ---------------------------------------------------------------------------------------------

    def start(self, run_id: str, decision: str | None = None) -> None:
        """Run the engine forward (a new run, or an approve or reject) in a background thread."""
        self._begin(run_id, self._drive, decision)

    def resume_in_new_process(self, run_id: str) -> None:
        """Start `lab resume <run-id>` as a child process and collect its output in the background."""
        self._begin(run_id, self._child, None)

    def _begin(self, run_id: str, target: Callable[[str, str | None], None], decision: str | None) -> None:
        with self._lock:
            live = self._live.setdefault(run_id, Live())
            if live.busy:
                raise ValueError(f"Run {run_id} is already busy. Wait for it to finish.")
            live.busy, live.crash, live.error = True, None, None
        thread = threading.Thread(target=target, args=(run_id, decision), daemon=True)
        self._threads[run_id] = thread
        thread.start()

    def _drive(self, run_id: str, decision: str | None) -> None:
        store = Store(self.db_path)  # SQLite connections stay in the thread that made them
        made: list[Engine] = []  # the engine, once built, so the finally block can read its state
        try:
            engine = Engine(
                store,
                run_id,
                on_event=lambda event: self._event(run_id, engine.start, event),
                on_note=lambda note: self._note(run_id, note),
                person="person (you, in the browser)",
            )
            made.append(engine)
            engine.go(decision)
            review = engine.state.get("reviewText")
            with self._lock:
                self._live[run_id].review = str(review) if review is not None else None
        except SimulatedCrash as crash:
            with self._lock:
                self._live[run_id].crash = str(crash)
        except (KeyError, ValueError) as err:
            with self._lock:
                self._live[run_id].error = str(err.args[0] if err.args else err)
        finally:
            store.close()
            with self._lock:
                if made and made[0].state:  # a crash still leaves what the steps so far read
                    self._live[run_id].evidence = build_evidence(made[0].state)
                self._live[run_id].busy = False

    def _child(self, run_id: str, decision: str | None) -> None:
        runs_dir = str(self.db_path.parent)
        argv = [*lab_command(), "--runs-dir", runs_dir, "resume", run_id]
        try:
            process = subprocess.Popen(
                argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1
            )
            child = Child(["lab", "resume", run_id], process.pid)
            with self._lock:
                self._live[run_id].children.append(child)
            assert process.stdout is not None
            for line in process.stdout:
                with self._lock:
                    child.lines.append(line.rstrip("\n"))
            code = process.wait(timeout=120)
            with self._lock:
                child.returncode = code
        except (OSError, subprocess.SubprocessError) as err:
            with self._lock:
                self._live[run_id].error = f"Could not start a new process: {err}"
        finally:
            with self._lock:
                self._live[run_id].busy = False

    def _event(self, run_id: str, start: int, event: Event) -> None:
        with self._lock:
            self._live[run_id].events.append((start, event))
        if self.pace:
            time.sleep(self.pace)  # a real pause for the viewer; the simulated clock is untouched

    def _note(self, run_id: str, note: str) -> None:
        with self._lock:
            self._live[run_id].notes.append(note)


def lab_command() -> list[str]:
    """The `lab` program installed beside this Python, or `python -m guardrail_lab.cli` when it is missing."""
    script = Path(sys.executable).with_name("lab")
    return [str(script)] if script.exists() else [sys.executable, "-m", "guardrail_lab.cli"]
