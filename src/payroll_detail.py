"""Universal payroll sheet: presentation of existing gross/net projections only."""

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

import streamlit as st

from src.analytic_dataset import AnalyticDocument
from src.canonical.values import ValueState
from src.canonical_inspection import InspectionError, open_inspector
from src.coverage_view import CATEGORIES
from src.economic_classification import Nature, classify_extraction
from src.gross_breakdown import GrossProjection, category
from src.gui_presentation import format_period
from src.income_evolution import IncomeProjection
from src.net_breakdown import (
    BASE,
    CALCULATED,
    DIFFERENCE,
    IRPF,
    RATE,
    NetProjection,
    _money,
    _visual,
    deduction_category,
)
from src.salary_reconstruction import ExactAmount


@dataclass(frozen=True)
class PayrollDetail:
    company: str
    period: str
    kind: str
    payment_date: str | None
    gross: str
    deductions: str
    net: str
    earnings: dict[str, str]
    earning_rows: dict[str, list[dict[str, str]]]
    discounts: dict[str, str]
    discount_rows: dict[str, list[dict[str, str]]]
    tax: dict[str, str]
    bridge: dict[str, str]
    deduction_comparison: dict[str, str]


def build_detail(
    document: AnalyticDocument,
    gross_text: str,
    net_text: str,
    income: IncomeProjection,
    gross: GrossProjection,
    net: NetProjection,
) -> PayrollDetail:
    identity = document.document_id
    gross_cells = gross.select(gross.available).cells.get(identity, {})
    net_cells = net.select(net.engine.available).cells.get(identity, {})
    earnings = {
        name: gross_cells[name] for name in gross.available if gross_cells.get(name, "—") != "—"
    }
    discounts = {
        name: net_cells[name] for name in net.engine.available if net_cells.get(name, "—") != "—"
    }
    earning_rows: dict[str, list[dict[str, str]]] = {}
    discount_rows: dict[str, list[dict[str, str]]] = {}
    e = income.extractions.get(identity)
    if e:
        report = income.breakdowns.get(identity)
        roles = {p.source.source.occurrence: category(p) for p in report.parts} if report else {}
        for concept in classify_extraction(e).concepts:
            f = concept.source.get("concepto")
            name = (
                str(f.fact.value.value)
                if f and f.fact.value.state == ValueState.PRESENT
                else "Concepto sin denominación"
            )
            amount = _money(concept.source.get("importe"))
            row = {
                "Concepto original": name,
                "Importe": ExactAmount(amount).display() if amount is not None else "—",
            }
            if concept.nature == Nature.EARNING:
                group = roles.get(concept.source.occurrence) or "Sin categoría disponible"
                earning_rows.setdefault(group, []).append(row)
            elif concept.nature == Nature.DEDUCTION:
                c = deduction_category(concept)
                group = _visual(c) if c else "Sin categoría disponible"
                discount_rows.setdefault(group, []).append(row)
    dates = {
        str(o.payment_date.value)
        for o in document.observations
        if o.payment_date.state == ValueState.PRESENT
    }
    year, month = document.documentary_period or (None, None)
    tax = {
        label: value
        for label, value in net.tax_cells().get(identity, {}).items()
        if label in (BASE, RATE, IRPF) and value != "—"
    }
    bridge = (
        {
            "Bruto documental": gross_text,
            "Neto documental": net_text,
            CALCULATED: net_cells[CALCULATED],
            DIFFERENCE: net_cells[DIFFERENCE],
        }
        if identity in net.calculated
        else {}
    )
    comparison = {}
    if identity in net.deduction_comparisons:
        identified, difference = net.deduction_comparisons[identity]
        comparison = {
            "Conceptos identificados": ExactAmount(identified).display(),
            "Diferencia": ("+" if difference > 0 else "") + ExactAmount(difference).display(),
        }
    return PayrollDetail(
        document.company_text or "No disponible",
        format_period(year, month),
        CATEGORIES[document.category],
        next(iter(dates)) if len(dates) == 1 else None,
        gross_text,
        ExactAmount(net.deduction_totals[identity]).display()
        if identity in net.deduction_totals
        else "—",
        net_text,
        earnings,
        earning_rows,
        discounts,
        discount_rows,
        tax,
        bridge,
        comparison,
    )


def verified_pdf(
    database: Path,
    root: Path | None,
    document: AnalyticDocument,
    authorized_version: str | None,
    *,
    restricted: bool = False,
) -> bytes | None:
    """Use one registered location under the configured root; verify bytes before serving.

    Never infer a filename, pick an unresolved version, or log private paths.
    """
    if root is None or restricted or authorized_version is None:
        return None
    if authorized_version not in {v.version_id for v in document.provenance}:
        return None
    try:
        with open_inspector(database) as inspector:
            versions = inspector.document(document.document_id)["versions"]
        selected = [v for v in versions if v["version"].version_id == authorized_version]
        if len(selected) != 1:
            return None
        original = selected[0]
        locations = [
            location
            for location in original["locations"]
            if location["corpus_id"] == document.corpus_id
        ]
        if len(locations) != 1:
            return None
        relative = Path(locations[0]["relative_path"])
        if relative.is_absolute():
            return None
        base = root.resolve(strict=True)
        path = (base / relative).resolve(strict=True)
        if not path.is_relative_to(base) or not path.is_file():
            return None
        source = original["source_file"]
        if source.media_type != "application/pdf" or path.stat().st_size != source.byte_size:
            return None
        data = path.read_bytes()
        if data.startswith(b"%PDF-") and sha256(data).hexdigest() == source.sha256:
            return data
    except (InspectionError, OSError, RuntimeError, ValueError):
        return None
    return None


def _groups(values: dict[str, str], rows: dict[str, list[dict[str, str]]]) -> None:
    if not values and not rows:
        st.caption("No hay conceptos disponibles.")
    for group in dict.fromkeys((*values, *rows)):
        label = group + (" · " + values[group] if group in values else "")
        with st.expander(label):
            if rows.get(group):
                st.dataframe(rows[group], hide_index=True)
            else:
                st.write("Importe disponible: " + values[group])


def render_detail(detail: PayrollDetail, pdf: bytes | None) -> None:
    st.subheader("Identificación")
    st.write(detail.company)
    st.write(detail.period + " · " + detail.kind)
    if detail.payment_date:
        st.caption("Fecha de pago: " + detail.payment_date)
    st.subheader("Resumen económico")
    columns = st.columns(3)
    for column, label, value in zip(
        columns,
        ("Bruto", "Deducciones", "Neto"),
        (detail.gross, detail.deductions, detail.net),
        strict=True,
    ):
        column.metric(label, value)
    st.subheader("Devengos")
    _groups(detail.earnings, detail.earning_rows)
    st.subheader("Deducciones")
    if detail.deduction_comparison:
        st.dataframe([detail.deduction_comparison], hide_index=True)
        st.caption(
            "Diferencia = conceptos identificados − deducciones documentadas. "
            "Un valor negativo indica que los conceptos suman menos; uno positivo, más."
        )
    _groups(detail.discounts, detail.discount_rows)
    if detail.tax:
        st.dataframe([detail.tax], hide_index=True)
    st.subheader("Conciliación")
    if detail.bridge:
        st.dataframe([detail.bridge], hide_index=True)
    else:
        st.info("No se dispone de todos los conceptos para explicar el líquido")
    st.subheader("Documento original")
    if pdf is not None:
        st.download_button(
            "Descargar PDF original",
            pdf,
            file_name="nomina.pdf",
            mime="application/pdf",
            on_click="ignore",
            key="panel_pdf",
        )
    else:
        st.caption("El PDF no está disponible aquí. Puedes consultar el detalle documental.")
