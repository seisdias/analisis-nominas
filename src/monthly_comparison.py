"""Group existing guarded chart points by employer and month without cross-document arithmetic."""
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from src.analytic_dataset import AnalyticDocument, DocumentCategory
from src.gross_breakdown import CATEGORIES, REFERENCE
from src.income_evolution import ORDINARY
from src.net_breakdown import NET

TOTAL = "Bruto del mes documentado"
ORDINARY_GROSS = "Bruto de nómina ordinaria"
ORDINARY_NET = "Neto de nómina ordinaria"
PAYMENTS = {
    DocumentCategory.EXTRA: "Extra independiente",
    DocumentCategory.VARIABLE_BONUS: "Bonus independiente",
    DocumentCategory.ARREARS_ADJUSTMENT: "Atrasos independientes",
    DocumentCategory.SETTLEMENT: "Liquidación independiente",
    DocumentCategory.BENEFITS: "Beneficios independientes",
}
COMPONENTS = dict(zip(CATEGORIES, CATEGORIES, strict=True))
COMPONENTS.update({CATEGORIES[3]: "Extra incluida", CATEGORIES[4]: "Variable incluida"})
LABELS = (ORDINARY_GROSS, ORDINARY, *COMPONENTS.values(), ORDINARY_NET,
          *PAYMENTS.values(), "Otro documento")


@dataclass(frozen=True)
class Month:
    """One visible row with all source IDs kept outside display cells."""

    sources: tuple[str, ...]
    cells: dict[str, str]
    points: list[dict[str, Any]]


def _month(company: str, period: tuple[int, int], docs: list[AnalyticDocument],
           by_id: dict[str, list[dict[str, Any]]]) -> Month:
    year, month = period
    cells = {"Periodo": f"{month:02}/{year}", "Empresa": company}
    values: dict[str, list[str]] = defaultdict(list)
    points = []
    totals = []
    for doc in docs:
        ordinary = doc.category == DocumentCategory.ORDINARY
        labels = ({REFERENCE: ORDINARY_GROSS, ORDINARY: ORDINARY, NET: ORDINARY_NET, **COMPONENTS}
                  if ordinary else {REFERENCE: PAYMENTS.get(doc.category, "Otro documento")})
        for row in by_id.get(doc.document_id, []):
            name = row["Componente"]
            if name not in labels:
                continue
            if name == REFERENCE:
                totals.append(row["Importe exacto"])
            values[labels[name]].append(row["Importe exacto"])
            points.append(dict(row, Componente=labels[name]))
    cells.update({key: " · ".join(values[key]) or "—" for key in LABELS})
    cells[TOTAL] = totals[0] if len(docs) == len(totals) == 1 else "—"
    return Month(tuple(d.document_id for d in docs), cells, points)


def monthly(documents: Sequence[AnalyticDocument], points: Sequence[dict[str, Any]]) -> list[Month]:
    """Keep distinct payments separate. Skip ambiguous identities and undated records."""
    counts = Counter(d.document_id for d in documents)
    groups: dict[tuple[tuple[int, int], str], list[AnalyticDocument]] = defaultdict(list)
    by_id: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in points:
        by_id[row["Documento"]].append(row)
    for doc in documents:
        if doc.company_text and doc.documentary_period and counts[doc.document_id] == 1:
            groups[doc.documentary_period, doc.company_text].append(doc)
    return [_month(company, period, docs, by_id)
            for (period, company), docs in sorted(groups.items())]
