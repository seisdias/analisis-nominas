"""Presentation-only gross baskets over guarded, reconciled income projections.

No classification, currency or completeness contracts are created here. A category
may retain several individual amounts when the existing contract cannot add them.
"""
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from src.analytic_dataset import AnalyticDocument
from src.canonical.values import CanonicalValue, ExactDecimal, ValueState
from src.economic_classification import Function
from src.income_evolution import (
    GROSS,
    INDEPENDENT,
    IncomeProjection,
)
from src.salary_reconciliation import Status
from src.salary_reconstruction import ExactAmount, Part

CATEGORIES = ('Salario base', 'Complementos', 'Prorrata extras', 'Pagas extra',
              'Variable', 'Atrasos y ajustes', 'Retribución en especie', 'Otros devengos')
REFERENCE = 'Bruto original'
SUBTOTAL = 'Subtotal seleccionado'
LABELS = (REFERENCE, *CATEGORIES, SUBTOTAL)
_ROLES = {
    Function.FIXED: CATEGORIES[0], Function.COMPLEMENT: CATEGORIES[1],
    Function.PRORATION: CATEGORIES[2], Function.EXTRA: CATEGORIES[3],
    Function.BONUS: CATEGORIES[4], Function.ADJUSTMENT: CATEGORIES[5],
    Function.COMPENSATION: CATEGORIES[7], Function.BENEFITS: CATEGORIES[7],
}


def category(part: Part) -> str | None:
    if part.source.arrears is True:
        return CATEGORIES[5]
    return _ROLES.get(part.source.function)


def _sum(values: Sequence[Decimal]) -> Decimal:
    """Integer alignment preserves exactness even with a small ambient precision."""
    exponent = min(int(v.as_tuple().exponent) for v in values)
    total = 0
    for value in values:
        t = value.as_tuple()
        coefficient = int(''.join(map(str, t.digits))) * (-1 if t.sign else 1)
        total += coefficient * 10 ** (int(t.exponent) - exponent)
    return Decimal((int(total < 0), tuple(map(int, str(abs(total)))), exponent))


def explicit_currency(values: Sequence[CanonicalValue | None]) -> str | None:
    """Carry source units; a presentation symbol or local sum is not currency evidence."""
    if any(value is None or value.state != ValueState.PRESENT
           or not isinstance(value.value, ExactDecimal) for value in values):
        return None
    units = {value.currency.code if value and value.currency else None for value in values}
    return next(iter(units)) if len(units) == 1 else None


@dataclass(frozen=True)
class Basket:
    amounts: tuple[Decimal, ...]
    additive: bool
    reason: str = ''
    currency: str | None = None


@dataclass(frozen=True)
class GrossSelection:
    rows: list[dict[str, Any]]
    cells: dict[str, dict[str, str]]
    subtotals: dict[str, Decimal]
    diagnostics: dict[str, str]


@dataclass(frozen=True)
class GrossProjection:
    references: dict[str, dict[str, Any]]
    baskets: dict[str, dict[str, Basket]]
    contexts: dict[str, dict[str, Any]]
    categories: tuple[str, ...] = CATEGORIES
    reference_label: str = REFERENCE
    subtotal_label: str = SUBTOTAL

    @property
    def available(self) -> tuple[str, ...]:
        return tuple(c for c in self.categories
                     if any(b.get(c) and b[c].amounts for b in self.baskets.values()))

    def select(self, selected: Sequence[str]) -> GrossSelection:
        selected = tuple(dict.fromkeys(selected))
        rows = list(self.references.values())
        cells: dict[str, dict[str, str]] = {}
        subtotals: dict[str, Decimal] = {}
        diagnostics: dict[str, str] = {}
        for identity, reference in self.contexts.items():
            cells[identity] = {self.reference_label: self.references[identity]['Importe exacto']} if identity in self.references else {}
            baskets = self.baskets.get(identity, {})
            for name in selected:
                basket = baskets.get(name)
                amounts = basket.amounts if basket else ()
                displayed = (_sum(amounts),) if amounts and basket and basket.additive else amounts
                cells[identity][name] = '; '.join(ExactAmount(a).display() for a in displayed) or '—'
                rows.extend(dict(reference, Componente=name, Importe=float(a),
                                 **{'Importe exacto': ExactAmount(a).display()}) for a in displayed)
            if selected:
                if all(name in baskets and baskets[name].amounts and baskets[name].additive
                       for name in selected):
                    amount = _sum([a for name in selected for a in baskets[name].amounts])
                    subtotals[identity] = amount
                    cells[identity][self.subtotal_label] = ExactAmount(amount).display()
                    rows.append(dict(reference, Componente=self.subtotal_label, Importe=float(amount),
                                     **{'Importe exacto': ExactAmount(amount).display()}))
                else:
                    diagnostics[identity] = '; '.join(
                        baskets[name].reason or 'Missing category amount'
                        if name in baskets else 'Category absent: ' + name
                        for name in selected if name not in baskets or not baskets[name].additive
                        or not baskets[name].amounts)
        return GrossSelection(rows, cells, subtotals, diagnostics)


def project_gross(income: IncomeProjection,
                  documents: Sequence[AnalyticDocument] = ()) -> GrossProjection:
    references = {r['Documento']: dict(r, Componente=REFERENCE)
                  for r in income.rows if r['Componente'] in (GROSS, INDEPENDENT)}
    contexts = {r['Documento']: r for r in income.rows}
    reports = income.breakdowns or income.compositions
    for d in documents:
        if d.document_id in reports and d.documentary_period and d.company_text:
            year, month = d.documentary_period
            contexts.setdefault(d.document_id, {'Documento': d.document_id,
                'Fecha': f'{year:04d}-{month:02d}-01', 'Empresa': d.company_text,
                'Periodo del documento': f'{month:02d}/{year}'})
    docs = {d.document_id: d for d in documents}
    baskets: dict[str, dict[str, Basket]] = {}
    for identity in contexts:
        original = next((r for r in income.rows if r['Documento'] == identity
                         and r['Componente'] in (GROSS, INDEPENDENT)), None)
        report = reports.get(identity)
        # Independent extra's total and its children must never be added together.
        if (original and original['Componente'] == INDEPENDENT) or (report and report.independent_extras):
            value = None
            if original and identity in docs:
                gross = docs[identity].gross
                if gross and gross.state == ValueState.PRESENT:
                    value = gross.value
            if isinstance(value, ExactDecimal):
                amount = Decimal((int(value.coefficient < 0),
                                  tuple(map(int, str(abs(value.coefficient)))), -value.scale))
                baskets[identity] = {CATEGORIES[3]: Basket((amount,), True, currency=explicit_currency((gross,)))}
            continue
        if not report:
            continue
        grouped: dict[str, list[Part]] = {}
        for part in report.parts:
            name = category(part)
            if name:
                grouped.setdefault(name, []).append(part)
        participant_ids = {f.fact.fact_id for f in report.earnings.participants}
        approved = report.earnings.status in (Status.RECONCILED, Status.DIFFERENCE)
        all_ids = [f.fact.fact_id for p in report.parts
                   if (f := p.source.source.get('importe')) is not None]
        unique = len(all_ids) == len(set(all_ids))
        baskets[identity] = {}
        for name, parts in grouped.items():
            safe = approved and unique and all(
                p.amount is not None and (f := p.source.source.get('importe')) is not None
                and f.fact.fact_id in participant_ids for p in parts)
            baskets[identity][name] = Basket(tuple(p.amount for p in parts if p.amount is not None),
                                             safe, '' if safe else report.earnings.reason,
                                             explicit_currency(tuple(
                                                 f.fact.value if (f := p.source.source.get('importe')) else None
                                                 for p in parts)))
    return GrossProjection(references, baskets, contexts)
