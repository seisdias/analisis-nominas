"""Monthly change windows and their boundaries."""
from decimal import Decimal

import pytest

from src.net_breakdown import DEDUCTIONS, IRPF, RATE
from src.payroll_changes import Observation, compare


def series(values, label="Salario base"):
    return [Observation(str(i), "A", 2024*12+i, label, Decimal(v)) for i,v in enumerate(values) if v is not None]


@pytest.mark.parametrize("values,kind", [
    ([1,1,2,2],"Persistente"), ([2,2,1,1],"Persistente"),
    ([1,1,2,1],"Puntual"), ([1,2],"Sin continuidad suficiente"),
    ([1,1,2,None,2],"Sin continuidad suficiente"),
    ([1,1,2,3],"Sin continuidad suficiente"),
])
def test_windows(values,kind):
    assert compare(series(values))[0].kind == kind


def test_rate_and_zero():
    change = compare(series([15,17],RATE))[0]
    assert change.delta == 2 and change.percent is None
    assert compare(series([0,2]))[0].percent is None
    assert compare(series([100,90]))[0].percent == -10


@pytest.mark.parametrize("label", ["Variable","Pagas extra","Atrasos y ajustes"])
def test_occasional_series_never_persistent(label):
    assert compare(series([1,1,2,2],label))[0].kind != "Persistente"


def test_boundaries():
    from dataclasses import replace
    a,b = series([1,2],"Complementos")
    assert not compare([a,replace(b,company="B")])
    assert not compare([a,replace(b,members=("other",))])
    assert not compare([a,b,b])
    assert not compare(series([1,None,2]))


@pytest.mark.parametrize("kind", ["EXTRA", "VARIABLE_BONUS", "ARREARS_ADJUSTMENT", "ORDINARY"])
def test_independent_payments_and_duplicate_ordinary_months(kind):
    from dataclasses import replace

    from src.analytic_dataset import DocumentCategory
    from src.gross_breakdown import project_gross
    from src.income_evolution import project_income
    from src.payroll_changes import observations
    from tests.unit.test_income_evolution import fixture

    d, source, point = fixture()
    income = project_income((d,), {d.document_id: source}, {}, [point])
    engine = project_gross(income, (d,))
    other = replace(d, document_id="other", category=DocumentCategory[kind])
    rows = observations([d, other], {d.document_id: {"gross": {"status": "missing"}}},
                        income, engine, ("Salario base",), None, False)
    assert [r.identity for r in rows] == ([] if kind == "ORDINARY" else [d.document_id])


def test_partial_or_overlapping_evidence_blocks_persistence():
    from dataclasses import replace
    rows = series([1,1,2,2],"Complementos")
    rows[0] = replace(rows[0], eligible=False)
    assert compare(rows)[0].kind == "Sin continuidad suficiente"


def deduction_window(label, *, additive=True):
    from dataclasses import replace

    from src.gross_breakdown import Basket
    from src.income_evolution import IncomeProjection
    from src.payroll_changes import observations
    from tests.unit.test_net_breakdown import net_fixture, result

    doc = net_fixture()[0]
    docs = [replace(doc, document_id=str(i), documentary_period=(2025, i + 1))
            for i in range(4)]
    values = [Decimal(v) for v in (15, 15, 17, 17)]
    net = result()
    engine = replace(net.engine, references={}, baskets={
        str(i): {label: Basket((v,), additive)} for i, v in enumerate(values)
    })
    net = replace(net, engine=engine, taxes={str(i): {RATE: v} for i, v in enumerate(values)})
    return observations(docs, {}, IncomeProjection([], ()), engine, (label,), net,
                        label == RATE, tax_only=label in (RATE, IRPF))


@pytest.mark.parametrize("label", [*DEDUCTIONS, RATE])
def test_persistent_deductions_and_reported_rate(label):
    rows = deduction_window(label)
    change, = compare(rows)
    assert change.kind == "Persistente" and change.delta == 2
    assert (change.percent is None) == (label == RATE)
    assert compare(rows[1:])[0].kind == "Sin continuidad suficiente"
    assert not compare([rows[0], *rows[2:]])


def test_nonadditive_tax_remains_visible_without_persistence():
    rows = deduction_window(IRPF, additive=False)
    assert len(rows) == 4 and not any(row.eligible for row in rows)
    assert compare(rows)[0].kind == "Sin continuidad suficiente"
