"""Synthetic documentary deductions; no residual or tax-rate inference."""

from dataclasses import replace
from decimal import Decimal

import pytest

from src.canonical.serialization import canonical_sha256
from src.document_concepts import DocumentConcepts, project_extraction
from src.income_evolution import project_income
from src.net_breakdown import IRPF, NET, SS, project_net
from tests.unit.test_breakdown_completeness import source
from tests.unit.test_document_concepts import fact
from tests.unit.test_income_evolution import fixture
from tests.unit.test_salary_reconstruction import rebuild


def net_fixture(changes=None):
    e = source(
        rows=(
            ("devengos", 280000),
            ("deducciones", 40000),
            ("deducciones", 10000),
            ("deducciones", 2000),
        ),
        gross=280000,
        deductions=52000,
        net=228000,
    )
    roles = [
        ("9001", "salario base", "salario_base"),
        ("/401", "retencion irpf", "irpf"),
        ("/350", "trab.cont.comunes", "cotizacion_trabajador"),
        ("/402", "ingreso a cuenta irp", "ingreso_a_cuenta"),
    ]
    attrs = {}
    for c in e.concepts:
        i = int(c.occurrence.rsplit(".", 1)[1])
        for k, v in zip(("codigo", "concepto", "categoria"), roles[i], strict=True):
            attrs[c.get(k).fact.fact_key] = v
    e = rebuild(e, attrs)
    fs = [f.fact for f in e.facts] + [
        fact("nomina.anio", "2025"),
        fact("nomina.mes", "6"),
        fact("nomina.tipo", "NOMINA_ORDINARIA"),
        fact("nomina.irpf_porcentaje", 1500),
        fact("nomina.base_irpf", 266667),
        fact("nomina.irpf_importe", 40000),
        fact("nomina.descuento_seguridad_social", 10000),
    ]
    e = project_extraction(
        e.document_id,
        e.version_id,
        e.extraction_id,
        fs,
        extractor_name=e.extractor_name,
        extractor_revision=e.extractor_revision,
        content_hash=canonical_sha256({f.fact_key: f.value for f in fs}),
    )
    if changes:
        e = rebuild(e, changes)
    d, _, g = fixture()
    net_target = next(f for f in e.facts if f.fact.fact_key == "nomina.liquido_percibir")
    d = replace(
        d, observation_facts=d.observation_facts + (("netobs", (net_target.fact.fact_id,)),)
    )
    s = DocumentConcepts(e.document_id, (e.version_id,), (e,))
    from src.salary_reconstruction import ExactAmount

    amount = net_target.fact.value.value.to_decimal()
    n = dict(
        g,
        Serie="Neto",
        Importe=float(amount),
        Observación="netobs",
        **{"Importe exacto": ExactAmount(amount).display() + " €"},
    )
    return d, s, [g, n]


def result(changes=None):
    d, s, totals = net_fixture(changes)
    income = project_income((d,), {d.document_id: s}, {}, totals)
    return project_net(income, (d,), totals)


def test_irpf_explicit_rate_and_original_net():
    p = result()
    selected = p.select((IRPF, SS))
    assert list(selected.subtotals.values()) == [Decimal("500")]
    assert any(r["Componente"] == NET and r["Importe"] == 2280 for r in selected.rows)
    assert list(p.calculated.values()) == [Decimal("2280")]
    assert list(p.differences.values()) == [Decimal("0")]
    assert any(r["Importe"] == 15 for r in p.tax_rows(percent=True))


def test_hide_deductions_does_not_change_original_or_calculated_net():
    p = result()
    assert list(p.select((IRPF,)).subtotals.values()) == [Decimal("400")]
    assert not p.select(()).subtotals
    assert all(r["Componente"] in (NET, "Neto calculado") for r in p.select(()).rows)
    assert list(p.calculated.values()) == [Decimal("2280")]


def test_documentary_zero_percent_never_derived_from_gross():
    p = result({"nomina.irpf_porcentaje": 0})
    assert [r["Importe"] for r in p.tax_rows(percent=True)] == [0]


def test_net_difference_remains_difference_not_deduction():
    p = result({"nomina.liquido_percibir": 227999})
    assert list(p.differences.values()) == [Decimal(".01")]
    assert list(p.calculated.values()) == [Decimal("2280")]


def project_extraction_result(e, *, withheld=False, duplicate=False, multiversion=False):
    d, _, totals = net_fixture()
    if multiversion:
        d = replace(d, provenance=d.provenance + (replace(d.provenance[0], version_id="other"),))
    source = DocumentConcepts(e.document_id, tuple(v.version_id for v in d.provenance), (e,))
    documents = [d, d] if duplicate else [d]
    income = project_income(
        documents,
        {d.document_id: source},
        {d.document_id: "Local restriction"} if withheld else {},
        totals,
    )
    # Full-context timeline restrictions are applied before this projection.
    return project_net(income, documents, [] if withheld else totals)


def test_absent_tax_and_rate_never_inferred_from_totals():
    from src.canonical.values import ValueState
    from tests.unit.test_breakdown_completeness import change

    e = net_fixture()[1].extractions[0]
    tax = next(c for c in e.concepts if c.get("codigo").fact.value.value == "/401")
    e = change(e, "nomina.irpf_porcentaje", None, ValueState.UNKNOWN)
    e = change(e, "nomina.irpf_importe", None, ValueState.UNKNOWN)
    e = change(e, tax.get("importe").fact.fact_key, None, ValueState.UNKNOWN)
    p = project_extraction_result(e)
    assert not p.tax_rows(percent=True) and not p.tax_rows(percent=False)
    assert not p.calculated and not p.select((IRPF, SS)).subtotals


def test_explicit_rate_has_priority_over_row_and_never_uses_contribution_rate():
    e = net_fixture()[1].extractions[0]
    tax = next(c for c in e.concepts if c.get("codigo").fact.value.value == "/401")
    social = next(c for c in e.concepts if c.get("codigo").fact.value.value == "/350")
    e = rebuild(
        e, {tax.get("porcentaje").fact.fact_key: 1700, social.get("porcentaje").fact.fact_key: 470}
    )
    p = project_extraction_result(e)
    assert [r["Importe"] for r in p.tax_rows(percent=True)] == [15]
    from src.canonical.values import ValueState
    from tests.unit.test_breakdown_completeness import change

    p = project_extraction_result(change(e, "nomina.irpf_porcentaje", None, ValueState.UNKNOWN))
    assert [r["Importe"] for r in p.tax_rows(percent=True)] == [17]


def test_social_scalar_is_not_added_to_its_components():
    p = result({"nomina.descuento_seguridad_social": 999999})
    assert list(p.select((SS,)).subtotals.values()) == [Decimal("100")]


def test_unknown_advance_or_in_kind_adjustment_blocks_bridge_without_residual():
    e = net_fixture()[1].extractions[0]
    other = next(c for c in e.concepts if c.get("codigo").fact.value.value == "/402")
    e = rebuild(e, {other.get("concepto").fact.fact_key: "Anticipo o seguro sin clasificar"})
    p = project_extraction_result(e)
    assert not p.calculated and p.diagnostics
    assert list(p.select((IRPF, SS)).subtotals.values()) == [Decimal("500")]
    assert "Otras deducciones" not in p.available


def test_incomplete_or_unreviewed_deductions_do_not_gain_additivity():
    e = replace(net_fixture()[1].extractions[0], extractor_revision="unreviewed")
    p = project_extraction_result(e)
    assert IRPF in p.available and SS in p.available
    assert not p.select((IRPF, SS)).subtotals and not p.calculated


def test_deduction_currency_label_does_not_convert_or_block_euros():
    from src.canonical.values import CurrencyCode

    e = net_fixture()[1].extractions[0]
    tax = next(c for c in e.concepts if c.get("codigo").fact.value.value == "/401")
    target = tax.get("importe").fact.fact_key
    fs = [
        replace(f.fact, value=replace(f.fact.value, currency=CurrencyCode("USD")))
        if f.fact.fact_key == target
        else f.fact
        for f in e.facts
    ]
    e = project_extraction(
        e.document_id,
        e.version_id,
        e.extraction_id,
        fs,
        extractor_name=e.extractor_name,
        extractor_revision=e.extractor_revision,
        content_hash=canonical_sha256({f.fact_key: f.value for f in fs}),
    )
    p = project_extraction_result(e)
    assert [r["Importe"] for r in p.tax_rows(percent=False)] == [400]
    assert list(p.select((IRPF, SS)).subtotals.values()) == [Decimal("500")]


def test_real_zero_deduction_and_empty_selection():
    e = net_fixture()[1].extractions[0]
    tax = next(c for c in e.concepts if c.get("codigo").fact.value.value == "/401")
    e = rebuild(
        e,
        {
            tax.get("importe").fact.fact_key: 0,
            tax.get("importe_texto").fact.fact_key: "0,00",
            "nomina.total_deducir": 12000,
            "nomina.liquido_percibir": 268000,
        },
    )
    p = project_extraction_result(e)
    assert IRPF in p.available
    assert [r["Importe"] for r in p.tax_rows(percent=False)] == [0]
    assert list(p.select((IRPF,)).subtotals.values()) == [Decimal("0")]
    assert not p.select(()).subtotals


def test_versions_duplicates_and_local_restrictions_remain_blocked():
    e = net_fixture()[1].extractions[0]
    for options in ({"withheld": True}, {"duplicate": True}, {"multiversion": True}):
        p = project_extraction_result(e, **options)
        assert not p.calculated and not p.select((IRPF, SS)).subtotals


@pytest.mark.parametrize("company", ["Empresa", "Other company"])
def test_separate_companies_and_multipayment_documents_never_aggregate(company):
    from src.net_breakdown import SUBTOTAL

    d, s, totals = net_fixture()
    income = project_income((d,), {d.document_id: s}, {}, totals)
    second = replace(d, document_id="second", company_text=company)
    # Independent reference-only payment, no import of the first payment's breakdown.
    totals = totals + [dict(r, Documento="second", Empresa=company) for r in totals]
    p = project_net(income, (d, second), totals)
    selected = p.select((IRPF, SS))
    assert len([r for r in selected.rows if r["Componente"] == NET]) == 2
    assert len([r for r in selected.rows if r["Componente"] == SUBTOTAL]) == 1
    assert selected.cells["second"][IRPF] == "—"


def test_explicit_in_kind_tax_is_separate_and_never_ordinary_irpf():
    from src.net_breakdown import KIND

    e = net_fixture()[1].extractions[0]
    other = next(c for c in e.concepts if c.get("codigo").fact.value.value == "/402")
    e = rebuild(
        e,
        {
            other.get("codigo").fact.fact_key: "FE4",
            other.get("concepto").fact.fact_key: "Retención I.R.P.F. Especie",
            other.get("categoria").fact.fact_key: "irpf_especie",
        },
    )
    e = replace(e, extractor_name="AltranParser")
    p = project_extraction_result(e)
    assert KIND in p.available
    rows = [r for r in p.select((KIND,)).rows if r["Componente"] == KIND]
    assert [r["Importe"] for r in rows] == [20]
    assert not p.calculated and not p.select((IRPF, KIND)).subtotals


def test_scalar_social_without_components_is_reference_only():
    e = net_fixture()[1].extractions[0]
    social = next(c for c in e.concepts if c.get("codigo").fact.value.value == "/350")
    e = rebuild(e, {social.get("concepto").fact.fact_key: "Unclassified"})
    p = project_extraction_result(e)
    rows = [r for r in p.select((SS,)).rows if r["Componente"] == SS]
    assert [r["Importe"] for r in rows] == [100]
    assert not p.select((SS,)).subtotals


def test_deduction_difference_does_not_invent_balancing_other():
    p = result({"nomina.total_deducir": 52001})
    assert not p.calculated and p.diagnostics
    assert list(p.select((IRPF, SS)).subtotals.values()) == [Decimal("500")]
    assert not any("Diferencia" in r["Componente"] for r in p.select((IRPF, SS)).rows)


def test_net_and_tax_views_do_not_mutate_gross_projection():
    from copy import deepcopy

    from src.gross_breakdown import project_gross

    d, s, totals = net_fixture()
    income = project_income((d,), {d.document_id: s}, {}, totals)
    before = deepcopy(project_gross(income, (d,)))
    p = project_net(income, (d,), totals)
    p.select((IRPF, SS))
    p.select(())
    p.tax_rows(percent=True)
    p.tax_cells()
    assert project_gross(income, (d,)) == before


def test_partial_subtotal_is_not_named_or_used_as_net():
    from src.net_breakdown import CALCULATED, SUBTOTAL

    p = result()
    rows = p.select((IRPF,)).rows
    assert next(r["Importe"] for r in rows if r["Componente"] == SUBTOTAL) == 400
    assert next(r["Importe"] for r in rows if r["Componente"] == CALCULATED) == 2280
    assert next(r["Importe"] for r in rows if r["Componente"] == NET) == 2280


def test_tax_row_base_is_used_only_for_its_own_retention():
    from src.canonical.values import ValueState
    from src.net_breakdown import BASE
    from tests.unit.test_breakdown_completeness import change

    e = net_fixture()[1].extractions[0]
    tax = next(c for c in e.concepts if c.get("codigo").fact.value.value == "/401")
    e = change(e, "nomina.base_irpf", None, ValueState.UNKNOWN)
    e = rebuild(e, {tax.get("base").fact.fact_key: 400000})
    p = project_extraction_result(e)
    assert list(p.tax_cells().values())[0][BASE] == "4.000,00"


def test_scalar_tax_stays_available_when_its_row_amount_is_missing():
    from src.canonical.values import ValueState
    from tests.unit.test_breakdown_completeness import change

    e = net_fixture()[1].extractions[0]
    tax = next(c for c in e.concepts if c.get("codigo").fact.value.value == "/401")
    e = change(e, tax.get("importe").fact.fact_key, None, ValueState.UNKNOWN)
    p = project_extraction_result(e)
    assert [r["Importe"] for r in p.tax_rows(percent=False)] == [400]
    assert not p.select((IRPF, SS)).subtotals and not p.calculated
