"""Synthetic presentation baskets; existing contracts alone authorize sums."""
from dataclasses import replace
from decimal import Decimal

import pytest

from src.canonical.values import ValueState
from src.gross_breakdown import CATEGORIES, project_gross
from src.income_evolution import project_income
from tests.unit.test_breakdown_completeness import change
from tests.unit.test_income_evolution import fixture
from tests.unit.test_salary_reconstruction import rebuild


def projection(changes=None):
    d, s, g = fixture()
    if changes:
        e = s.extractions[0]
        changes = {next((f.fact.fact_key for f in e.facts if f.fact.fact_key.endswith(k.removeprefix('nomina.conceptos'))), k) if k.startswith('nomina.conceptos') else k: v for k, v in changes.items()}
        for key in tuple(changes):
            if changes[key] is None:
                e = change(e, key, None, ValueState.UNKNOWN)
                del changes[key]
        s = replace(s, extractions=(rebuild(e, changes),))
    return project_gross(project_income((d,), {d.document_id: s}, {}, [g]))


def test_two_categories_and_deselection_exact_subtotal():
    p = projection()
    assert p.available == CATEGORIES[:2] + (CATEGORIES[3],)
    selected = p.select(CATEGORIES[:2])
    assert selected.subtotals == {next(iter(p.references)): Decimal('2500')}
    assert p.select(CATEGORIES[:1]).subtotals == {next(iter(p.references)): Decimal('2000')}
    assert not p.select(()).subtotals
    assert len(p.select(()).rows) == 1  # Original gross always stays.


@pytest.mark.parametrize('changes', [
    {'nomina.conceptos.0.concepto': 'Unrecognized'},
    {'nomina.conceptos.0.importe': None},
])
def test_unknown_or_missing_category_is_not_zero(changes):
    p = projection(changes)
    assert not p.select(CATEGORIES[:2]).subtotals
    assert p.select(CATEGORIES[:2]).diagnostics


def test_reconciliation_difference_never_creates_balancing_category():
    p = projection({'nomina.total_devengado': 280001})
    assert CATEGORIES[-1] not in p.available
    assert p.select(CATEGORIES[:2]).subtotals  # Existing signed rows remain additive.


def test_real_zero_is_available():
    p = projection({'nomina.conceptos.0.importe': 0,
                    'nomina.conceptos.0.importe_texto': '0,00',
                    'nomina.total_devengado': 80000})
    assert CATEGORIES[0] in p.available
    assert any(r['Importe'] == 0 for r in p.select(CATEGORIES[:1]).rows)


@pytest.mark.parametrize('case', ['multi', 'duplicate', 'blocked', 'currency', 'overlap'])
def test_existing_identity_currency_and_overlap_guards(case):
    from src.canonical.values import CurrencyCode
    d, s, g = fixture()
    docs = [d]
    blocked = {}
    if case == 'multi':
        d = replace(d, provenance=d.provenance + (replace(d.provenance[0], version_id='other'),))
        docs = [d]
    if case == 'duplicate':
        docs = [d, d]
    if case == 'blocked':
        blocked[d.document_id] = 'Local restriction'
    if case == 'currency':
        e = s.extractions[0]
        fs = tuple(replace(f, fact=replace(f.fact, value=replace(f.fact.value,
             currency=CurrencyCode('USD')))) if f.fact.fact_key.endswith('.importe') else f
             for f in e.facts)
        s = replace(s, extractions=(replace(e, facts=fs),))
    if case == 'overlap':
        e = s.extractions[0]
        s = replace(s, extractions=(replace(e, concepts=e.concepts + e.concepts[:1]),))
    p = project_gross(project_income(docs, {d.document_id: s}, blocked, [g]))
    assert not p.select(CATEGORIES[:2]).subtotals
    assert not p.available


def test_unreviewed_rows_remain_individual_without_subtotal():
    d, s, g = fixture()
    e = replace(s.extractions[0], extractor_revision='unreviewed')
    s = replace(s, extractions=(e,))
    p = project_gross(project_income((d,), {d.document_id: s}, {}, [g]))
    selection = p.select(CATEGORIES[:2])
    assert not selection.subtotals and selection.diagnostics
    assert {r['Componente'] for r in selection.rows} == {'Bruto original', *CATEGORIES[:2]}


def test_independent_extra_excludes_its_children_and_parent_references():
    from src.analytic_dataset import DocumentCategory
    d, s, g = fixture()
    d = replace(d, category=DocumentCategory.EXTRA, original_document_type='PAGA_EXTRA',
        gross=next(f.fact.value for f in s.extractions[0].facts if f.fact.fact_key == 'nomina.total_devengado'))
    s = replace(s, extractions=(rebuild(s.extractions[0], {'nomina.tipo': 'PAGA_EXTRA'}),))
    p = project_gross(project_income((d,), {d.document_id: s}, {}, [g]), (d,))
    assert p.available == (CATEGORIES[3],)
    selected = p.select((CATEGORIES[3],))
    assert list(selected.subtotals.values()) == [Decimal('2800')]
    assert not p.select((CATEGORIES[0], CATEGORIES[3])).subtotals


def test_proration_and_informational_bases_are_not_double_counted():
    from src.canonical.serialization import canonical_sha256
    from src.document_concepts import project_extraction
    from src.salary_reconstruction import reconstruct
    from tests.unit.test_breakdown_completeness import source
    from tests.unit.test_document_concepts import fact
    # Exceltic's exact existing B1 role; no salary inferred from scalar bases.
    e = source(rows=(('devengos', 10000), ('informacion', 5000)), contract=1)
    changes = {}
    for c in e.concepts:
        for key, value in {'codigo':'1', 'concepto':'P.P.EXTRA',
                           'categoria':'paga_extra_incluida'}.items():
            changes[c.get(key).fact.fact_key] = value
    e = rebuild(e, changes)
    fs = [f.fact for f in e.facts] + [fact('nomina.base_ss_comunes', 999999)]
    e = project_extraction(e.document_id, e.version_id, e.extraction_id, fs,
        extractor_name=e.extractor_name, extractor_revision=e.extractor_revision,
        content_hash=canonical_sha256({f.fact_key:f.value for f in fs}))
    from src.gross_breakdown import category
    r = reconstruct(e)
    assert len(r.parts) == 1
    assert category(r.parts[0]) == CATEGORIES[2]


def test_benefit_is_not_guessed_to_be_in_kind():
    from src.economic_classification import Function
    from src.gross_breakdown import category
    from src.salary_reconstruction import reconstruct
    part = reconstruct(fixture()[1].extractions[0]).parts[0]
    assert category(replace(part, source=replace(part.source, function=Function.BENEFITS))) == CATEGORIES[7]
    assert category(replace(part, source=replace(part.source, function=Function.UNKNOWN))) is None


def test_exact_sums_ignore_decimal_precision_and_do_not_cross_documents():
    from decimal import localcontext

    from src.gross_breakdown import _sum
    with localcontext() as ctx:
        ctx.prec = 2
        assert _sum((Decimal('2000.01'), Decimal('500.02'))) == Decimal('2500.03')
    d, s, g = fixture()
    income = project_income((d,), {d.document_id: s}, {}, [g])
    other = 'another-document'
    income.rows.extend([dict(r, Documento=other, Empresa='Another company') for r in income.rows])
    income.breakdowns[other] = income.breakdowns[d.document_id]
    p = project_gross(income)
    assert len(p.select(CATEGORIES[:2]).subtotals) == 2
    assert set(p.select(CATEGORIES[:2]).subtotals.values()) == {Decimal('2500')}


@pytest.mark.parametrize('currency', ['EUR', 'mixed', 'USD'])
def test_currency_contract_is_reused_without_inference(currency):
    from src.canonical.serialization import canonical_sha256
    from src.canonical.values import CurrencyCode, ExactDecimal
    from src.document_concepts import project_extraction
    d, s, g = fixture()
    e = s.extractions[0]
    facts = []
    for f in e.facts:
        value = f.fact.value
        if isinstance(value.value, ExactDecimal) and (currency != 'mixed' or f.fact.fact_key.endswith('.0.importe')):
            value = replace(value, currency=CurrencyCode('EUR' if currency=='mixed' else currency))
        facts.append(replace(f.fact, value=value))
    e = project_extraction(e.document_id, e.version_id, e.extraction_id, facts,
        extractor_name=e.extractor_name, extractor_revision=e.extractor_revision,
        content_hash=canonical_sha256({f.fact_key:f.value for f in facts}))
    s = replace(s, extractions=(e,))
    p = project_gross(project_income((d,), {d.document_id:s}, {}, [g]))
    assert bool(p.select(CATEGORIES[:2]).subtotals) == (currency=='EUR')
    if currency=='mixed':
        assert CATEGORIES[0] in p.available
        assert p.select(CATEGORIES[:2]).diagnostics


def test_category_keeps_individuals_when_group_is_incomplete():
    from src.gross_breakdown import Basket
    p = projection()
    identity = next(iter(p.references))
    p.baskets[identity][CATEGORIES[1]] = Basket((Decimal('500'),), False, 'Missing sibling')
    selected = p.select(CATEGORIES[:2])
    assert selected.cells[identity][CATEGORIES[1]] == '500,00'
    assert not selected.subtotals


@pytest.mark.parametrize('reviewed', [True, False])
def test_multiple_complements_share_chart_and_table_without_parent_sum(reviewed):
    from src.gross_breakdown import LABELS
    from src.income_view import income_chart
    d, s, g = fixture()
    e = s.extractions[0]
    extra = next(c for c in e.concepts if c.get('codigo').fact.value.value == '9032')
    e = rebuild(e, {extra.get('codigo').fact.fact_key: '9002',
                    extra.get('concepto').fact.fact_key: 'plus convenio',
                    extra.get('categoria').fact.fact_key: 'plus_convenio'})
    if not reviewed:
        e = replace(e, extractor_revision='unreviewed')
    s = replace(s, extractions=(e,))
    result = project_gross(project_income((d,), {d.document_id:s}, {}, [g])).select(CATEGORIES[:2])
    assert result.cells[d.document_id][CATEGORIES[1]] == ('800,00' if reviewed else '500,00; 300,00')
    assert bool(result.subtotals) == reviewed
    chart = income_chart(result.rows, technical=False,
                         analysis_labels={name:name for name in LABELS}).to_dict()
    for name in CATEGORIES[:2]:
        values = [r['Importe exacto'] for r in chart['data']['values'] if r['Dato']==name]
        assert '; '.join(values) == result.cells[d.document_id][name]
    assert not any(r['Componente'].startswith('Ordinario') for r in result.rows)
