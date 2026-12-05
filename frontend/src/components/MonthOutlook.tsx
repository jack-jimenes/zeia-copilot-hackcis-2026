"use client";

import type { ChartData, ChartOptions } from "chart.js";
import { Chart } from "react-chartjs-2";
import { formatPEN, formatReportMonth } from "@/lib/api";
import type { MonthOutlook, MonthProjection } from "@/lib/types";
import { InfoTip } from "./InfoTip";
import "./DashboardCharts";

const INK = "#4a5f56";
const SPEND = "#185640";
const BAND = "rgba(24, 86, 64, 0.12)";

const NBSP = String.fromCharCode(160);
// Espacio duro para que "S/" no quede separado de la cifra al partir la línea.
const money = (value: number) => formatPEN(value).replace(/\s/g, NBSP);
const kwh = (value: number) => `${Math.round(value).toLocaleString("es-PE")} kWh`;
const pct = (value: number) => `${value > 0 ? "+" : ""}${value.toLocaleString("es-PE", { maximumFractionDigits: 1 })} %`;

function shortDate(iso: string) {
  return `${iso.slice(8, 10)}/${iso.slice(5, 7)}`;
}

function longDate(iso: string) {
  const [year, month, day] = iso.split("-").map(Number);
  return new Date(Date.UTC(year, month - 1, day)).toLocaleDateString("es-PE", { day: "numeric", month: "long", timeZone: "UTC" });
}

type Series = { labels: string[]; dates: (string | null)[]; actual: (number | null)[]; projected: (number | null)[];
  low: (number | null)[]; high: (number | null)[]; lastActual: number };

/** Une el mes en curso y el siguiente; un hueco entre meses evita unir el acumulado que vuelve a cero. */
function buildSeries(blocks: MonthProjection[]): Series {
  const series: Series = { labels: [], dates: [], actual: [], projected: [], low: [], high: [], lastActual: -1 };
  blocks.forEach((block, blockIndex) => {
    if (blockIndex > 0) {
      series.labels.push("");
      series.dates.push(null);
      for (const key of ["actual", "projected", "low", "high"] as const) series[key].push(null);
    }
    const lastActualDay = block.daily.reduce((last, row, index) => (row.kind === "actual" ? index : last), -1);
    const start = Math.max(lastActualDay, 0);
    const span = Math.max(block.daily.length - 1 - start, 1);
    const anchor = lastActualDay >= 0 ? block.daily[lastActualDay].cum_pen : 0;
    block.daily.forEach((row, index) => {
      series.labels.push(shortDate(row.date));
      series.dates.push(row.date);
      const isActual = index <= lastActualDay;
      series.actual.push(isActual ? row.cum_pen : null);
      const projected = index >= lastActualDay && !block.complete;
      series.projected.push(projected ? row.cum_pen : null);
      // Abanico: se abre desde el último corte medido hasta el rango probable del cierre.
      const progress = projected ? (index - start) / span : 0;
      const projectedTail = block.cost_pen - anchor;
      const scale = (bound: number) => (projectedTail > 0 ? (bound - anchor) / projectedTail : 1);
      series.low.push(projected ? anchor + (row.cum_pen - anchor) * (1 + (scale(block.low_pen) - 1) * progress) : null);
      series.high.push(projected ? anchor + (row.cum_pen - anchor) * (1 + (scale(block.high_pen) - 1) * progress) : null);
      if (isActual) series.lastActual = series.labels.length - 1;
    });
  });
  return series;
}

export function OutlookChart({ outlook }: { outlook: MonthOutlook }) {
  const blocks = [outlook.current, ...(outlook.next ? [outlook.next] : [])];
  const series = buildSeries(blocks);
  const pointRadius = series.labels.map((_, index) => (index === series.lastActual ? 4 : 0));
  const data: ChartData<"line", (number | null)[], string> = {
    labels: series.labels,
    datasets: [
      { label: "Rango bajo", data: series.low, borderWidth: 0, pointRadius: 0, fill: false, spanGaps: false },
      { label: "Rango probable", data: series.high, borderWidth: 0, borderColor: BAND, pointRadius: 0, backgroundColor: BAND,
        fill: "-1", spanGaps: false },
      { label: "Medido", data: series.actual, borderColor: SPEND, backgroundColor: SPEND, borderWidth: 2,
        pointRadius, pointHoverRadius: 5, spanGaps: false },
      { label: "Proyectado", data: series.projected, borderColor: SPEND, backgroundColor: SPEND, borderWidth: 2,
        borderDash: [6, 4], pointRadius: 0, pointHoverRadius: 4, spanGaps: false, pointBackgroundColor: SPEND },
    ],
  };
  const options: ChartOptions<"line"> = {
    responsive: true,
    maintainAspectRatio: false,
    interaction: { mode: "index", intersect: false },
    plugins: {
      legend: {
        position: "bottom",
        labels: {
          color: INK, boxWidth: 18, boxHeight: 8,
          filter: (item) => item.text !== "Rango bajo",
          // Medido: barra sólida; proyectado: contorno punteado; rango: banda tenue.
          generateLabels: (chart) => chart.data.datasets.map((dataset, index) => ({
            text: dataset.label ?? "", datasetIndex: index, fontColor: INK,
            fillStyle: dataset.label === "Medido" ? SPEND : dataset.label === "Proyectado" ? "#fff" : BAND,
            strokeStyle: dataset.label === "Rango probable" ? BAND : SPEND,
            lineWidth: dataset.label === "Rango probable" ? 0 : 1.5,
            lineDash: dataset.label === "Proyectado" ? [3, 2] : [],
            hidden: !chart.isDatasetVisible(index),
          })),
        },
      },
      tooltip: {
        backgroundColor: "#173328",
        padding: 10,
        filter: (item) => item.dataset.label !== "Rango bajo" && item.parsed.y !== null,
        callbacks: {
          title: (items) => {
            const date = series.dates[items[0]?.dataIndex ?? -1];
            return date ? longDate(date) : "";
          },
          label: (ctx) => {
            if (ctx.dataset.label === "Rango probable") {
              const low = series.low[ctx.dataIndex];
              return low === null ? "" : ` Rango probable: ${formatPEN(low)} – ${formatPEN(ctx.parsed.y ?? 0)}`;
            }
            return ` ${ctx.dataset.label} (acumulado del mes): ${formatPEN(ctx.parsed.y ?? 0)}`;
          },
        },
      },
    },
    scales: {
      x: { grid: { display: false }, ticks: { color: INK, font: { size: 11 }, autoSkip: true, maxTicksLimit: 10, maxRotation: 0 } },
      y: {
        beginAtZero: true,
        grid: { color: "#e8ede7" },
        ticks: { color: INK, font: { size: 11 }, callback: (value) => formatPEN(Number(value)) },
      },
    },
  };
  return (
    <div className="mt-3 h-56 w-full" role="img"
      aria-label={`Gasto acumulado de ${outlook.current.label}: medido ${formatPEN(outlook.current.actual.cost_pen)}, cierre proyectado ${formatPEN(outlook.current.cost_pen)}${outlook.next ? `; ${outlook.next.label} proyectado ${formatPEN(outlook.next.cost_pen)}` : ""}.`}>
      <Chart type="line" data={data} options={options} />
    </div>
  );
}

const TITLES: Record<MonthOutlook["status"], string> = {
  EN_CURSO: "en curso",
  CERRADO_RECIBO_PENDIENTE: "cerrado · recibo pendiente",
  CONCILIADO: "conciliado con el recibo",
  SIN_LECTURAS: "sin lecturas todavía",
};

export function MonthOutlookPanel({ outlook }: { outlook: MonthOutlook }) {
  const { current, next, tariff, reconciliation } = outlook;
  const monthName = formatReportMonth(current.ym, current.label);
  // Sin recibo no hay tarifa: la proyección se muestra en kWh, sin inventar un precio.
  const priced = tariff.priced !== false && Boolean(tariff.source_ym);
  const tariffNote = priced
    ? `Tarifa del recibo de ${formatReportMonth(tariff.source_ym ?? "", tariff.source_label ?? undefined)}`
    : "Sin recibo con tarifa: la proyección se muestra en kWh";
  return (
    <section className="exec-panel outlook-panel" aria-label={`Proyección de ${monthName}`} data-tour="agent-bill">
      <div className="panel-header">
        <div>
          <div className="panel-title-row">
            <h2>{monthName} {TITLES[outlook.status]}</h2>
            <InfoTip
              label="Cómo se proyecta el mes"
              text="Zeia suma lo medido día a día y proyecta los días que faltan con el patrón de cada día de la semana de las últimas 8 semanas. El recibo anterior solo aporta la tarifa; cuando llega el recibo del mes, se compara con lo proyectado."
            />
          </div>
          <p className="muted">
            {current.as_of
              ? `Medido hasta el ${longDate(current.as_of)} (${current.days_measured} de ${current.days_in_month} días)`
              : "Sin lecturas en el período"}
            {" · "}{tariffNote}
          </p>
        </div>
      </div>

      <div className="outlook-tiles">
        <div>
          <small>{priced ? "Gastado a la fecha" : "Consumido a la fecha"}</small>
          <strong>{priced ? formatPEN(current.actual.cost_pen) : kwh(current.actual.kwh)}</strong>
          <span>{priced ? kwh(current.actual.kwh) : "Sin tarifa para valorizarlo"}</span>
        </div>
        <div className="is-hero">
          <small>{current.complete ? `Cierre de ${monthName}` : `Cierre proyectado de ${monthName}`}</small>
          <strong>{priced ? formatPEN(current.cost_pen) : kwh(current.kwh)}</strong>
          <span>
            {!priced ? (current.complete ? "Consumo del mes" : "Consumo proyectado al cierre")
              : current.complete ? kwh(current.kwh) : `Rango probable ${money(current.low_pen)} – ${money(current.high_pen)}`}
          </span>
        </div>
        {next && (
          <div>
            <small>Proyección de {formatReportMonth(next.ym, next.label)}</small>
            <strong>{priced ? formatPEN(next.cost_pen) : kwh(next.kwh)}</strong>
            <span>{priced ? `Rango probable ${money(next.low_pen)} – ${money(next.high_pen)}` : "Consumo proyectado"}</span>
          </div>
        )}
        <div>
          <small>Recibo del mes</small>
          {reconciliation ? (
            <>
              <strong>{formatPEN(reconciliation.invoice_pen)}</strong>
              <span>
                Zeia estimó {formatPEN(reconciliation.estimated_pen)}
                {reconciliation.diff_pct !== null && ` (${pct(reconciliation.diff_pct)})`}
              </span>
            </>
          ) : (
            <>
              <strong className="kpi-empty">Pendiente</strong>
              <span>Al cargarlo, se concilia con esta proyección.</span>
            </>
          )}
        </div>
      </div>

      {priced && current.days_measured > 0 && <OutlookChart outlook={outlook} />}

      {reconciliation && (
        <p className="chart-footnote">
          {reconciliation.consumption_diff_pct !== null && (
            <>Con la tarifa del propio mes, el consumo proyectado difiere <strong>{pct(reconciliation.consumption_diff_pct)}</strong> del recibo. </>
          )}
          {reconciliation.price_effect_pen !== null && Math.abs(reconciliation.price_effect_pen) >= 1 && (
            <>El cambio de tarifa explica <strong>{formatPEN(reconciliation.price_effect_pen)}</strong> de la diferencia. </>
          )}
          {reconciliation.midmonth_projected_pen !== null && (
            <>A mitad de mes se proyectaba {formatPEN(reconciliation.midmonth_projected_pen)}
              {reconciliation.midmonth_diff_pct !== null && ` (${pct(reconciliation.midmonth_diff_pct)})`}.</>
          )}
        </p>
      )}
      {!reconciliation && priced && current.days_measured > 0 && (
        <p className="chart-footnote">
          Cierre: energía {formatPEN(current.energy_pen)}
          {current.demand_pen > 0 && ` · potencia en hora punta ${formatPEN(current.demand_pen)} (${Math.round(current.demand_kw)} kW)`}
          {current.fixed_pen > 0 && ` · cargos fijos ${formatPEN(current.fixed_pen)}`}
          {current.reactive_pen > 0 && ` · reactiva ${formatPEN(current.reactive_pen)}`}
          {current.profile_basis === "mensual" && " · patrón estimado con el promedio del mes anterior"}
        </p>
      )}
    </section>
  );
}
