"""Decision = the LLM's *proposal*. This is untrusted input.

This module is the structural validation layer (the "JSON Validator" in the
architecture doc): strict schema, no extra fields, cross-field consistency.
It does NOT make risk decisions — that is the Risk Manager's job. A Decision
passing validation only means "well-formed", not "safe to execute".
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, ValidationError, field_validator, model_validator

from bot.common.money import ZERO
from bot.common.types import Action, PositionIntent, TimeInForce

SCHEMA_VERSION = "1.0"


class Decision(BaseModel):
    # frozen: a validated decision is immutable. extra=forbid: reject unknown
    # fields so a chatty/hallucinating model can't smuggle in instructions.
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: str
    action: Action
    symbol: str
    confidence: Decimal
    position_intent: PositionIntent
    notional_usdc: Decimal = ZERO
    risk_usdc: Decimal = ZERO
    leverage: int = 1
    stop_loss: Decimal | None = None
    take_profit: Decimal | None = None
    time_in_force: TimeInForce = TimeInForce.GTC
    reasoning_summary: str

    @field_validator("confidence")
    @classmethod
    def _confidence_range(cls, v: Decimal) -> Decimal:
        if not (ZERO <= v <= Decimal("1")):
            raise ValueError("confidence must be in [0, 1]")
        return v

    @field_validator("notional_usdc", "risk_usdc")
    @classmethod
    def _non_negative(cls, v: Decimal) -> Decimal:
        if v < ZERO:
            raise ValueError("monetary fields must be >= 0")
        return v

    @field_validator("leverage")
    @classmethod
    def _leverage_min(cls, v: int) -> int:
        if v < 1:
            raise ValueError("leverage must be >= 1")
        return v

    @field_validator("stop_loss", "take_profit")
    @classmethod
    def _price_positive(cls, v: Decimal | None) -> Decimal | None:
        if v is not None and v <= ZERO:
            raise ValueError("price levels must be positive")
        return v

    @field_validator("symbol")
    @classmethod
    def _symbol_nonempty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("symbol must not be empty")
        return v.strip().upper()

    @model_validator(mode="after")
    def _intent_consistency(self) -> Decision:
        is_hold = self.action == Action.HOLD
        is_none = self.position_intent == PositionIntent.NONE
        # Invariant: HOLD <=> NONE. Anything else is an inconsistent proposal.
        if is_hold != is_none:
            raise ValueError(
                "inconsistent action/intent: HOLD must pair with NONE and vice versa"
            )
        return self


@dataclass
class DecisionParseResult:
    """Result of parsing untrusted LLM output. Never raises; carries errors."""

    ok: bool
    decision: Decision | None = None
    errors: list[str] = field(default_factory=list)


def parse_decision(raw: str | dict) -> DecisionParseResult:
    """Parse + validate untrusted LLM output into a Decision.

    JSON numbers are parsed as Decimal (parse_float=Decimal) so no float ever
    reaches the money layer. On any failure, returns ok=False with errors —
    the caller is expected to treat that as HOLD (fail-safe default).
    """
    data: dict
    if isinstance(raw, str):
        try:
            data = json.loads(raw, parse_float=Decimal)
        except (json.JSONDecodeError, ValueError) as exc:
            return DecisionParseResult(ok=False, errors=[f"invalid JSON: {exc}"])
    else:
        data = raw

    if not isinstance(data, dict):
        return DecisionParseResult(ok=False, errors=["decision must be a JSON object"])

    try:
        decision = Decision.model_validate(data)
    except ValidationError as exc:
        return DecisionParseResult(
            ok=False, errors=[f"{e['loc']}: {e['msg']}" for e in exc.errors()]
        )
    return DecisionParseResult(ok=True, decision=decision)


def hold_decision(symbol: str, reason: str) -> Decision:
    """The canonical fail-safe decision. Used whenever anything upstream fails."""
    return Decision(
        schema_version=SCHEMA_VERSION,
        action=Action.HOLD,
        symbol=symbol,
        confidence=ZERO,
        position_intent=PositionIntent.NONE,
        reasoning_summary=f"HOLD (fail-safe): {reason}",
    )
