"""Exact per-document means over existing guarded projections; no new payroll sums."""
from collections.abc import Iterable, Mapping, Sequence
from decimal import Decimal
from typing import Any

from src.canonical.values import CurrencyCode, ExactDecimal
from src.gross_breakdown import GrossProjection, GrossSelection, _sum
from src.salary_reconstruction import ExactAmount


def available_mean(values: Iterable[Decimal | None]) -> ExactAmount | None:
    amounts = tuple(value for value in values if value is not None and value.is_finite())
    return ExactAmount(_sum(amounts), len(amounts)) if amounts else None


def reference_mean(
    documents: Mapping[str, dict[str, Any]], references: Mapping[str, dict[str, Any]], field: str,
) -> ExactAmount | None:
    """Use the table's certified originals, restricted by the chart's identity guards."""
    values = []
    for identity in references:
        value = documents.get(identity, {}).get(field, {})
        amount, currency = value.get('amount'), value.get('currency')
        if (value.get('status') == 'certified' and isinstance(amount, ExactDecimal)
                and isinstance(currency, CurrencyCode) and currency.code == 'EUR'):
            values.append(amount.to_decimal())
    return available_mean(values)


def category_means(
    projection: GrossProjection, selected: Sequence[str],
) -> dict[str, ExactAmount | None]:
    return {
        name: available_mean(
            _sum(basket.amounts)
            for baskets in projection.baskets.values()
            if (basket := baskets.get(name)) is not None
            and basket.currency == 'EUR' and basket.amounts
            and (basket.additive or len(basket.amounts) == 1)
        )
        for name in dict.fromkeys(selected)
    }


def selected_mean(
    projection: GrossProjection, selected: Sequence[str], selection: GrossSelection,
) -> ExactAmount | None:
    # Within-document additivity does not establish a shared currency across documents.
    return available_mean(
        amount for identity, amount in selection.subtotals.items()
        if selected and all(
            (basket := projection.baskets.get(identity, {}).get(name)) is not None
            and basket.currency == 'EUR' for name in selected
        )
    )
