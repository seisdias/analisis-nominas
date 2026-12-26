"""Contextual Streamlit presentation over existing read-only contracts."""
from collections import Counter
from dataclasses import dataclass, replace
from hashlib import sha256
from pathlib import Path
from typing import Any

import streamlit as st

from src import net_breakdown as net_view
from src.analysis_context import AnalysisContext, ContextFilters, build_context, parse_period
from src.analytic_dataset import DocumentCategory, read_analytic_dataset
from src.annual_view import render_annual
from src.canonical.values import CanonicalValue, ValueState
from src.canonical_inspection import InspectionError, open_inspector
from src.cli_config import Configuration, ConfigurationError, load_config
from src.component_view import component_restrictions, component_visibility, render_components
from src.concepts_view import render_concepts
from src.coverage_view import CATEGORIES, REASONS, _details, render_coverage
from src.document_explorer import format_amount, render_app
from src.documentary_coverage import Availability, CoverageDocument
from src.economic_averages import available_mean, category_means, reference_mean, selected_mean
from src.gross_breakdown import CATEGORIES as GROSS_CATEGORIES
from src.gross_breakdown import (
    LABELS,
    REFERENCE,
    SUBTOTAL,
    GrossProjection,
    GrossSelection,
    project_gross,
)
from src.gui_presentation import (
    canonical_value_text,
    format_period,
    short_id,
)
from src.income_evolution import ORDINARY, IncomeProjection
from src.income_view import income_chart, load_income, render_income
from src.monthly_comparison import LABELS as MONTH_LABELS
from src.monthly_comparison import monthly
from src.payroll_changes import Change, Observation, compare, observations
from src.payroll_detail import PayrollDetail, build_detail, render_detail, verified_pdf
from src.payroll_timeline import Timeline, classified_timeline, reset_categories
from src.salary_reconstruction import ExactAmount


@dataclass(frozen=True)
class PanelSnapshot:
    coverage: tuple[CoverageDocument, ...]
    documents: dict[str, dict[str, Any]]
    timeline: list[dict[str, Any]]


def load_panel(database: Path, withheld: tuple[str, ...] = ()) -> PanelSnapshot:
    """One verified snapshot per rerun, never a cache or a second certification path."""
    with open_inspector(database) as inspector:
        rows = {r['document_id']: r for r in inspector.documents()}
        dataset = read_analytic_dataset(inspector)
        if set(rows) != {d.document_id for d in dataset}:
            raise InspectionError('Inconsistent panel snapshot')
        coverage = tuple(CoverageDocument(d, rows[d.document_id]['company_text'],
            rows[d.document_id]['year'], rows[d.document_id]['month'],
            Availability(rows[d.document_id]['gross']['status']),
            Availability(rows[d.document_id]['net']['status']), d.document_id in withheld) for d in dataset)
        return PanelSnapshot(coverage, rows, inspector.timeline_records())


def context_timeline(snapshot: PanelSnapshot, context: AnalysisContext, filters: ContextFilters,
                     withheld: tuple[str, ...] = ()) -> Timeline:
    years = (filters.period[0][0], filters.period[1][0]) if filters.period else (1, 9999)
    # Evaluate rivals and local holds before any document selection can hide them.
    result = classified_timeline(snapshot.timeline, [d.document for d in snapshot.coverage],
        years=years, company=filters.company, withheld_document_ids=frozenset(withheld))
    ids = {d.document_id for d in context.documents}
    return type(result)([p for p in result.points if p['Documento'] in ids],
                        [r for r in result.table if r['Documento'] in ids], result.ambiguous_periods)


def _clear_document() -> None:
    st.session_state['panel_document'] = None
    for key in list(st.session_state):
        if str(key).startswith(('panel_table_', 'panel_chart_')):
            st.session_state.pop(key, None)


def _reset() -> None:
    reset_categories('panel_categories')
    for key in ('panel_company', 'panel_period', 'panel_incomplete', 'panel_document', 'panel_average', 'panel_open',
                'panel_series', 'panel_series_hidden', 'panel_mode', 'panel_tax_unit',
                'panel_deductions', 'panel_deductions_hidden'):
        st.session_state.pop(key, None)


def _document_rows(snapshot: PanelSnapshot, context: AnalysisContext) -> list[dict[str, Any]]:
    return [{'Periodo': format_period(d.year, d.month), 'Empresa': d.company or 'Empresa desconocida',
             'Categoría': CATEGORIES[d.document.category],
             'Bruto': format_amount(snapshot.documents[d.document_id]['gross']),
             'Neto': format_amount(snapshot.documents[d.document_id]['net']),
             'Versiones': len(d.document.provenance),
             'Revisión': '; '.join(REASONS[r] for r in d.review_reasons) or 'Sin incidencias detectadas',
             'Restricción local': 'Sí' if d.presentation_restricted else 'No',
             'Documento': short_id(d.document_id)} for d in context.documents]



def _detail(database: Path, record: CoverageDocument, snapshot: PanelSnapshot) -> None:
    st.subheader('Ficha documental')
    st.write(f'{record.company or "Empresa desconocida"} · {format_period(record.year, record.month)}')
    st.write(CATEGORIES[record.document.category] + ' · Tipo original: ' + record.document.original_document_type)
    row = snapshot.documents[record.document_id]
    st.dataframe([{'Bruto documental': format_amount(row['gross']), 'Neto documental': format_amount(row['net'])}],
                 hide_index=True, column_config={name: st.column_config.TextColumn(alignment='right')
                 for name in ('Bruto documental', 'Neto documental')})
    st.caption('Los estados de los importes proceden del inspector. Certificado no significa sumable. '
               'EUR es el ámbito de presentación, no evidencia de moneda económica.')
    if record.review_reasons:
        st.warning('; '.join(REASONS[r] for r in record.review_reasons))
    if len(record.document.provenance) > 1:
        st.info('Documento multiversión: se conservan todas las versiones; esta ficha no elige ninguna.')
    render_concepts(database, record.document_id)
    st.subheader('Contexto económico documentado')
    observations = record.document.observations
    if not observations:
        st.info('Sin observaciones económicas. No se infieren moneda, devengo ni fecha de cobro.')
    else:
        st.dataframe([{'Observación': short_id(o.observation_id), 'Magnitud original': o.magnitude,
            'Moneda registrada': o.value.currency.code if o.value.currency else 'Desconocida',
            'Empresa canónica': record.document.employer_id or 'Desconocida', 'Liquidación': canonical_value_text(o.liquidation_period),
            'Devengo': (f'{o.accrual.start} – {o.accrual.end}' if o.accrual.state == ValueState.PRESENT else canonical_value_text(CanonicalValue(state=o.accrual.state, reason_code=o.accrual.reason_code))), 'Fecha de cobro': canonical_value_text(o.payment_date),
            'Elegibilidad': str(o.eligibility)} for o in observations], hide_index=True)
    with st.expander('Trazabilidad: versiones, páginas, extracciones y soporte'):
        _details(record)


def _summary(context: AnalysisContext, filters: ContextFilters) -> None:
    report = context.report
    with st.container(horizontal=True):
        st.metric('Documentos lógicos', len(context.documents))
        st.metric('Meses documentados', len(context.months))
        st.metric('Bruto y neto certificados', len(report.certified_both))
        if filters.period and context.level != 'document':
            st.metric('Meses sin documentación localizada', len(context.missing_months))
    if context.months:
        st.caption('Periodo documental observado: ' + format_period(*context.months[0]) + ' – '
                   + format_period(*context.months[-1]) + '. No equivale a duración contractual.')
    if filters.period and context.level != 'document':
        with st.expander('Meses cubiertos y huecos'):
            st.write('Documentados: ' + (', '.join(format_period(*m) for m in context.months) or 'Ninguno'))
            st.write('Sin documentación localizada: ' + (', '.join(format_period(*m) for m in context.missing_months) or 'Ninguno'))
            st.caption('La ausencia es incierta por contexto incompleto.' if context.gaps_uncertain else
                       'Ausencia documental dentro de esta ventana; no implica desempleo ni salario cero.')
    else:
        st.caption('Para contar huecos, indica una ventana temporal explícita en Periodo.')
    if report.multiversion_ids or report.review_ids or report.restricted_ids:
        st.info(f'{len(report.multiversion_ids)} documentos multiversión · {len(report.review_ids)} con incidencias '
                f'· {len(report.restricted_ids)} con restricción local. Multiversión no implica conflicto sin resolver.')
    st.subheader('Documentación del contexto')
    counts = Counter((d.company or 'Empresa desconocida', str(d.year) if d.year else 'Año desconocido') for d in context.documents)
    st.dataframe([{'Empresa documental': company, 'Año': year, 'Documentos': count}
                  for (company, year), count in sorted(counts.items())], hide_index=True)
    st.dataframe([{'Categoría': CATEGORIES[c], 'Documentos': len(ids)} for c, ids in report.categories if ids], hide_index=True)


def _economic_rows(snapshot: PanelSnapshot, context: AnalysisContext) -> list[dict[str, Any]]:
    """Original individual totals; unknown values are never zero or reconstructed."""
    def amount(value: dict[str, Any]) -> str:
        return format_amount(value) if value['status'] == 'certified' else '—'

    return [{'Periodo': format_period(d.year, d.month),
             'Empresa': d.company or 'No disponible',
             'Tipo': CATEGORIES[d.document.category],
             'Bruto': amount(snapshot.documents[d.document_id]['gross']),
             'Neto': amount(snapshot.documents[d.document_id]['net'])}
            for d in context.documents]


def _open_document(identity: str) -> None:
    st.session_state['panel_document'] = identity


@st.dialog('Nómina', width='large', on_dismiss=_clear_document)
def _payroll_dialog(record: CoverageDocument, detail: PayrollDetail,
                    config: Configuration, version: str | None) -> None:
    pdf = verified_pdf(config.database, config.payroll_directory, record.document, version,
                       restricted=record.presentation_restricted)
    render_detail(detail, pdf)
    if st.button('Ver detalle documental', key='panel_document_details'):
        st.switch_page(st.Page(render_documents))
    if st.button('Cerrar', key='panel_sheet_close'):
        _clear_document()
        st.rerun()


def _average_band(
    snapshot: PanelSnapshot, count: int, mode: str, gross: GrossProjection | None,
    net: net_view.NetProjection | None, selected: tuple[str, ...], selection: GrossSelection,
    *, percent: bool = False,
) -> None:
    engine = gross if mode == 'Bruto' else net.engine if net else None
    if engine is None:
        return
    names = tuple(name for name in selected if name in engine.categories)
    components = category_means(engine, names)
    if mode == 'IRPF':
        assert net is not None
        primary = (available_mean(values.get(net_view.RATE) for values in net.taxes.values())
                   if percent else category_means(engine, (net_view.IRPF,))[net_view.IRPF])
        label = 'IRPF medio (%)' if percent else 'IRPF medio (€)'
        count_label = 'Nóminas con IRPF comparable'
    else:
        field = 'gross' if mode == 'Bruto' else 'net'
        primary = reference_mean(snapshot.documents, engine.references, field)
        label = 'Bruto medio' if mode == 'Bruto' else 'Neto medio'
        count_label = 'Nóminas con ' + ('bruto' if mode == 'Bruto' else 'neto') + ' comparable'
    def display(value: ExactAmount | None) -> str:
        return value.display() + (' %' if percent else ' €') if value else '—'
    def denominator(value: ExactAmount | None) -> str:
        return f'{value.divisor if value else 0} de {count} nóminas filtradas'
    st.caption('Media por nómina disponible · Cada media utiliza solo los importes comparables; '
               'no equivale a una media mensual ni representa necesariamente todo el periodo.')
    with st.container(horizontal=True):
        with st.container():
            st.metric(label, display(primary))
            st.caption(denominator(primary))
        if mode != 'IRPF':
            subtotal = selected_mean(engine, names, selection)
            with st.container():
                st.metric('Conceptos seleccionados · media' if mode == 'Bruto' else 'Deducciones seleccionadas · media', display(subtotal))
                st.caption(denominator(subtotal))
        st.metric(count_label, primary.divisor if primary else 0,
            help='Suma de los importes disponibles dividida entre el número de nóminas indicado. '
                 'Las ausencias no cuentan como cero. Sin importes comparables se muestra —.')
    if components and mode != 'IRPF':
        with st.expander('Medias de conceptos seleccionados'):
            for name, value in components.items():
                st.caption(f'{name}: {display(value)} · {denominator(value)}')


def _period(row: Observation) -> str:
    year, month = divmod(row.month, 12)
    return f'{month + 1:02}/{year}'


def _change_row(change: Change, companies: bool) -> dict[str, str]:
    old, new = change.before, change.after
    rate = new.label == net_view.RATE
    unit = ' %' if rate else ' €'
    delta = ('+' if change.delta > 0 else '') + ExactAmount(change.delta).display()
    pct = change.percent
    return {
        'Fecha': f'{_period(old)} → {_period(new)}',
        **({'Empresa': new.company} if companies else {}),
        'Concepto': 'Cambio de retención' if rate else new.label,
        'Antes': ExactAmount(old.value).display() + unit,
        'Después': ExactAmount(new.value).display() + unit,
        'Variación': delta + (' p. p.' if rate else ' €'),
        'Variación %': '—' if pct is None else ('+' if pct > 0 else '') + ExactAmount(pct).display() + ' %',
        'Tipo de cambio': change.kind,
    }


def _show_changes(changes: list[Change]) -> None:
    with st.expander(f'Cambios de retribución · {len(changes)}'):
        if not changes:
            st.caption('Sin cambios entre meses ordinarios consecutivos comparables.')
            return
        st.caption('Persistente: dos meses al nivel anterior y dos al nuevo. Puntual: vuelve '
                   'al valor anterior al mes siguiente. Un cambio de bruto o neto no acredita '
                   'una subida salarial. Las retenciones se comparan en puntos porcentuales.')
        companies = len({c.after.company for c in changes}) > 1
        rows = [_change_row(c, companies) for c in changes]
        st.table(rows, hide_index=True, height=min(320, 40 + 36 * len(rows)))
        index = st.selectbox('Consultar cambio', range(len(rows)), index=None,
            format_func=lambda i: ' · '.join([rows[i]['Fecha'], changes[i].after.company,
                                              rows[i]['Concepto']]))
        if index is not None:
            change = changes[index]
            with st.container(horizontal=True):
                for source in (change.before, change.after):
                    st.button('Ver nómina ' + _period(source), on_click=_open_document,
                              args=(source.identity,))


def _monthly_view(context: AnalysisContext, income: IncomeProjection, gross: GrossProjection,
                  net: net_view.NetProjection, key: str) -> None:
    """Replace the main chart and table with month groups, keeping source identities private."""
    docs = [r.document for r in context.documents]
    points = [*gross.select(gross.available).rows, *net.engine.references.values(),
              *(p for p in income.rows if p['Componente'] == ORDINARY)]
    months = monthly(docs, points)
    if not months:
        st.info('No hay nóminas con empresa y mes identificados.')
        return
    st.caption('Una fila por empresa y mes, en euros. El ordinario identificado es parcial: '
               'excluye extras, prorratas, variable y atrasos. Base y complementos no prueban '
               'un salario fijo completo. El bruto ordinario ya incluye sus partidas.')
    visible = [p for m in months for p in m.points]
    available = {p['Componente'] for p in visible}
    labels = {name: name for name in MONTH_LABELS if name in available}
    if visible:
        event = st.altair_chart(income_chart(visible, technical=False, analysis_labels=labels),
            width='stretch', key='panel_chart_monthly' + key, on_select='rerun', selection_mode='nomina')
        ids = {p.get('Documento') for p in event.selection.get('nomina', [])}
        if len(ids) == 1 and ids <= {d.document_id for d in docs}:
            _open_document(next(iter(ids)))
        elif ids:
            st.info('Selecciona el mes y la nómina en la tabla.')
    else:
        st.info('Sin importes disponibles para la gráfica.')
    st.subheader('Comparación mensual')
    st.caption('Los pagos independientes son brutos. El punto medio separa importes sin sumarlos. '
               'Con varios documentos el total queda sin calcular. Selecciona una fila para ver sus nóminas.')
    table = [{k: v for k, v in m.cells.items() if k not in MONTH_LABELS or k in available}
             for m in months]
    result = st.dataframe(table, hide_index=True, width='stretch', on_select='rerun',
                          selection_mode='single-row', key='panel_table_monthly' + key)
    if result.selection.rows:
        index = result.selection.rows[0]
        if 0 <= index < len(months):
            _month_sources(months[index].sources, context)


def _month_sources(sources: tuple[str, ...], context: AnalysisContext) -> None:
    """Require explicit choice when more than one document belongs to a month."""
    if len(sources) == 1:
        _open_document(sources[0])
        return
    kinds = {r.document_id: CATEGORIES[r.document.category] for r in context.documents}
    with st.container(horizontal=True):
        for i, identity in enumerate(sources, 1):
            st.button(f'Ver nómina {i} · {kinds[identity]}', on_click=_open_document, args=(identity,))


def _selected_sheet(context: AnalysisContext, config: Configuration, income: IncomeProjection,
                    gross: GrossProjection | None, net: net_view.NetProjection | None,
                    timeline: Timeline, snapshot: PanelSnapshot) -> None:
    by_id = {r.document_id: r for r in context.documents}
    opened_identity = st.session_state.get('panel_document')
    if opened_identity in by_id:
        documents = [d.document for d in context.documents]
        gross = gross if gross is not None else project_gross(income, documents)
        net = net if net is not None else net_view.project_net(income, documents, timeline.points)
        record = by_id[opened_identity]
        original = _economic_rows(snapshot, context)[tuple(by_id).index(opened_identity)]
        detail = build_detail(record.document, original['Bruto'], original['Neto'], income, gross, net)
        detail = replace(detail, period=original['Periodo'])
        extraction = income.extractions.get(opened_identity)
        version = extraction.version_id if extraction else (
            record.document.provenance[0].version_id if len(record.document.provenance) == 1 else None)
        _payroll_dialog(record, detail, config, version)


def render_panel() -> None:
    st.title('Análisis de Nóminas')
    st.caption('Evolución y composición de tu retribución')
    try:
        config = load_config()
        snapshot = load_panel(config.database, config.withheld_document_ids)
    except (ConfigurationError, InspectionError):
        st.error('No se pudo abrir la base configurada en solo lectura. Revisa la configuración y el acceso.')
        return
    with st.container(border=True):
        left, right = st.columns(2)
        company = left.selectbox('Empresa', [None, *sorted({d.company for d in snapshot.coverage if d.company is not None})],
            format_func=lambda x: x if x is not None else 'Todas las empresas', key='panel_company', persist_state='session')
        text = right.text_input('Periodo', placeholder='Todo el histórico · Ej.: 2015 o 03/2015 – 09/2015',
            help='Vacío: histórico completo. Año: 2015. Mes: 09/2022. Intervalo inclusivo: 01/2015 – 06/2016.',
            key='panel_period', persist_state='session')
        st.button('Restablecer filtros', key='panel_reset', on_click=_reset)
        with st.expander('Opciones avanzadas'):
            incomplete = st.checkbox('Solo documentos con empresa o periodo incompleto', key='panel_incomplete', persist_state='session')
    try:
        period = parse_period(text)
    except ValueError as error:
        st.warning(str(error))
        return
    filters = ContextFilters(company, period, incomplete)
    context = build_context(snapshot.coverage, filters)
    context = replace(context, documents=tuple(sorted(context.documents,
        key=lambda d: (d.year or 9999, d.month or 13, d.company or '', d.document_id))))
    by_id = {d.document_id: d for d in context.documents}
    st.session_state['panel_valid_ids'] = tuple(by_id)
    selection_key = sha256(repr((filters, tuple(by_id))).encode()).hexdigest()
    if st.session_state.get('panel_document') and st.session_state['panel_document'] not in by_id:
        _clear_document()
    if not context.documents:
        st.info('No hay coincidencias con los filtros activos. Retira un filtro o usa «Restablecer filtros».')
        return
    timeline = context_timeline(snapshot, context, filters, config.withheld_document_ids)
    income = IncomeProjection([], ())
    gross = None
    net = None
    selection = GrossSelection([], {}, {}, {})
    selected_series: tuple[str, ...] = ()
    columns: tuple[str, ...] = ()
    percent = False
    incomplete_net = False
    labels: tuple[str, ...] = LABELS
    value_title = 'Importe (€)'
    mode = st.segmented_control('Analizar', ('Bruto', 'Neto', 'IRPF', 'Mensual'), default='Bruto',
        required=True, key='panel_mode', persist_state='session')
    if mode == 'Neto':
        columns = (net_view.NET,)
    average_band = st.container()
    st.subheader('Evolución de la retribución', help='Cada punto corresponde a un importe de una nómina. '
        'El desglose parcial no es el sueldo completo. Consulta la nómina para ver sus detalles.')
    try:
        income = load_income(config.database, [d.document for d in context.documents],
                             component_restrictions(timeline.table), timeline.points)
        if mode == 'Mensual':
            docs = [r.document for r in context.documents]
            gross = project_gross(income, docs)
            net = net_view.project_net(income, docs, timeline.points)
            _monthly_view(context, income, gross, net, selection_key)
            _selected_sheet(context, config, income, gross, net, timeline, snapshot)
            return
        if mode == 'Bruto':
            gross = project_gross(income, [d.document for d in context.documents])
            st.caption('Vista: Bruto')
            selected_series = component_visibility(set(gross.available),
                key='panel_series', options=GROSS_CATEGORIES, label='Mostrar conceptos',
                reset_label=None)
            selection = gross.select(selected_series)
        else:
            net = net_view.project_net(income, [d.document for d in context.documents], timeline.points)
            labels = net_view.LABELS
            if mode == 'Neto':
                selected_series = component_visibility(set(net.available), key='panel_deductions',
                    options=(net_view.GROSS_REFERENCE, *net_view.DEDUCTIONS),
                    label='Mostrar conceptos', reset_label=None)
                st.caption('Deducciones con su signo original: son descuentos o ajustes, no ingresos. '
                    'El subtotal seleccionado no cambia el neto documental.')
                selection = net.select(selected_series)
                incomplete_net = bool(net.diagnostics)
                columns = (*selected_series, net_view.NET,
                    *((net_view.CALCULATED, net_view.DIFFERENCE) if net.calculated else ()),
                    *((net_view.SUBTOTAL,) if selection.subtotals else ()))
            else:
                unit = st.segmented_control('IRPF', ('Importe retenido (€)', 'Tipo de retención (%)'),
                    default='Importe retenido (€)', required=True, key='panel_tax_unit', persist_state='session')
                percent = unit == 'Tipo de retención (%)'
                value_title = 'Retención (%)' if percent else 'Importe (€)'
                selection = GrossSelection(net.tax_rows(percent=percent), net.tax_cells(), {}, {})
                columns = tuple(name for name in (net_view.BASE, net_view.RATE, net_view.IRPF)
                    if any(row.get(name, '—') != '—' for row in selection.cells.values()))
        with average_band:
            _average_band(snapshot, len(context.documents), str(mode), gross, net,
                          selected_series, selection,
                          percent=mode == 'IRPF' and value_title == 'Retención (%)')
            engine = gross if gross else net.engine if net else None
            changes = []
            if engine:
                series = (net_view.IRPF,) if mode == 'IRPF' else selected_series
                samples = observations([d.document for d in context.documents], snapshot.documents,
                                       income, engine, series, net, percent, mode == 'IRPF')
                changes = compare(samples)
                _show_changes(changes)
        if selection.rows:
            marks = {(c.after.identity, c.after.label): c.kind for c in changes}
            events = {d.document_id: CATEGORIES[d.document.category] for d in context.documents
                      if d.document.category in (DocumentCategory.EXTRA, DocumentCategory.VARIABLE_BONUS,
                                                 DocumentCategory.ARREARS_ADJUSTMENT)}
            visible = [dict(r, Cambio=marks.get((r['Documento'], r['Componente']),
                                               events.get(r['Documento'], '—')))
                       for r in selection.rows]
            bounds = period or (context.months[0], context.months[-1])
            dates = tuple(f'{year:04d}-{month:02d}-01' for year, month in bounds)
            chart_event = st.altair_chart(income_chart(visible, technical=False,
                period=(dates[0], dates[1]), analysis_labels={name: name for name in labels}, value_title=value_title), width='stretch',
                key='panel_chart_' + selection_key + sha256(repr((mode, value_title, selected_series)).encode()).hexdigest(),
                on_select='rerun', selection_mode='nomina')
            points = chart_event.get('selection', {}).get('nomina', [])
            identities = {p.get('Documento') for p in points if isinstance(p.get('Documento'), str)}
            if points and len(identities) == 1 and all(isinstance(p.get('Documento'), str) and p['Documento'] in by_id for p in points):
                _open_document(next(iter(identities)))
            elif points:
                _clear_document()
                st.info('Selecciona una nómina en la tabla para abrir su ficha.')
        else:
            st.info('No hay importes disponibles para la gráfica en este periodo.')
    except InspectionError:
        st.error('No se pudo consultar la evolución retributiva. La tabla conserva los importes originales.')
    st.subheader('Nóminas y conceptos')
    if selection.diagnostics:
        st.info('No se puede calcular el subtotal de esta selección',
                icon='ℹ️')
    if incomplete_net:
        st.info('Desglose incompleto')
    rows = _economic_rows(snapshot, context)
    multiple_companies = len({d.company for d in context.documents}) > 1
    for identity, row in zip(by_id, rows, strict=True):
        original_gross = row.pop('Bruto')
        original_net = row.pop('Neto')
        if not multiple_companies:
            row.pop('Empresa')
        if mode == 'Bruto':
            row[REFERENCE] = selection.cells.get(identity, {}).get(REFERENCE, original_gross)
            for name in selected_series:
                row[name] = selection.cells.get(identity, {}).get(name, '—')
            if selection.subtotals:
                row[SUBTOTAL] = selection.cells.get(identity, {}).get(SUBTOTAL, '—')
        else:
            fallback = {net_view.NET: original_net, net_view.GROSS_REFERENCE: original_gross}
            for name in columns:
                row[name] = selection.cells.get(identity, {}).get(name, fallback.get(name, '—'))
    st.caption('Ocultar una serie no elimina nóminas. Selecciona una fila para consultar la nómina.')
    event = st.dataframe(rows, hide_index=True, width='stretch', on_select='rerun',
        selection_mode='single-row', key='panel_table_' + selection_key + str(mode),
        column_config={name: st.column_config.TextColumn(alignment='right') for name in (REFERENCE, *selected_series, SUBTOTAL, *columns)})
    if len(event.selection.rows) == 1 and 0 <= event.selection.rows[0] < len(by_id):
        _open_document(tuple(by_id)[event.selection.rows[0]])
    # Accessible alternative to row selection; labels never expose internal identities.
    selected = st.selectbox('Consultar nómina', [None, *by_id],
        format_func=lambda i: 'Selecciona una nómina' if i is None else
        f'{tuple(by_id).index(i) + 1}. {by_id[i].company or "Empresa desconocida"} · '
        f'{format_period(by_id[i].year, by_id[i].month)} · {CATEGORIES[by_id[i].document.category]}',
        key='panel_open', index=None, placeholder='Selecciona una nómina')
    if selected and st.button('Ver nómina', key='panel_open_button'):
        _open_document(selected)
    _selected_sheet(context, config, income, gross, net, timeline, snapshot)


def render_documents() -> None:
    """Existing explorer and coverage, with the detail selected from Analysis."""
    st.title('Documentos')
    if st.button('Volver a Análisis', key='panel_back'):
        _clear_document()
        st.switch_page(st.Page(render_panel))
    selected = st.session_state.get('panel_document')
    if selected:
        try:
            config = load_config()
            snapshot = load_panel(config.database, config.withheld_document_ids)
            record = next((d for d in snapshot.coverage if d.document_id == selected), None)
            if record is not None:
                _detail(config.database, record, snapshot)
            else:
                st.warning('La nómina seleccionada ya no está disponible.')
        except (ConfigurationError, InspectionError):
            st.error('No se pudo consultar la nómina seleccionada.')
    render_app(show_title=False)
    with st.expander('Cobertura documental', key='documents_coverage', on_change='rerun') as coverage:
        if coverage.open:
            render_coverage()
    with st.expander('Informes y evidencia económica'):
        if st.checkbox('Mostrar informes del contexto de Análisis', key='document_reports'):
            try:
                config = load_config()
                snapshot = load_panel(config.database, config.withheld_document_ids)
                filters = ContextFilters(st.session_state.get('panel_company'),
                    parse_period(st.session_state.get('panel_period', '')),
                    st.session_state.get('panel_incomplete', False))
                context = build_context(snapshot.coverage, filters)
                st.session_state['panel_valid_ids'] = tuple(d.document_id for d in context.documents)
                timeline = context_timeline(snapshot, context, filters, config.withheld_document_ids)
                restrictions = component_restrictions(timeline.table)
                _summary(context, filters)
                render_annual(config.database, context, filters, snapshot.documents, restrictions, timeline.points)
                render_income(config.database, [d.document for d in context.documents], restrictions,
                              timeline.points, key='document_income')
                render_components(config.database, [d.document for d in context.documents], restrictions,
                                  key='document_components')
            except (ConfigurationError, InspectionError, ValueError):
                st.error('No se pudieron consultar los informes. Revisa los filtros de Análisis y la base configurada.')
