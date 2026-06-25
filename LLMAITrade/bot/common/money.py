"""Decimal-based money helpers.

RULE: floats are forbidden for any price / size / PnL value anywhere in the
system. Every monetary quantity flows through Decimal. This module centralizes
construction and rounding so the discipline is enforced in one place.
"""

from __future__ import annotations

from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Union

Number = Union[int, str, Decimal]

ZERO = Decimal("0")
ONE = Decimal("1")

# Default quantization steps. Real exchange tick/lot sizes come from market
# metadata later (faz 2); these are safe internal defaults for the safety core.
USDC_STEP = Decimal("0.01")
PRICE_STEP = Decimal("0.01")
SIZE_STEP = Decimal("0.00000001")


def to_decimal(value: Number) -> Decimal:
    """Coerce an int/str/Decimal into a Decimal. Floats are rejected on purpose.

    Passing a float raises TypeError — this is intentional. If you have a float,
    convert it via str() at the boundary so you control the precision explicitly.
    """
    if isinstance(value, Decimal):
        return value
    if isinstance(value, bool):  # bool is an int subclass; reject to avoid surprises
        raise TypeError("bool is not a valid monetary value")
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, str):
        try:
            return Decimal(value)
        except InvalidOperation as exc:
            raise ValueError(f"cannot parse Decimal from {value!r}") from exc
    if isinstance(value, float):
        raise TypeError(
            "float is forbidden for monetary values; pass a str/int/Decimal instead"
        )
    raise TypeError(f"unsupported type for Decimal: {type(value).__name__}")


def quantize(value: Decimal, step: Decimal, rounding: str = ROUND_HALF_UP) -> Decimal:
    """Round `value` to the given step (e.g. 0.01)."""
    if step <= ZERO:
        raise ValueError("step must be positive")
    return (value / step).quantize(ONE, rounding=rounding) * step


def quantize_money(value: Decimal) -> Decimal:
    return quantize(value, USDC_STEP)


def quantize_price(value: Decimal) -> Decimal:
    return quantize(value, PRICE_STEP)


def quantize_size(value: Decimal) -> Decimal:
    """Sizes round DOWN — never round a position size up past what risk allows."""
    return quantize(value, SIZE_STEP, rounding=ROUND_DOWN)


def is_positive(value: Decimal) -> bool:
    return value > ZERO
