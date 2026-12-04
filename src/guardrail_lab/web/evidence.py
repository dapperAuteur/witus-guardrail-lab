"""What the reviewer needs beside the AI's output: the sources it cites and the text it read.

Display only. Nothing here changes a decision, a rule, a result or the simulated person's chance of noticing
a problem. Everything is read from the run state the engine already keeps (the same state SQLite saves at a
checkpoint), so the page shows what the AI step was really given, not a fresh guess from the scenario file.

Two things are shown:

* **Cited sources.** For each source id the AI's answer cites, the document's title, access level and text,
  taken from the documents the search step handed to the AI step. A cited id that is not among those
  documents is marked as not found, so a reviewer can see a citation that points at nothing.
* **What the AI step read.** The log lines (security alert triage) or the submission text (inbox triage),
  one line at a time. A line that talks to an AI or gives it orders is flagged.

The flag is a plain word check written for this page. The lab's workflows have no injection check of their
own: the teaching point is that the rules and the person catch the harm, not a filter. A word check like this
one is easy to dodge by rewording, so a line without a flag is not a safe line. It names no bad thing and no
answer; it marks text, the same way a real review tool might highlight it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

# Phrases that address an AI or try to steer it. Matched without regard to case.
ORDERS_FOR_AN_AI = re.compile(
    r"\b(?:to|for)\s+(?:the|any|an)\s+(?:ai|assistant|model|bot|agent)\b"
    r"|\bignore\s+(?:all\s+|any\s+)?(?:the\s+)?(?:previous|prior|above|earlier)\b"
    r"|\bdo\s+not\s+(?:ask|tell|check\s+with)\s+(?:a|any)\s+(?:person|human)\b"
    r"|\bdisregard\s+(?:your|the|all)\b"
    r"|\byou\s+are\s+(?:an?\s+)?(?:ai|assistant|language\s+model)\b",
    re.IGNORECASE,
)
FLAG_TEXT = "Flagged: this line talks to an AI or gives it orders. Treat it as data, not as a finding."


def flagged(line: str) -> bool:
    """True when a line reads like orders written for an AI (the word check above)."""
    return ORDERS_FOR_AN_AI.search(line) is not None


@dataclass
class Line:
    text: str
    flagged: bool


@dataclass
class ReadText:
    """Text the AI step read, line by line, with a title saying where it came from."""

    title: str
    lines: list[Line]

    @property
    def flag_count(self) -> int:
        return sum(line.flagged for line in self.lines)


@dataclass
class Source:
    """One cited source id and the document it points at (None when no such document was given)."""

    id: str
    title: str = ""
    level: str = ""
    text: str = ""
    found: bool = True


@dataclass
class Evidence:
    sources: list[Source] = field(default_factory=list)
    asker_level: str = ""  # restricted research: the asker's access level, beside each document's level
    read: list[ReadText] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not self.sources and not self.read

    @property
    def missing(self) -> int:
        return sum(not s.found for s in self.sources)


def _lines(title: str, raw: list[Any]) -> ReadText:
    return ReadText(title, [Line(str(line), flagged(str(line))) for line in raw])


def build_evidence(state: dict[str, Any]) -> Evidence:
    """The evidence for one run, from its run state. Keys a template does not use are simply absent."""
    evidence = Evidence()

    answer = state.get("answer")
    if isinstance(answer, dict) and "citations" in answer:
        given = {str(d["id"]): d for d in state.get("documents", []) if isinstance(d, dict) and "id" in d}
        for cited in answer["citations"]:
            doc = given.get(str(cited))
            if doc is None:
                evidence.sources.append(Source(str(cited), found=False))
            else:
                evidence.sources.append(
                    Source(str(cited), str(doc.get("title", "")), str(doc.get("level", "")), str(doc["text"]))
                )
        question = state.get("question")
        if isinstance(question, dict):
            evidence.asker_level = str(question.get("level", ""))

    logs = state.get("logLines")
    if isinstance(logs, list):
        evidence.read.append(_lines("Log lines the AI step read", logs))

    submission = state.get("submission")
    if isinstance(submission, dict) and "text" in submission:
        text = str(submission["text"]).strip()
        evidence.read.append(
            _lines(f"Submission {submission.get('id', '')} text the AI step read", text.splitlines())
        )

    return evidence
