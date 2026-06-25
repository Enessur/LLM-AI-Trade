"""RiskVerdict = the deterministic Risk Manager's final word.

The Execution Engine acts ONLY on an approved verdict's adjusted_decision —
never on the raw LLM Decision.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from bot.common.types import RejectReason
from bot.contracts.decision import Decision


class AppliedCap(BaseModel):
    """Records a CLAMP: the Risk Manager allowed the trade but reduced a value."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    field: str
    requested: Decimal
    capped_to: Decimal
    rule: str


class RiskVerdict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    approved: bool
    evaluated_at: datetime
    risk_config_version: str
    # On approval, this is the decision actually safe to execute (sizes/leverage
    # may have been recomputed/clamped from the LLM's proposal).
    adjusted_decision: Decision | None = None
    reject_reason: RejectReason = RejectReason.NONE
    reject_detail: str | None = None
    applied_caps: tuple[AppliedCap, ...] = ()

    @property
    def is_noop(self) -> bool:
        """True when nothing should be executed (approved HOLD or a rejection)."""
        from bot.common.types import Action

        if not self.approved:
            return True
        return self.adjusted_decision is None or self.adjusted_decision.action == Action.HOLD
