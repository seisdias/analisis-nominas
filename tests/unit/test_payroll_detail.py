"""Presentation only: the universal sheet consumes the existing projections."""

from dataclasses import replace

from src.gross_breakdown import project_gross
from src.income_evolution import project_income
from src.net_breakdown import project_net
from src.payroll_detail import build_detail
from tests.unit.test_net_breakdown import net_fixture
from tests.unit.test_scalar_irpf import scalar_fixture


def detail(d, s, totals):
    income = project_income((d,), {d.document_id: s}, {}, totals)
    net = project_net(income, (d,), totals)
    gross = project_gross(income, (d,))
    return build_detail(d, "2.800,00 €", "2.280,00 €", income, gross, net)


def test_totals_groups_and_bridge_match_existing_projections():
    d, s, totals = net_fixture()
    sheet = detail(d, s, totals)
    assert sheet.gross == "2.800,00 €" and sheet.net == "2.280,00 €"
    assert sheet.deductions == "520,00"
    assert sheet.earnings["Salario base"] == "2.800,00"
    assert sheet.discounts["Retención IRPF"] == "400,00"
    assert sheet.tax["Tipo IRPF (%)"] == "15 %"
    assert sheet.bridge["Neto calculado"] == "2.280,00"
    assert sheet.earning_rows["Salario base"] == [
        {"Concepto original": "salario base", "Importe": "2.800,00"}
    ]


def test_scalar_only_keeps_tax_and_leaves_deductions_unknown():
    d, s, totals = scalar_fixture()
    sheet = detail(d, s, totals)
    assert not sheet.earnings and not sheet.bridge
    assert sheet.deductions == "—"
    assert sheet.discounts["Retención IRPF"] == "400,00"
    assert sheet.tax["Base de retención"] == "2.666,67"


def test_two_alten_names_are_not_coalesced():
    d, s, totals = net_fixture()
    companies = ["ALTEN S.P.A.IN. S.A.", "ALTEN DELIVERY CENTER SPAIN SLU"]
    assert [detail(replace(d, company_text=c), s, totals).company for c in companies] == companies


def test_unknown_totals_and_restricted_document_remain_unavailable():
    d, s, totals = net_fixture()
    income = project_income((d,), {d.document_id: s}, {d.document_id: "Local hold"}, [])
    net = project_net(income, (d,), [])
    sheet = build_detail(d, "—", "—", income, project_gross(income, (d,)), net)
    assert (sheet.gross, sheet.deductions, sheet.net) == ("—", "—", "—")
    assert not sheet.bridge and not sheet.tax
    assert not sheet.earning_rows and not sheet.discount_rows


def test_unresolved_versions_do_not_choose_a_breakdown():
    d, s, totals = net_fixture()
    d = replace(d, provenance=d.provenance + (replace(d.provenance[0], version_id="another"),))
    sheet = detail(d, s, totals)
    assert sheet.deductions == "—"
    assert not sheet.earnings and not sheet.discounts and not sheet.bridge


def test_deduction_total_does_not_convert_currency():
    from src.canonical.serialization import canonical_sha256
    from src.canonical.values import CurrencyCode
    from src.document_concepts import project_extraction

    d, s, totals = net_fixture()
    e = s.extractions[0]
    keys = {
        c.get("importe").fact.fact_key
        for c in e.concepts
        if c.get("columna").fact.value.value == "deducciones"
    } | {"nomina.total_deducir"}
    facts = [
        replace(f.fact, value=replace(f.fact.value, currency=CurrencyCode("USD")))
        if f.fact.fact_key in keys
        else f.fact
        for f in e.facts
    ]
    e = project_extraction(
        e.document_id,
        e.version_id,
        e.extraction_id,
        facts,
        extractor_name=e.extractor_name,
        extractor_revision=e.extractor_revision,
        content_hash=canonical_sha256({f.fact_key: f.value for f in facts}),
    )
    sheet = detail(d, replace(s, extractions=(e,)), totals)
    assert sheet.deductions == "—" and not sheet.bridge


def test_independent_extra_bonus_and_settlement_keep_their_own_totals():
    from src.analytic_dataset import DocumentCategory
    from src.canonical.values import CanonicalValue, ExactDecimal, ValueState
    from src.coverage_view import CATEGORIES

    d, s, totals = net_fixture()
    for category in (
        DocumentCategory.EXTRA,
        DocumentCategory.VARIABLE_BONUS,
        DocumentCategory.SETTLEMENT,
    ):
        doc = replace(
            d,
            category=category,
            gross=CanonicalValue(state=ValueState.PRESENT, value=ExactDecimal(280000, 2)),
        )
        sheet = detail(doc, s, totals)
        assert sheet.kind == CATEGORIES[category] and sheet.gross == "2.800,00 €"
        assert sheet.net == "2.280,00 €" and sheet.deductions == "—"
        assert not sheet.bridge and not sheet.earning_rows
