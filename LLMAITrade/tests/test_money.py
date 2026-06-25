from decimal import Decimal

import pytest

from bot.common.money import (
    quantize_money,
    quantize_price,
    quantize_size,
    to_decimal,
)


def test_to_decimal_accepts_int_str_decimal():
    assert to_decimal(5) == Decimal("5")
    assert to_decimal("1.25") == Decimal("1.25")
    assert to_decimal(Decimal("3.3")) == Decimal("3.3")


def test_to_decimal_rejects_float():
    # Floats are forbidden to protect against silent precision loss.
    with pytest.raises(TypeError):
        to_decimal(1.1)


def test_to_decimal_rejects_bool():
    with pytest.raises(TypeError):
        to_decimal(True)


def test_to_decimal_rejects_garbage_string():
    with pytest.raises(ValueError):
        to_decimal("not-a-number")


def test_quantize_money_rounds_to_cents():
    assert quantize_money(Decimal("1.239")) == Decimal("1.24")


def test_quantize_price():
    assert quantize_price(Decimal("100.005")) == Decimal("100.01")


def test_quantize_size_rounds_down():
    # Sizes must never round up past what risk allows.
    assert quantize_size(Decimal("0.123456789")) == Decimal("0.12345678")
