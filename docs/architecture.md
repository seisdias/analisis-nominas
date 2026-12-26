# Análisis de nóminas · arquitectura comprobada en R.4b

El panel Streamlit de `src/analysis_panel.py` carga una instantánea con el inspector
canónico de solo lectura y aplica el contexto y la línea temporal existentes.
La persistencia queda detrás del inspector. Las proyecciones de ingresos, bruto
y neto reciben los documentos autorizados. No invocan parsers para comparar meses.

`src/payroll_changes.py` aplica el patrón **Adaptador** con `observations`.
Traduce las referencias originales y las categorías visibles a observaciones
exactas con identidad, empresa, mes y composición. Así se pueden sustituir las
proyecciones de entrada por datos sintéticos sin simular Streamlit ni SQLite.
La función pura `compare` compara meses adyacentes y devuelve ambas fuentes.
El panel formatea los cambios y abre la ficha existente. `income_view.py` destaca
los puntos en la gráfica actual. No hay otra consulta ni almacenamiento de cambios.

## Criterios y límites

- Una sola nómina ordinaria por empresa y mes. Una paga independiente no
  sustituye a la ordinaria. La gráfica identifica extras, bonus y atrasos
  independientes, sin usarlos para demostrar continuidad.
- Base y complementos requieren iguales códigos y denominaciones, con sus
  repeticiones. No se comparan categorías incompletas ni se juntan partidas
  sin autorización. Un valor individual puede ser observable sin ser sumable.
- Persistencia orientativa exige cuatro meses consecutivos A, A, B, B con
  importes exactos, cuatro fuentes distintas y A distinto de B. En bruto
  y neto se descartan ventanas con extras, variable o atrasos identificados.
  La constancia de una referencia documental solo describe esa serie.
  En variable y conceptos puntuales se muestran variaciones sin exigir estabilidad.
- A, B, A es puntual. Las demás diferencias quedan sin continuidad suficiente.
  No se atribuye causalidad contractual ni fiscal. El porcentaje relativo
  requiere importe anterior positivo. El IRPF informado se compara en puntos.
- Las pruebas unitarias de `tests/unit/test_payroll_changes.py` cubren ventanas
  y exclusiones. `tests/integration/test_payroll_changes.py` abre ambas fuentes
  y comprueba filtros, gráfica y denominadores.

## Deuda previa

Prioridad media en `analysis_panel.render_panel`. La función ya superaba 100
líneas y coordina filtros, eventos, proyecciones y diálogo. Eso aumenta el riesgo
de perder el contexto al modificar widgets. Extraer en una entrega separada
el tratamiento de eventos de gráfica y tabla bajo las pruebas de navegación.
R.4b mantiene la coordinación existente para evitar una migración de estado.

## R.5a · comparación mensual

En Análisis, **Analizar → Mensual** sustituye el contenido de la gráfica y la
tabla. Elegir todas las empresas permite contrastar filas del mismo mes o de
periodos distintos. Bruto, Neto e IRPF conservan sus medias y cambios por nómina.

El adaptador puro `monthly_comparison.monthly` recibe documentos y puntos de
las proyecciones existentes. Agrupa por periodo y empresa documental, conserva
las identidades para abrir fichas y devuelve celdas y puntos juntos. Puede
probarse con entradas sintéticas, sin Streamlit, consultas ni acceso a PDF.
La función `_monthly_view` de `analysis_panel` se ocupa de la presentación y la
selección. La ficha y sus reglas de apertura son comunes a los cuatro modos.

- El bruto y el neto ordinarios pertenecen a la nómina ordinaria. Base y
  complementos son componentes identificados, sin garantía de fijo completo.
  El subtotal ordinario parcial se toma de la proyección previa, sin restar
  extraordinarias del bruto. Prorratas, extras incluidas, variable y atrasos
  conservan su importe y su categoría.
- Cada pago independiente aporta su bruto una vez. Los puntos medios separan
  valores individuales sin sumarlos. Nunca se suman un bruto y sus componentes.
- El bruto del mes documentado copia el bruto disponible del único documento.
  Los puntos de la línea temporal autorizan mostrar pagos distintos, pero no
  acreditan por sí mismos su aditividad. Con varios documentos no se ofrece
  un total conjunto. Un mes sin documento no genera fila.
- Deuda acotada de prioridad media: para admitir sumas multipago se necesitaría
  exponer en esta proyección la autorización de suma y las relaciones de todos
  los participantes. No se infiere la compatibilidad por fecha o tipo.

Las pruebas paralelas `tests/unit/test_monthly_comparison.py` y
`tests/integration/test_monthly_comparison.py` cubren agrupación y navegación.
