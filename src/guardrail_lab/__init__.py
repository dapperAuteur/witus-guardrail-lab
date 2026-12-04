"""WitUS Guardrail Lab: a teaching model of AI workflow orchestration.

Every result this package produces is simulated. See ASSUMPTIONS.md.
"""

LABEL = "A teaching model of AI workflow orchestration."
SIMULATED = "Simulated result."


def plural(count: float, word: str, many: str | None = None) -> str:
    """`plural(1, "ask")` is "1 ask"; `plural(2, "ask")` is "2 asks". Output is read aloud in videos."""
    return f"{count:g} {word if count == 1 else (many or word + 's')}"
