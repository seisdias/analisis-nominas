"""Dynamic means share the existing Analysis filters and series selection."""
import pytest

from tests.integration import test_document_explorer as fixtures
from tests.integration.test_analysis_panel import page
from tests.integration.test_income_view import seed_ordinary

isolated_configuration = fixtures.isolated_configuration


def test_average_band_and_filters_keep_one_chart_and_original_table(tmp_path, monkeypatch):
    path = tmp_path / 'means.sqlite'
    seed_ordinary(path)
    monkeypatch.setenv('ANALISIS_NOMINAS_CANONICAL_DB', str(path))
    app = page()
    assert not app.exception
    assert [m.label for m in app.metric] == ['Bruto medio', 'Conceptos seleccionados · media', 'Nóminas con bruto comparable']
    assert len(app.get('vega_lite_chart')) == 1 and len(app.dataframe) == 1
    assert any('Media por nómina disponible' in c.value for c in app.caption)
    app.selectbox(key='panel_company').select('Empresa Uno').run()
    app.text_input(key='panel_period').set_value('06/2025').run()
    assert len(app.dataframe[0].value) == 1
    before = app.dataframe[0].value['Bruto original'].copy()
    app.multiselect(key='panel_series').set_value([]).run()
    assert app.metric[1].value == '—'
    assert app.dataframe[0].value['Bruto original'].equals(before)
    app.segmented_control(key='panel_mode').set_value('IRPF').run()
    assert len(app.metric) == 2
    app.segmented_control(key='panel_tax_unit').set_value('Tipo de retención (%)').run()
    assert app.metric[0].label == 'IRPF medio (%)'
    assert len(app.dataframe) == 1


def with_currency(e, currency="EUR"):
    from dataclasses import replace

    from src.canonical.serialization import canonical_sha256
    from src.canonical.values import CurrencyCode
    from src.document_concepts import project_extraction

    fields = ('total_devengado', 'total_deducir', 'liquido_percibir', 'irpf_importe',
              'base_irpf', 'descuento_seguridad_social')
    facts = [replace(f.fact, value=replace(f.fact.value, currency=CurrencyCode(currency) if currency else None))
             if f.fact.fact_key.endswith(('.importe', *fields)) else f.fact for f in e.facts]
    return project_extraction(e.document_id, e.version_id, e.extraction_id, facts,
        extractor_name=e.extractor_name, extractor_revision=e.extractor_revision,
        content_hash=canonical_sha256({f.fact_key: f.value for f in facts}))


@pytest.mark.parametrize("currency", [None, "EUR", "USD"])
def test_exact_gross_means_change_with_categories_and_denominators(tmp_path, monkeypatch, currency):
    from tests.unit.test_salary_reconstruction import payroll

    e = with_currency(payroll(), currency)
    monkeypatch.setattr('tests.unit.test_salary_reconstruction.payroll', lambda: e)
    path = tmp_path / 'eur.sqlite'
    seed_ordinary(path)
    monkeypatch.setenv('ANALISIS_NOMINAS_CANONICAL_DB', str(path))
    app = page()
    assert [m.value for m in app.metric] == ['2.800,00 €', '2.800,00 €', '4']
    app.multiselect(key='panel_series').set_value(['Salario base', 'Complementos']).run()
    assert app.metric[1].value == '2.500,00 €'
    assert set(app.dataframe[0].value['Subtotal seleccionado']) == {'2.500,00'}
    app.multiselect(key='panel_series').set_value(['Complementos']).run()
    assert app.metric[1].value == '500,00 €' and app.metric[0].value == '2.800,00 €'
    assert any('Complementos: 500,00 € · 4 de 4' in c.value for c in app.caption)
    app.selectbox(key='panel_company').select('Empresa Uno').run()
    assert app.metric[2].value == '3'
    app.text_input(key='panel_period').set_value('06/2025 – 07/2025').run()
    assert app.metric[2].value == '2'
    assert any('2 de 2 nóminas' in c.value for c in app.caption)
    app.button(key='panel_reset').click().run()
    assert app.metric[2].value == '4'


@pytest.mark.parametrize("currency", [None, "EUR", "USD"])
def test_net_and_irpf_means_do_not_recalculate_original_net(tmp_path, monkeypatch, currency):
    from tests.unit.test_net_breakdown import net_fixture

    e = with_currency(net_fixture()[1].extractions[0], currency)
    monkeypatch.setattr('tests.unit.test_salary_reconstruction.payroll', lambda: e)
    path = tmp_path / 'net.sqlite'
    seed_ordinary(path)
    monkeypatch.setenv('ANALISIS_NOMINAS_CANONICAL_DB', str(path))
    app = page()
    app.segmented_control(key='panel_mode').set_value('Neto').run()
    assert app.metric[0].value == '2.280,00 €'
    app.multiselect(key='panel_deductions').set_value(['Retención IRPF', 'Seguridad Social']).run()
    assert app.metric[1].value == '500,00 €'
    before = app.dataframe[0].value['Neto documental'].copy()
    app.multiselect(key='panel_deductions').set_value(['Retención IRPF']).run()
    assert app.metric[1].value == '400,00 €'
    assert app.dataframe[0].value['Neto documental'].equals(before)
    app.segmented_control(key='panel_mode').set_value('IRPF').run()
    assert [m.value for m in app.metric] == ['400,00 €', '4']
    app.segmented_control(key='panel_tax_unit').set_value('Tipo de retención (%)').run()
    assert [m.value for m in app.metric] == ['15,00 %', '4']
    assert set(app.dataframe[0].value['Tipo IRPF (%)']) == {'15 %'}
