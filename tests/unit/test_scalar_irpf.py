"""Scalar IRPF remains documentary evidence without concept-row eligibility."""

from dataclasses import replace

import pytest

from src.canonical.serialization import canonical_sha256
from src.document_concepts import project_extraction
from src.income_evolution import project_income
from src.net_breakdown import BASE, CALCULATED, IRPF, SUBTOTAL, project_net
from tests.unit.test_net_breakdown import net_fixture


def scalar_fixture(parser="CoritelParser"):
    d, s, totals = net_fixture()
    e = s.extractions[0]
    fs = [f.fact for f in e.facts if "conceptos" not in f.fact.fact_key]
    e = project_extraction(
        e.document_id,
        e.version_id,
        e.extraction_id,
        fs,
        extractor_name=parser,
        extractor_revision="synthetic-reviewed-source",
        content_hash=canonical_sha256({f.fact_key: f.value for f in fs}),
    )
    return d, replace(s, extractions=(e,)), totals


def project(d, s, totals, blocked=None, *, duplicate=False):
    docs = (d, d) if duplicate else (d,)
    income = project_income(docs, {d.document_id: s}, blocked or {}, totals)
    return project_net(income, docs, totals)


@pytest.mark.parametrize("parser", ["CoritelParser", "InsisParser"])
def test_scalar_irpf_survives_without_concepts(parser):
    d, s, t = scalar_fixture(parser)
    assert not s.extractions[0].concepts
    p = project(d, s, t)
    assert [r["Importe"] for r in p.tax_rows(percent=False)] == [400]
    assert [r["Importe"] for r in p.tax_rows(percent=True)] == [15]
    assert p.tax_cells()[d.document_id][BASE] == "2.666,67"
    selected = p.select((IRPF,))
    assert selected.cells[d.document_id][IRPF] == "400,00"
    assert not selected.subtotals and not p.calculated
    assert not any(r["Componente"] in (SUBTOTAL, CALCULATED) for r in selected.rows)


def test_concepts_take_precedence_without_adding_the_scalar_again():
    d, s, t = net_fixture()
    p = project(d, s, t)
    assert [r["Importe"] for r in p.tax_rows(percent=False)] == [400]
    assert list(p.select((IRPF,)).subtotals.values()) == [400]


@pytest.mark.parametrize("case", ["absent", "zero", "foreign", "aliases"])
def test_scalar_values_are_never_inferred_or_converted(case):
    from src.canonical.values import CurrencyCode, ValueState
    from tests.unit.test_breakdown_completeness import change
    from tests.unit.test_document_concepts import fact
    from tests.unit.test_salary_reconstruction import rebuild

    d, s, t = scalar_fixture()
    e = s.extractions[0]
    if case == "absent":
        for name in ("irpf_importe", "irpf_porcentaje", "base_irpf"):
            e = change(e, "nomina." + name, None, ValueState.UNKNOWN)
    if case == "zero":
        e = rebuild(e, {"nomina.irpf_importe": 0, "nomina.irpf_porcentaje": 0})
    fs = [f.fact for f in e.facts]
    if case == "foreign":
        fs = [
            replace(f, value=replace(f.value, currency=CurrencyCode("USD")))
            if f.fact_key in ("nomina.irpf_importe", "nomina.base_irpf")
            else f
            for f in fs
        ]
    if case == "aliases":
        fs += [
            fact("payload/irpf_importe", 99900),
            fact("payload/irpf_porcentaje", 9900),
            fact("payload/base_irpf", 999000),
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
    p = project(d, replace(s, extractions=(e,)), t)
    if case == "zero":
        assert [r["Importe"] for r in p.tax_rows(percent=False)] == [0]
        assert [r["Importe"] for r in p.tax_rows(percent=True)] == [0]
    elif case == "foreign":
        assert [r["Importe"] for r in p.tax_rows(percent=False)] == [400]
        assert BASE in p.tax_cells()[d.document_id]
    else:
        assert not p.tax_rows(percent=False)
        assert BASE not in p.tax_cells().get(d.document_id, {})
        if case != "foreign":
            assert not p.tax_rows(percent=True)
    assert not p.select((IRPF,)).subtotals and not p.calculated


@pytest.mark.parametrize(
    "case",
    [
        "blocked",
        "document",
        "versions",
        "extractions",
        "inventory",
        "hash",
        "fact_scope",
        "period",
        "duplicate",
    ],
)
def test_scalar_source_authorization_is_not_relaxed(case):
    from tests.unit.test_salary_reconstruction import rebuild

    d, s, t = scalar_fixture()
    e = s.extractions[0]
    blocked = {d.document_id: "Local hold"} if case == "blocked" else {}
    if case == "document":
        s = replace(s, document_id="another")
    if case == "versions":
        d = replace(d, provenance=d.provenance + (replace(d.provenance[0], version_id="other"),))
        s = replace(s, version_ids=s.version_ids + ("other",))
    if case == "extractions":
        s = replace(s, extractions=(e, e))
    if case == "inventory":
        d = replace(d, provenance=(replace(d.provenance[0], extraction_ids=("other",)),))
    if case == "hash":
        s = replace(s, extractions=(replace(e, content_hash="bad"),))
    if case == "fact_scope":
        f = e.facts[0]
        from src.canonical.facts import DocumentaryFact, FactDraft
        from src.canonical.serialization import deterministic_id

        foreign = DocumentaryFact.from_draft(
            str(deterministic_id("extraction", "other")), FactDraft(f.fact.fact_key, f.fact.value)
        )
        s = replace(s, extractions=(replace(e, facts=(replace(f, fact=foreign), *e.facts[1:])),))
    if case == "period":
        s = replace(s, extractions=(rebuild(e, {"nomina.mes": "7"}),))
    p = project(d, s, t, blocked, duplicate=case == "duplicate")
    assert not p.tax_rows(percent=False) and not p.tax_rows(percent=True)
    assert not p.calculated and not p.select((IRPF,)).subtotals
