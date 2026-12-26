"""Changes share the native Analysis filters, averages and payroll dialog."""
from tests.integration import test_document_explorer as fixtures
from tests.integration.test_analysis_panel import page
from tests.integration.test_income_view import seed_ordinary
from tests.unit.test_net_breakdown import net_fixture

isolated_configuration = fixtures.isolated_configuration


def test_change_sources_filters_and_rate_units(tmp_path, monkeypatch):
    docs = iter(net_fixture({"nomina.irpf_porcentaje": rate})[1].extractions[0]
                for rate in (1500, 1700, 1800, 1900))
    monkeypatch.setattr("tests.unit.test_salary_reconstruction.payroll", lambda: next(docs))
    path = tmp_path / "changes.sqlite"
    seed_ordinary(path)
    monkeypatch.setenv("ANALISIS_NOMINAS_CANONICAL_DB", str(path))
    app = page()
    app.selectbox(key="panel_company").select("Empresa Uno").run()
    app.segmented_control(key="panel_mode").set_value("IRPF").run()
    app.segmented_control(key="panel_tax_unit").set_value("Tipo de retención (%)").run()
    assert not app.exception and len(app.get("vega_lite_chart")) == 1
    assert len(app.dataframe) == 1 and len(app.table[0].value) == 1
    assert app.table[0].value.iloc[0]["Variación"] == "+2,00 p. p."
    assert app.metric[1].value == "3"
    ids = app.session_state["panel_valid_ids"]
    next(w for w in app.selectbox if w.label == "Consultar cambio").select(0).run()
    for i, month in enumerate(("06", "07")):
        next(b for b in app.button if b.label == f"Ver nómina {month}/2025").click().run()
        assert app.session_state["panel_document"] == ids[i]
        app.button(key="panel_sheet_close").click().run()
    app.text_input(key="panel_period").set_value("07/2025").run()
    assert not app.table and app.metric[1].value == "1"
