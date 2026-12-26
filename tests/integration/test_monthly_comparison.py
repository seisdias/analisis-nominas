"""Monthly view shares the existing filters, chart and source dialog."""
from tests.integration import test_document_explorer as fixtures
from tests.integration.test_analysis_panel import page
from tests.integration.test_income_view import seed_ordinary

isolated_configuration = fixtures.isolated_configuration


def test_company_month_selection_and_return(tmp_path, monkeypatch):
    path = tmp_path / "monthly.sqlite"
    seed_ordinary(path)
    monkeypatch.setenv("ANALISIS_NOMINAS_CANONICAL_DB", str(path))
    app = page()
    app.segmented_control(key="panel_mode").set_value("Mensual").run()
    assert not app.exception and len(app.get("vega_lite_chart")) == len(app.dataframe) == 1
    table = app.dataframe[0].value
    assert len(table) == 4 and len(set(table["Empresa"])) == 2
    assert set(table["Salario base"]) == {"2.000,00"}
    assert set(table["Complementos"]) == {"500,00"}
    assert set(table["Extra incluida"]) == {"300,00"}
    assert set(table["Bruto del mes documentado"]) == {"2.800,00 €"}
    app.selectbox(key="panel_company").select("Empresa Uno").run()
    app.text_input(key="panel_period").set_value("06/2025 – 07/2025").run()
    assert len(app.dataframe[0].value) == 2
    key = next(k for k in app.session_state.filtered_state if k.startswith("panel_table_monthly"))
    app.session_state[key] = {"selection": {"rows": [1], "columns": [], "cells": []}}
    app.run()
    assert app.session_state["panel_document"] == app.session_state["panel_valid_ids"][1]
    app.button(key="panel_sheet_close").click().run()
    assert app.segmented_control(key="panel_mode").value == "Mensual"
    assert len(app.dataframe[0].value) == 2
