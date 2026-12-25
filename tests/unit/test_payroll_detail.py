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


def test_scalar_only_keeps_documented_total_without_enabling_a_sum():
    d, s, totals = scalar_fixture()
    sheet = detail(d, s, totals)
    assert not sheet.earnings and not sheet.bridge
    assert sheet.deductions == "520,00"
    assert not sheet.deduction_comparison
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
    assert sheet.deductions == "520,00" and sheet.bridge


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


def test_documentary_deductions_are_not_replaced_by_identified_sum():
    for total, expected, difference in (
        (53000, "530,00", "-10,00"),
        (51000, "510,00", "+10,00"),
    ):
        d, s, totals = net_fixture({"nomina.total_deducir": total})
        sheet = detail(d, s, totals)
        assert sheet.deductions == expected
        assert sheet.deduction_comparison == {
            "Conceptos identificados": "520,00",
            "Diferencia": difference,
        }
        assert not sheet.bridge
        income = project_income((d,), {d.document_id: s}, {}, totals)
        projection = project_net(income, (d,), totals)
        selected = projection.select(("Retención IRPF", "Seguridad Social"))
        assert list(selected.subtotals.values()) == [500]
        assert sheet.gross == "2.800,00 €" and sheet.net == "2.280,00 €"


def test_matching_deductions_keep_simple_presentation():
    assert detail(*net_fixture()).deduction_comparison == {}


def test_missing_total_never_uses_concepts_as_documentary_total():
    from src.canonical.values import ValueState
    from tests.unit.test_breakdown_completeness import change

    d, s, totals = net_fixture()
    e = change(s.extractions[0], "total_deducir", None, state=ValueState.UNKNOWN)
    sheet = detail(d, replace(s, extractions=(e,)), totals)
    assert sheet.deductions == "—" and not sheet.deduction_comparison
    assert sheet.discounts["Retención IRPF"] == "400,00"
    assert not sheet.bridge


def test_partial_concepts_keep_original_total_without_comparison():
    from src.canonical.values import ValueState
    from tests.unit.test_breakdown_completeness import change

    d, s, totals = net_fixture()
    e = s.extractions[0]
    key = e.concepts[-1].get("importe").fact.fact_key
    e = change(e, key, None, state=ValueState.UNKNOWN)
    sheet = detail(d, replace(s, extractions=(e,)), totals)
    assert sheet.deductions == "520,00"
    assert not sheet.deduction_comparison and not sheet.bridge


def test_documentary_zero_is_not_missing():
    sheet = detail(*net_fixture({"nomina.total_deducir": 0}))
    assert sheet.deductions == "0,00"
    assert sheet.deduction_comparison["Diferencia"] == "+520,00"


def test_ambiguous_documentary_total_is_not_chosen():
    from src.canonical.serialization import canonical_sha256
    from src.document_concepts import project_extraction
    from tests.unit.test_document_concepts import fact

    d, s, totals = net_fixture()
    e = s.extractions[0]
    facts = [f.fact for f in e.facts] + [fact("payload/total_deducir", 53000)]
    e = project_extraction(
        e.document_id, e.version_id, e.extraction_id, facts,
        extractor_name=e.extractor_name, extractor_revision=e.extractor_revision,
        content_hash=canonical_sha256({f.fact_key: f.value for f in facts}),
    )
    sheet = detail(d, replace(s, extractions=(e,)), totals)
    assert sheet.deductions == "—" and not sheet.deduction_comparison
    assert not sheet.bridge
