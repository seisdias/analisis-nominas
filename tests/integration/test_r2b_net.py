"""Switch magnitudes in the same chart without losing the payroll context."""

import json

from tests.integration.test_analysis_panel import open_document, page
from tests.integration.test_document_explorer import isolated_configuration  # noqa: F401
from tests.integration.test_income_view import seed_ordinary
from tests.unit.test_net_breakdown import net_fixture


def test_modes_single_chart_and_document_return(tmp_path, monkeypatch):
    e = net_fixture()[1].extractions[0]
    monkeypatch.setattr("tests.unit.test_salary_reconstruction.payroll", lambda: e)
    path = tmp_path / "net.sqlite"
    seed_ordinary(path)
    monkeypatch.setenv("ANALISIS_NOMINAS_CANONICAL_DB", str(path))
    app = page()
    assert not app.exception
    original = app.dataframe[0].value.copy()
    app.segmented_control(key="panel_mode").set_value("Neto").run()
    assert not app.exception
    assert len(app.get("vega_lite_chart")) == 1
    table = app.dataframe[0].value
    assert set(table["Neto calculado"]) == {"2.280,00"}
    app.multiselect(key="panel_deductions").set_value(["Retención IRPF", "Seguridad Social"]).run()
    assert set(app.dataframe[0].value["Subtotal de deducciones"]) == {"500,00"}
    net = app.dataframe[0].value["Neto documental"].copy()
    app.multiselect(key="panel_deductions").set_value([]).run()
    assert app.dataframe[0].value["Neto documental"].equals(net)
    app.segmented_control(key="panel_mode").set_value("IRPF").run()
    assert len(app.get("vega_lite_chart")) == 1
    app.segmented_control(key="panel_tax_unit").set_value("Tipo de retención (%)").run()
    spec = json.loads(app.get("vega_lite_chart")[0].proto.spec)
    assert spec["encoding"]["y"]["title"] == "Retención (%)"
    assert "Importe (€)" not in spec["encoding"]["y"]["title"]
    assert set(app.dataframe[0].value["Tipo IRPF (%)"]) == {"15 %"}
    app.selectbox(key="panel_company").select("Empresa Uno").run()
    app.text_input(key="panel_period").set_value("06/2025 – 07/2025").run()
    open_document(app, app.session_state["panel_valid_ids"][0])
    app.button(key="panel_back").click().run()
    app._page_hash = ""
    assert app.session_state["panel_mode"] == "IRPF"
    assert app.session_state["panel_tax_unit"] == "Tipo de retención (%)"
    assert app.text_input(key="panel_period").value == "06/2025 – 07/2025"
    app.button(key="panel_reset").click().run()
    assert app.session_state["panel_mode"] == "Bruto"
    assert app.dataframe[0].value.equals(original)
