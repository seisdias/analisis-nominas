"""Compare guarded observations by employer and series without reading persistence or UI."""
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from src.analytic_dataset import AnalyticDocument, DocumentCategory
from src.canonical.values import ExactDecimal, ValueState
from src.gross_breakdown import CATEGORIES, GrossProjection, _sum, category
from src.income_evolution import IncomeProjection
from src.net_breakdown import NET, RATE, NetProjection

OCCASIONAL = CATEGORIES[3:6]


@dataclass(frozen=True)
class Observation:
    """One exact amount or explicit rate with its source and comparison scope."""

    identity: str
    company: str
    month: int
    label: str
    value: Decimal
    members: tuple[str, ...] = ()
    eligible: bool = True


@dataclass(frozen=True)
class Change:
    """Two adjacent observations, retaining both source identities for drill-down."""

    before: Observation
    after: Observation
    kind: str

    @property
    def delta(self) -> Decimal:
        """Signed difference, in percentage points for rates."""
        return _sum((self.after.value, self.before.value.copy_negate()))

    @property
    def percent(self) -> Decimal | None:
        """Relative change only for positive monetary baselines."""
        if self.before.label == RATE or self.before.value <= 0:
            return None
        return self.delta * 100 / self.before.value


def compare(rows: Sequence[Observation]) -> list[Change]:
    """Break at gaps, ambiguous months or changed membership. Never fill missing values."""
    counts = Counter((r.company, r.label, r.month) for r in rows)
    index = {(r.company, r.label, r.members, r.month): r for r in rows
             if counts[r.company, r.label, r.month] == 1}
    changes = []
    for (company, label, members, month), new in index.items():
        old = index.get((company, label, members, month-1))
        if not old or old.value == new.value or old.identity == new.identity:
            continue
        left = index.get((company, label, members, month-2))
        right = index.get((company, label, members, month+1))
        kind = "Sin continuidad suficiente"
        if right and right.value == old.value:
            kind = "Puntual"
        elif (left and right and left.value == old.value and right.value == new.value
              and label not in OCCASIONAL and all(r.eligible for r in (left, old, new, right))
              and len({r.identity for r in (left, old, new, right)}) == 4):
            kind = "Persistente"
        changes.append(Change(old, new, kind))
    return sorted(changes, key=lambda c: c.after.month)


def _members(income: IncomeProjection, identity: str, name: str) -> tuple[str, ...] | None:
    report = income.breakdowns.get(identity)
    if not report:
        return None
    keys = []
    for part in report.parts:
        if category(part) != name:
            continue
        fields = [part.source.source.get(k) for k in ("codigo", "concepto")]
        key = tuple(str(f.fact.value.value) if f and f.fact.value.state == ValueState.PRESENT
                    else "" for f in fields)
        if not any(key):
            return None
        keys.append(repr(key))
    return tuple(sorted(keys)) or None


def _has_peak(income: IncomeProjection, identity: str) -> bool:
    report = income.breakdowns.get(identity)
    return bool(report and any(category(p) in OCCASIONAL and p.amount for p in report.parts))


def observations(
    docs: Sequence[AnalyticDocument], originals: dict[str, dict[str, Any]],
    income: IncomeProjection, engine: GrossProjection, selected: Sequence[str],
    net: NetProjection | None, rate: bool, tax_only: bool = False,
) -> list[Observation]:
    """Adapt the current selection only. Independent payments never supply ordinary months."""
    eligible_categories = engine.categories if engine.reference_label == NET else CATEGORIES[:3]
    ordinary = [d for d in docs if d.category == DocumentCategory.ORDINARY]
    counts = Counter((d.company_text, d.documentary_period) for d in ordinary)
    result = []
    for d in ordinary:
        identity, company, period = d.document_id, d.company_text, d.documentary_period
        if not company or not period or counts[company, period] != 1:
            continue
        month = period[0]*12 + period[1]-1
        if rate and net:
            value = net.taxes.get(identity, {}).get(RATE)
            if value is not None:
                result.append(Observation(identity, company, month, RATE, value))
            continue
        baskets = engine.baskets.get(identity, {})
        if identity in engine.references and not tax_only:
            field = "net" if engine.reference_label == NET else "gross"
            original = originals[identity][field]
            amount = original.get("amount")
            if original["status"] == "certified" and isinstance(amount, ExactDecimal):
                peak = _has_peak(income, identity)
                result.append(Observation(identity, company, month, engine.reference_label,
                                          amount.to_decimal(), eligible=not peak))
        if net and "Bruto original" in selected and identity in net.gross:
            original = originals[identity]["gross"]
            amount = original.get("amount")
            if original["status"] == "certified" and isinstance(amount, ExactDecimal):
                result.append(Observation(identity, company, month, "Bruto original",
                                          amount.to_decimal(), eligible=not _has_peak(income, identity)))
        for name in selected:
            basket = baskets.get(name)
            if not basket or not basket.complete or not basket.amounts:
                continue
            if not basket.additive and len(basket.amounts) != 1:
                continue
            members = _members(income, identity, name) if name in CATEGORIES[:2] else ()
            if members is not None:
                result.append(Observation(identity, company, month, name, _sum(basket.amounts),
                                          members, basket.additive and name in eligible_categories))
    return result
