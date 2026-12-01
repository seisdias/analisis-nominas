"""One projection drives the chart, selected columns and subtotal interaction."""
import json

from tests.integration.test_analysis_panel import open_document, page
from tests.integration.test_document_explorer import isolated_configuration  # noqa: F401
from tests.integration.test_income_view import seed_ordinary


def test_interactive_gross_shared_values_and_return(tmp_path, monkeypatch):
    path = tmp_path / 'gross.sqlite'
    seed_ordinary(path)
    monkeypatch.setenv('ANALISIS_NOMINAS_CANONICAL_DB', str(path))
    app = page()
    assert not app.exception
    assert len(app.multiselect) == 1
    assert app.multiselect[0].label == 'Mostrar conceptos'
    app.multiselect(key='panel_series').set_value(['Salario base', 'Complementos']).run()
    assert not app.exception
    table = app.dataframe[0].value
    assert set(table['Subtotal seleccionado']) == {'2.500,00'}
    assert set(table['Salario base']) == {'2.000,00'}
    spec = json.loads(app.get('vega_lite_chart')[0].proto.spec)
    assert spec['encoding']['x']['type'] == 'temporal'
    assert len(app.get('vega_lite_chart')) == 1
    app.multiselect(key='panel_series').set_value(['Salario base']).run()
    assert set(app.dataframe[0].value['Subtotal seleccionado']) == {'2.000,00'}
    assert 'Complementos' not in app.dataframe[0].value
    assert len(app.dataframe[0].value) == len(table)
    app.selectbox(key='panel_company').select('Empresa Uno').run()
    app.text_input(key='panel_period').set_value('06/2025 – 08/2025').run()
    open_document(app, app.session_state['panel_valid_ids'][0])
    app.button(key='panel_back').click().run()
    app._page_hash = ''
    assert app.multiselect(key='panel_series').value == ['Salario base']
    assert app.selectbox(key='panel_company').value == 'Empresa Uno'
    assert app.text_input(key='panel_period').value == '06/2025 – 08/2025'
    app.multiselect(key='panel_series').set_value([]).run()
    assert len(app.get('vega_lite_chart')) == 1
    assert list(app.dataframe[0].value.columns) == ['Periodo', 'Tipo', 'Bruto original']
