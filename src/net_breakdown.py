"""Deductions and reported tax rates over R.2a's authorized documentary context."""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from decimal import Decimal
from typing import Any

from src.analytic_dataset import AnalyticDocument
from src.breakdown_completeness import diagnose_breakdown
from src.canonical.values import ExactDecimal, ValueState
from src.document_concepts import ExtractionConcepts, FactEvidence
from src.economic_classification import ClassifiedConcept, Function, Nature, classify_extraction
from src.gross_breakdown import Basket, GrossProjection, GrossSelection, explicit_currency
from src.income_evolution import GROSS, INDEPENDENT, IncomeProjection
from src.salary_reconciliation import Status
from src.salary_reconstruction import ExactAmount

GROSS_REFERENCE = "Bruto original"
NET = "Neto documental"
IRPF = "Retención IRPF"
SS = "Seguridad Social"
OTHER = "Otras deducciones"
KIND = "Ajustes de especie"
SUBTOTAL = "Subtotal de deducciones"
CALCULATED = "Neto calculado"
DIFFERENCE = "Diferencia con el neto"
RATE = "Tipo IRPF (%)"
BASE = "Base de retención"
DEDUCTIONS = (IRPF, SS, OTHER, KIND)
LABELS = (NET, GROSS_REFERENCE, *DEDUCTIONS, SUBTOTAL, CALCULATED, RATE)


def _amount(f: FactEvidence | None) -> Decimal | None:
    if f is None or f.fact.value.state != ValueState.PRESENT:
        return None
    value = f.fact.value.value
    if not isinstance(value, ExactDecimal):
        return None
    return Decimal(
        (int(value.coefficient < 0), tuple(map(int, str(abs(value.coefficient)))), -value.scale)
    )


def _money(f: FactEvidence | None) -> Decimal | None:
    # Match the existing EUR presentation scope; never convert foreign amounts.
    if f and f.fact.value.currency and f.fact.value.currency.code != "EUR":
        return None
    return _amount(f)


def _scalar(e: ExtractionConcepts, name: str) -> FactEvidence | None:
    facts = [f for f in e.facts if f.fact.fact_key in ("nomina." + name, "payload/" + name)]
    return facts[0] if len(facts) == 1 else None


def _text(c: ClassifiedConcept, key: str) -> str:
    f = c.source.get(key)
    return str(f.fact.value.value) if f and f.fact.value.state == ValueState.PRESENT else ""


def deduction_category(c: ClassifiedConcept) -> str | None:
    """Only already-classified roles. Unknown advances/benefits stay unknown."""
    if c.nature != Nature.DEDUCTION:
        return None
    role = _text(c, "categoria")
    if c.function == Function.TAX:
        if role in ("irpf", "irpf_ordinario"):
            return IRPF
        if role == "irpf_especie":
            return KIND
        if role == "ingreso_a_cuenta":
            return OTHER
    if c.function == Function.CONTRIBUTION:
        if role in ("cotizacion_contingencias_comunes",) or _text(c, "codigo") == "/350":
            return "Contingencias comunes"
        if role == "cotizacion_desempleo":
            return "Desempleo"
        if role == "cotizacion_formacion":
            return "Formación profesional"
        # Includes combined unemployment/training rows; never split by estimation.
        return "Otras cotizaciones identificadas"
    return None


def _visual(category: str) -> str:
    return category if category in DEDUCTIONS else SS


def _point(
    context: dict[str, Any], label: str, amount: Decimal, *, percent: bool = False
) -> dict[str, Any]:
    display = (
        format(amount, "f").replace(".", ",") + " %" if percent else ExactAmount(amount).display()
    )
    return dict(context, Componente=label, Importe=float(amount), **{"Importe exacto": display})


@dataclass(frozen=True)
class NetProjection:
    engine: GrossProjection
    gross: dict[str, dict[str, Any]]
    taxes: dict[str, dict[str, Decimal]]
    calculated: dict[str, Decimal]
    differences: dict[str, Decimal]
    diagnostics: dict[str, str]
    categories: dict[str, tuple[str, ...]]
    deduction_totals: dict[str, Decimal] = dataclass_field(default_factory=dict)
    deduction_comparisons: dict[str, tuple[Decimal, Decimal]] = dataclass_field(default_factory=dict)

    @property
    def available(self) -> tuple[str, ...]:
        return ((GROSS_REFERENCE,) if self.gross else ()) + self.engine.available

    def select(self, selected: Sequence[str]) -> GrossSelection:
        result = self.engine.select([s for s in selected if s != GROSS_REFERENCE])
        if GROSS_REFERENCE in selected:
            result.rows.extend(self.gross.values())
            for identity, row in self.gross.items():
                result.cells.setdefault(identity, {})[GROSS_REFERENCE] = row["Importe exacto"]
        for identity, amount in self.calculated.items():
            result.rows.append(_point(self.engine.contexts[identity], CALCULATED, amount))
            result.cells.setdefault(identity, {})[CALCULATED] = ExactAmount(amount).display()
            result.cells[identity][DIFFERENCE] = ExactAmount(self.differences[identity]).display()
        return result

    def tax_rows(self, *, percent: bool) -> list[dict[str, Any]]:
        label = RATE if percent else IRPF
        if percent:
            return [
                _point(self.engine.contexts[i], label, values[label], percent=True)
                for i, values in self.taxes.items()
                if label in values
            ]
        # Same amounts as Neto, including separate occurrences if they cannot be summed.
        return [r for r in self.engine.select((IRPF,)).rows if r["Componente"] == IRPF]

    def tax_cells(self) -> dict[str, dict[str, str]]:
        cells = self.engine.select((IRPF,)).cells
        for identity, values in self.taxes.items():
            row = cells.setdefault(identity, {})
            for label, amount in values.items():
                row[label] = _point({}, label, amount, percent=label == RATE)["Importe exacto"]
        return cells


def project_net(
    income: IncomeProjection,
    documents: Sequence[AnalyticDocument],
    totals: Sequence[dict[str, Any]],
) -> NetProjection:
    counts = Counter(d.document_id for d in documents)
    docs = {d.document_id: d for d in documents if counts[d.document_id] == 1}
    net_counts = Counter(r["Documento"] for r in totals if r["Serie"] == "Neto")
    net = {
        r["Documento"]: dict(
            r, Componente=NET, **{"Periodo del documento": r["Fecha"][5:7] + "/" + r["Fecha"][:4]}
        )
        for r in totals
        if r["Serie"] == "Neto" and r["Documento"] in docs and net_counts[r["Documento"]] == 1
    }
    gross = {
        r["Documento"]: dict(r, Componente=GROSS_REFERENCE)
        for r in income.rows
        if r["Componente"] in (GROSS, INDEPENDENT) and r["Documento"] in docs
    }
    contexts = {**gross, **net}
    baskets: dict[str, dict[str, Basket]] = {}
    taxes: dict[str, dict[str, Decimal]] = {}
    calculated: dict[str, Decimal] = {}
    differences: dict[str, Decimal] = {}
    diagnostics = {i: "Breakdown unavailable" for i in contexts}
    categories: dict[str, tuple[str, ...]] = {}
    deduction_totals: dict[str, Decimal] = {}
    deduction_comparisons: dict[str, tuple[Decimal, Decimal]] = {}
    for identity, e in income.extractions.items():
        if identity not in docs:
            continue
        d = docs[identity]
        if not d.documentary_period or not d.company_text:
            continue
        year, month = d.documentary_period
        contexts.setdefault(
            identity,
            {
                "Documento": identity,
                "Empresa": d.company_text,
                "Fecha": f"{year:04d}-{month:02d}-01",
                "Periodo del documento": f"{month:02d}/{year}",
            },
        )
        diagnosis = diagnose_breakdown(e).diagnostics
        if any(x.status == Status.CONFLICT for x in diagnosis):
            continue
        earnings, deductions, bridge = diagnosis
        classified = [c for c in classify_extraction(e).concepts if c.nature == Nature.DEDUCTION]
        grouped: dict[str, list[FactEvidence | None]] = {}
        known = []
        tax_concepts = []
        for c in classified:
            category = deduction_category(c)
            if category:
                known.append(category)
                grouped.setdefault(_visual(category), []).append(c.source.get("importe"))
                if category == IRPF:
                    tax_concepts.append(c)
        categories[identity] = tuple(known)
        supported = {f.fact.fact_id for f in deductions.participants}
        approved = deductions.status in (Status.RECONCILED, Status.DIFFERENCE)
        # The authorized documentary target is independent of concept completeness.
        if (total := _money(deductions.target)) is not None:
            deduction_totals[identity] = total
            if (
                approved
                and deductions.calculated is not None
                and deductions.difference is not None
                and deductions.difference != 0
                and all(_money(f) is not None for f in deductions.participants)
            ):
                # Reuse the exact reconciliation result: identified minus documented.
                deduction_comparisons[identity] = (
                    deductions.calculated, deductions.difference,
                )
        baskets[identity] = {}
        for label, parts in grouped.items():
            amounts = tuple(a for f in parts if (a := _money(f)) is not None)
            safe = (
                approved
                and len(amounts) == len(parts)
                and all(f and f.fact.fact_id in supported for f in parts)
            )
            baskets[identity][label] = Basket(amounts, safe, deductions.reason,
                explicit_currency(tuple(f.fact.value if f else None for f in parts)))
        # Scalar references are fallbacks, not extra summands beside their children.
        for label, field in (
            (IRPF, "irpf_importe"),
            (SS, "descuento_seguridad_social"),
            (OTHER, "otras_deducciones"),
        ):
            if label not in grouped or all(_amount(f) is None for f in grouped[label]):
                scalar = _scalar(e, field)
                if (a := _money(scalar)) is not None:
                    baskets[identity][label] = Basket(
                        (a,), False, "Scalar participation not established",
                        explicit_currency((scalar.fact.value if scalar else None,))
                    )
        values = {}
        explicit = _scalar(e, "irpf_porcentaje")
        rate = _amount(explicit)
        if explicit is None or explicit.fact.value.state != ValueState.PRESENT:
            rates = [_amount(c.source.get("porcentaje")) for c in tax_concepts]
            rate = rates[0] if len(rates) == 1 else None
        if rate is not None:
            values[RATE] = rate
        for name in ("base_irpf", "base_sujeta_retencion_irpf"):
            if (base := _money(_scalar(e, name))) is not None:
                values[BASE] = base
                break
        if BASE not in values and len(tax_concepts) == 1:
            if (base := _money(tax_concepts[0].source.get("base"))) is not None:
                values[BASE] = base
        taxes[identity] = values
        net_support = bool(
            identity in net
            and bridge.target
            and (
                bridge.target.fact.fact_id
                in dict(d.observation_facts).get(net[identity]["Observación"], ())
                or (
                    len(d.provenance) > 1
                    and any(
                        o.observation_id == net[identity]["Observación"]
                        and o.magnitude == "documentary_net"
                        for o in d.observations
                    )
                )
            )
        )
        # The existing reviewed bridge covers whole signed columns (including
        # mirrored in-kind adjustments). Visibility never enters this calculation.
        valid = (
            identity in income.compositions
            and net_support
            and len(known) == len(classified)
            and bool(classified)
            and earnings.status == deductions.status == Status.RECONCILED
            and bridge.status in (Status.RECONCILED, Status.DIFFERENCE)
        )
        if valid and bridge.calculated is not None and bridge.difference is not None:
            calculated[identity] = bridge.calculated
            differences[identity] = bridge.difference
            diagnostics.pop(identity, None)
        else:
            diagnostics[identity] = (
                bridge.reason
                if len(known) == len(classified)
                else "Unclassified deduction or adjustment"
            )
    engine = GrossProjection(net, baskets, contexts, DEDUCTIONS, NET, SUBTOTAL)
    return NetProjection(
        engine, gross, taxes, calculated, differences, diagnostics, categories,
        deduction_totals, deduction_comparisons,
    )
