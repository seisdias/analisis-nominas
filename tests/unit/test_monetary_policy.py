"""Functional EUR policy changes neither original facts nor documentary guards."""
from dataclasses import replace
from decimal import Decimal

import pytest

from src.canonical.serialization import canonical_sha256
from src.canonical.values import CurrencyCode
from src.document_concepts import project_extraction
from src.economic_averages import category_means, selected_mean
from src.gross_breakdown import project_gross
from src.income_evolution import project_income
from src.net_breakdown import IRPF, SS, project_net
from tests.unit.test_net_breakdown import net_fixture


@pytest.mark.parametrize('currency', [None, 'EUR', 'USD', 'mixed'])
def test_currency_labels_do_not_block_or_convert_analysis(currency):
    d, source, totals = net_fixture()
    e = source.extractions[0]
    facts = []
    for i, f in enumerate(e.facts):
        value = f.fact.value
        if f.fact.fact_key.endswith(('.importe', 'total_devengado', 'total_deducir', 'liquido_percibir', 'irpf_importe')):
            code = ('USD' if i % 2 else 'EUR') if currency == 'mixed' else currency
            value = replace(value, currency=CurrencyCode(code) if code else None)
        facts.append(replace(f.fact, value=value))
    e = project_extraction(e.document_id, e.version_id, e.extraction_id, facts,
        extractor_name=e.extractor_name, extractor_revision=e.extractor_revision,
        content_hash=canonical_sha256({f.fact_key: f.value for f in facts}))
    source = replace(source, extractions=(e,))
    before = tuple(f.fact for f in e.facts)
    income = project_income((d,), {d.document_id: source}, {}, totals)
    gross = project_gross(income, (d,))
    net = project_net(income, (d,), totals)
    mean = category_means(gross, ('Salario base',))['Salario base']
    assert mean is not None and mean.display() == '2.800,00'
    selection = net.select((IRPF, SS))
    assert list(selection.subtotals.values()) == [Decimal('500')]
    mean = selected_mean(net.engine, (IRPF, SS), selection)
    assert mean is not None and mean.display() == '500,00'
    assert net.taxes[d.document_id]['Tipo IRPF (%)'] == 15
    assert tuple(f.fact for f in e.facts) == before
    blocked = project_income((d, d), {d.document_id: source}, {}, totals)
    assert not project_gross(blocked, (d, d)).baskets
