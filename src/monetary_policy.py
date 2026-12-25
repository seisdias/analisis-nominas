"""Functional analysis policy: monetary numbers mean EUR, without conversion.

Source values and their currency labels remain unchanged. This policy supplies
no evidence about identity, versions, completeness, signs or additivity.
"""
from collections.abc import Sequence
from decimal import Decimal

from src.canonical.values import CanonicalValue, CurrencyCode, ExactDecimal, ValueState

CURRENCY = 'EUR'


def analysis_currency(source: CurrencyCode | str | None = None) -> str:
    """The original label is deliberately irrelevant to the functional unit."""
    return CURRENCY


def monetary_amount(value: CanonicalValue | None) -> Decimal | None:
    if value is None or value.state != ValueState.PRESENT or not isinstance(value.value, ExactDecimal):
        return None
    return value.value.to_decimal()


def available_currency(values: Sequence[CanonicalValue | None]) -> str | None:
    """Functional unit for available values; never turn missing components into zero."""
    return CURRENCY if values and all(monetary_amount(value) is not None for value in values) else None
