"""PR #40 regression: scalar-only IRPF is visible in both Analysis modes."""

import json

import pytest
from streamlit.dataframe_util import convert_arrow_bytes_to_pandas_df

from tests.integration.test_analysis_panel import page
from tests.integration.test_document_explorer import isolated_configuration  # noqa: F401
from tests.integration.test_income_view import seed_ordinary
from tests.unit.test_scalar_irpf import scalar_fixture


@pytest.mark.parametrize("parser", ["CoritelParser", "InsisParser"], ids=["Coritel", "INSIS4"])
def test_scalar_irpf_is_visible_in_chart_and_table(tmp_path, monkeypatch, parser):
    e = scalar_fixture(parser)[1].extractions[0]
    monkeypatch.setattr("tests.unit.test_salary_reconstruction.payroll", lambda: e)
    path = tmp_path / "scalar.sqlite"
    seed_ordinary(path)
    before = path.read_bytes()
    monkeypatch.setenv("ANALISIS_NOMINAS_CANONICAL_DB", str(path))
    app = page()
    app.segmented_control(key="panel_mode").set_value("Neto").run()
    assert not app.exception
    assert "Retención IRPF" in app.multiselect(key="panel_deductions").options
    app.multiselect(key="panel_deductions").set_value(["Retención IRPF"]).run()
    assert set(app.dataframe[0].value["Retención IRPF"]) == {"400,00"}
    assert "Subtotal de deducciones" not in app.dataframe[0].value
    assert "Neto calculado" not in app.dataframe[0].value
    assert len(app.get("vega_lite_chart")) == 1
    app.segmented_control(key="panel_mode").set_value("IRPF").run()
    assert not app.exception
    table = app.dataframe[0].value.copy()
    assert set(table["Retención IRPF"]) == {"400,00"}
    assert set(table["Tipo IRPF (%)"]) == {"15 %"}
    assert set(table["Base de retención"]) == {"2.666,67"}
    assert len(app.get("vega_lite_chart")) == 1
    chart = app.get("vega_lite_chart")[0]
    data = convert_arrow_bytes_to_pandas_df(chart.proto.data.data)
    assert set(data["Dato"]) == {"Retención IRPF"} and set(data["Importe"]) == {400}
    app.segmented_control(key="panel_tax_unit").set_value("Tipo de retención (%)").run()
    assert not app.exception and len(app.get("vega_lite_chart")) == 1
    chart = app.get("vega_lite_chart")[0]
    assert json.loads(chart.proto.spec)["encoding"]["y"]["title"] == "Retención (%)"
    data = convert_arrow_bytes_to_pandas_df(chart.proto.data.data)
    assert set(data["Dato"]) == {"Tipo IRPF (%)"} and set(data["Importe"]) == {15}
    assert app.dataframe[0].value.equals(table)
    assert path.read_bytes() == before
