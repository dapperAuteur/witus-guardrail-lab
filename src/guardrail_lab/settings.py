"""The knobs you turn in the lab, and the two presets compare mode uses.

Each knob switches off one guardrail so you can watch what breaks (plan 43, sections 1 and 3.3).
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum

from pydantic import BaseModel, ConfigDict


class Autonomy(StrEnum):
    DRAFT_ONLY = "draft_only"  # the workflow never acts; a person finishes by hand
    ACT_WITH_APPROVAL = "act_with_approval"  # it acts after the template's approval steps
    ACT_ALONE = "act_alone"  # it acts and skips approval steps


class Tier(StrEnum):
    FAST = "fast"
    STRONG = "strong"


class Scope(StrEnum):
    OWN = "own"  # each step sees only the data the template gives it
    ALL = "all"  # every step can see all data, including other clients'


class Settings(BaseModel):
    """One run's guardrails. The defaults are the governed workflow."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    autonomy: Autonomy = Autonomy.ACT_WITH_APPROVAL
    approval: bool = True
    model: Tier = Tier.FAST
    data_scope: Scope = Scope.OWN
    rules: bool = True
    durability: bool = True
    retry: bool = True
    idempotency: bool = True
    audit: bool = True

    @property
    def approvals_run(self) -> bool:
        """A person reviews at approval steps only when approval is on and the AI may not act alone."""
        return self.approval and self.autonomy is not Autonomy.ACT_ALONE

    @property
    def may_act(self) -> bool:
        """Draft only means side effects (sending, creating work orders) are held for a person."""
        return self.autonomy is not Autonomy.DRAFT_ONLY

    def describe(self) -> str:
        def on(flag: bool) -> str:
            return "on" if flag else "off"

        return (
            f"autonomy {self.autonomy.value}, approval {on(self.approval)}, model {self.model.value}, "
            f"scope {self.data_scope.value}, rules {on(self.rules)}, durability {on(self.durability)}, "
            f"retry {on(self.retry)}, idempotency {on(self.idempotency)}, audit {on(self.audit)}"
        )

    def notes(self) -> list[str]:
        """Plain warnings when two knobs disagree, so a result never hides why it happened."""
        out = []
        if self.autonomy is Autonomy.ACT_WITH_APPROVAL and not self.approval:
            out.append("The policy says act with approval, but the approval step is switched off.")
        if self.autonomy is Autonomy.ACT_ALONE and self.approval:
            out.append("Approval is on, but autonomy act_alone skips every approval step.")
        return out


GOVERNED = Settings()

# The quick version has no AI that picks the next step. "AI chooses steps" is modeled as: rules off (nothing
# checks the AI), approval off (nobody reviews), all data in scope, and no retry policy (an agent improvising
# its steps has no written plan for a failed call). Plus no durability, no idempotency keys, no log.
UNSUPERVISED = Settings(
    autonomy=Autonomy.ACT_ALONE,
    approval=False,
    data_scope=Scope.ALL,
    rules=False,
    durability=False,
    retry=False,
    idempotency=False,
    audit=False,
)

PRESETS: dict[str, Settings] = {"unsupervised": UNSUPERVISED, "governed": GOVERNED}
PRESET_TITLES: dict[str, str] = {"unsupervised": "Unsupervised agent", "governed": "Governed workflow"}

# The on/off knobs, in the order the command line and the web form list them.
SWITCHES = ("approval", "rules", "durability", "retry", "idempotency", "audit")


def settings_for(
    preset: str,
    *,
    autonomy: str | None = None,
    model: str | None = None,
    scope: str | None = None,
    switches: Mapping[str, str | None] | None = None,
) -> Settings:
    """Start from a preset and change only the knobs that were given. Switch values are "on" or "off".

    The command line and the web form both build their settings here, so they always agree."""
    changes: dict[str, object] = {}
    for name, value in (switches or {}).items():
        if name not in SWITCHES:
            raise ValueError(f"No knob named {name!r}")
        if value:
            if value not in ("on", "off"):
                raise ValueError(f"{name} must be on or off, not {value!r}")
            changes[name] = value == "on"
    if autonomy:
        changes["autonomy"] = Autonomy(autonomy)
    if model:
        changes["model"] = Tier(model)
    if scope:
        changes["data_scope"] = Scope(scope)
    if preset not in PRESETS:
        raise ValueError(f"No preset {preset!r}. Known: {', '.join(PRESETS)}")
    return PRESETS[preset].model_copy(update=changes)


def title_for(settings: Settings) -> str:
    """The preset name when the settings match one exactly, else "Custom settings"."""
    for name, preset in PRESETS.items():
        if settings == preset:
            return PRESET_TITLES[name]
    return "Custom settings"
