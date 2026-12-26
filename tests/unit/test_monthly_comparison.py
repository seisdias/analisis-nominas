"""Monthly grouping preserves source payments and guarded amounts."""
from dataclasses import replace

import pytest

from src.analytic_dataset import DocumentCategory as Kind
from src.gross_breakdown import CATEGORIES, REFERENCE
from src.monthly_comparison import TOTAL, monthly
from tests.unit.test_income_evolution import fixture


def point(identity, name, value):
    return {"Documento": identity, "Componente": name, "Importe exacto": value}


@pytest.mark.parametrize("kind", [Kind.EXTRA, Kind.VARIABLE_BONUS, Kind.ARREARS_ADJUSTMENT])
def test_separate_payment_never_added_twice(kind):
    d = fixture()[0]
    extra = replace(d, document_id="extra", category=kind)
    points = [point(d.document_id, REFERENCE, "100"), point("extra", REFERENCE, "30"),
              point("extra", CATEGORIES[3], "30")]
    month, = monthly([d, extra], points)
    assert month.sources == (d.document_id, "extra")
    assert month.cells[TOTAL] == "—"
    assert list(month.cells.values()).count("30") == 1
    assert points[1]["Componente"] == REFERENCE


def test_proration_zero_missing_and_single_document_total():
    d = fixture()[0]
    points = [point(d.document_id, REFERENCE, "100"), point(d.document_id, CATEGORIES[2], "0")]
    month, = monthly([d], points)
    assert month.cells[TOTAL] == "100"
    assert month.cells[CATEGORIES[2]] == "0"
    assert month.cells[CATEGORIES[0]] == "—"
    assert monthly([d], [points[1]])[0].cells[TOTAL] == "—"


def test_companies_gaps_and_duplicates():
    d = fixture()[0]
    other = replace(d, document_id="b", company_text="Otra")
    later = replace(d, document_id="c", documentary_period=(2025, 9))
    assert len(monthly([d, other, later], [])) == 3
    assert not monthly([d, d], [point(d.document_id, REFERENCE, "100")])
