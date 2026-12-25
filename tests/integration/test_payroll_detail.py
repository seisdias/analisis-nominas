"""Native sheet open/close preserves Analysis without introducing another page."""

import json

import pytest
from streamlit.util import calc_hash

from tests.integration import test_document_explorer as fixtures
from tests.integration.test_analysis_panel import page
from tests.integration.test_income_view import seed_ordinary

database = fixtures.database
isolated_configuration = fixtures.isolated_configuration


def sheet_metrics(app):
    return [m for m in app.metric if m.label in ("Bruto", "Deducciones", "Neto")]


def open_sheet(app, identity):
    app.selectbox(key="panel_open").select(identity).run()
    assert app.button(key="panel_open_button").label == "Ver nómina"
    app.button(key="panel_open_button").click().run()
    assert not app.exception
    return app


@pytest.mark.parametrize("mode", ["Bruto", "Neto", "IRPF"])
def test_dialog_keeps_filters_modes_and_selection(tmp_path, monkeypatch, mode):
    path = tmp_path / "sheet.sqlite"
    seed_ordinary(path)
    monkeypatch.setenv("ANALISIS_NOMINAS_CANONICAL_DB", str(path))
    app = page()
    app.selectbox(key="panel_company").select("Empresa Uno").run()
    app.text_input(key="panel_period").set_value("06/2025 – 07/2025").run()
    app.segmented_control(key="panel_mode").set_value(mode).run()
    before = app.dataframe[0].value.copy()
    selected = app.multiselect[0].value if app.multiselect else None
    open_sheet(app, app.session_state["panel_valid_ids"][0])
    assert app.title[0].value == "Análisis de Nóminas"
    assert [m.label for m in sheet_metrics(app)] == ["Bruto", "Deducciones", "Neto"]
    assert {
        "Identificación",
        "Resumen económico",
        "Devengos",
        "Deducciones",
        "Conciliación",
        "Documento original",
    } <= {h.value for h in app.subheader}
    assert not app.code
    app.button(key="panel_sheet_close").click().run()
    assert not app.exception and not sheet_metrics(app)
    assert app.selectbox(key="panel_company").value == "Empresa Uno"
    assert app.text_input(key="panel_period").value == "06/2025 – 07/2025"
    assert app.segmented_control(key="panel_mode").value == mode
    assert (app.multiselect[0].value if app.multiselect else None) == selected
    assert app.dataframe[0].value.equals(before)
    app.run()
    assert not sheet_metrics(app)  # A persisted chart/table event must not reopen the sheet.


def test_row_opens_correct_sheet_and_secondary_documentary_detail(tmp_path, monkeypatch):
    path = tmp_path / "row.sqlite"
    seed_ordinary(path)
    monkeypatch.setenv("ANALISIS_NOMINAS_CANONICAL_DB", str(path))
    app = page()
    identity = app.session_state["panel_valid_ids"][1]
    key = next(k for k in app.session_state.filtered_state if k.startswith("panel_table_"))
    app.session_state[key] = {"selection": {"rows": [1], "columns": [], "cells": []}}
    app.run()
    assert not app.exception and app.session_state["panel_document"] == identity
    assert app.title[0].value == "Análisis de Nóminas" and sheet_metrics(app)
    assert sheet_metrics(app)[0].value == app.dataframe[0].value.iloc[1]["Bruto original"]
    app.button(key="panel_document_details").click().run()
    app._page_hash = calc_hash("render_documents")
    assert any(h.value == "Ficha documental" for h in app.subheader)
    app.button(key="panel_back").click().run()
    app._page_hash = ""
    assert not sheet_metrics(app)


@pytest.mark.parametrize("ambiguous", [False, True])
def test_chart_opens_only_unambiguous_document(tmp_path, monkeypatch, ambiguous):
    path = tmp_path / "chart.sqlite"
    seed_ordinary(path)
    monkeypatch.setenv("ANALISIS_NOMINAS_CANONICAL_DB", str(path))
    app = page()
    ids = app.session_state["panel_valid_ids"]
    points = [{"Documento": ids[0]}]
    if ambiguous:
        points.append({"Documento": ids[1]})
    chart = app.get("vega_lite_chart")[0]
    states = app._tree.get_widget_states()
    event = states.widgets.add()
    event.id = chart.proto.id
    event.string_value = json.dumps({"selection": {"nomina": points}})
    app._run(states)
    assert not app.exception
    if ambiguous:
        assert not sheet_metrics(app)
        assert any("Selecciona una nómina" in i.value for i in app.info)
    else:
        assert sheet_metrics(app) and app.session_state["panel_document"] == ids[0]
        app.button(key="panel_sheet_close").click().run()
        assert not sheet_metrics(app)


def test_native_dismiss_does_not_reopen_dialog(tmp_path, monkeypatch):
    path = tmp_path / "dismiss.sqlite"
    seed_ordinary(path)
    monkeypatch.setenv("ANALISIS_NOMINAS_CANONICAL_DB", str(path))
    app = page()
    open_sheet(app, app.session_state["panel_valid_ids"][0])
    dialogs = app.get("dialog")
    assert len(dialogs) == 1
    states = app._tree.get_widget_states()
    event = states.widgets.add()
    event.id = dialogs[0].proto.dialog.id
    event.trigger_value = True
    app._run(states)
    assert not app.exception and not sheet_metrics(app)
    app.run()
    assert not sheet_metrics(app) and app.session_state["panel_document"] is None


def test_incomplete_payroll_preserves_visible_period_and_unknown_totals(database):
    app = page()
    app.checkbox(key="panel_incomplete").check().run()
    period = app.dataframe[0].value.iloc[0]["Periodo"]
    open_sheet(app, app.session_state["panel_valid_ids"][0])
    assert not app.exception
    assert [m.value for m in sheet_metrics(app)] == ["—", "—", "—"]
    assert any(period in text.value for text in app.markdown)
    assert any("No se dispone de todos los conceptos" in message.value for message in app.info)


@pytest.mark.parametrize("total, displayed, difference", [
    (53000, "530,00", "-10,00"), (51000, "510,00", "+10,00"),
])
def test_discrepant_deductions_show_documented_total_and_signed_comparison(
    tmp_path, monkeypatch, total, displayed, difference,
):
    from tests.unit.test_net_breakdown import net_fixture

    e = net_fixture({"nomina.total_deducir": total})[1].extractions[0]
    monkeypatch.setattr("tests.unit.test_salary_reconstruction.payroll", lambda: e)
    path = tmp_path / "discrepancy.sqlite"
    seed_ordinary(path)
    monkeypatch.setenv("ANALISIS_NOMINAS_CANONICAL_DB", str(path))
    app = page()
    app.segmented_control(key="panel_mode").set_value("Neto").run()
    before = app.dataframe[0].value.copy()
    open_sheet(app, app.session_state["panel_valid_ids"][0])
    assert sheet_metrics(app)[1].value == displayed
    assert sheet_metrics(app)[0].value == before.iloc[0]["Bruto original"]
    assert sheet_metrics(app)[2].value == before.iloc[0]["Neto documental"]
    comparison = next(d.value for d in app.dataframe if "Conceptos identificados" in d.value)
    assert comparison.iloc[0].to_dict() == {
        "Conceptos identificados": "520,00", "Diferencia": difference,
    }
    assert any("conceptos identificados − deducciones documentadas" in c.value for c in app.caption)
    assert any("No se dispone de todos los conceptos" in i.value for i in app.info)
    assert len(app.get("vega_lite_chart")) == 1
    app.button(key="panel_sheet_close").click().run()
    assert app.dataframe[0].value.equals(before)
