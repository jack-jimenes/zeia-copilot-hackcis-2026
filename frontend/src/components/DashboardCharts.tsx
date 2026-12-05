"use client";

import { useEffect, useRef, useState } from "react";
import {
  ArcElement,
  BarController,
  BarElement,
  CategoryScale,
  Chart as ChartJS,
  DoughnutController,
  Filler,
  Legend,
  LinearScale,
  LineController,
  LineElement,
  PointElement,
  Tooltip,
  type ChartData,
  type ChartDataset,
  type ChartOptions,
} from "chart.js";
import { Chart, Doughnut } from "react-chartjs-2";
import { formatPEN, formatReportMonth } from "@/lib/api";
import type {
  AgentGuide,
  BusinessAreaCard,
  CircuitAnomaly30Pct,
  ForensicBreakdown,
} from "@/lib/types";
import { InfoTip } from "./InfoTip";

ChartJS.register(
  BarController,
  LineController,
  DoughnutController,
  CategoryScale,
  LinearScale,
  BarElement,
  LineElement,
  PointElement,
  ArcElement,
  Tooltip,
  Legend,
  Filler,
);

const AREA_COLORS: Record<string, string> = {
  climatizacion: "#185640",
  iluminacion: "#5f9a6e",
  ventilacion: "#c89642",
  servicios: "#3b6e8c",
  no_medido: "#c0c7bd",
};

const formatPct = (value: number, digits = 1) =>
  value.toLocaleString("es-PE", { maximumFractionDigits: digits });

export function BillVsUsageChart({
  months,
  selectedYm,
  onSelectMonth,
  circuitAnomalies = [],
  usageGuide,
}: {
  months: ForensicBreakdown[];
  selectedYm: string;
  onSelectMonth: (ym: string) => void;
  circuitAnomalies?: CircuitAnomaly30Pct[];
  usageGuide?: AgentGuide;
}) {
  const [selection, setMetricSelection] = useState<{ metric: "mwh" | "tariff"; guide?: AgentGuide }>({ metric: "mwh" });
  const focusUsageMonth = usageGuide !== selection.guide ? usageGuide?.month : undefined;
  const lineMetric = focusUsageMonth ? "mwh" : selection.metric;
  const chartRef = useRef<ChartJS<"bar" | "line", number[], string>>(null);
  const focusIndex = months.findIndex(row => row.ym === focusUsageMonth);
  useEffect(() => {
    if (focusIndex < 0) return;
    let chart = chartRef.current;
    const frame = requestAnimationFrame(() => {
      chart = chartRef.current;
      const point = chart?.getDatasetMeta(1).data[focusIndex];
      if (!chart || !point) return;
      const items = [{ datasetIndex: 0, index: focusIndex }, { datasetIndex: 1, index: focusIndex }];
      chart.setActiveElements(items);
      chart.tooltip?.setActiveElements(items, { x: point.x, y: point.y });
      chart.update("none");
    });
    return () => {
      cancelAnimationFrame(frame);
      chart?.setActiveElements([]);
      chart?.tooltip?.setActiveElements([], { x: 0, y: 0 });
      chart?.update("none");
    };
  }, [focusIndex]);
  const labels = months.map((m) => formatReportMonth(m.ym, m.label));
  const bills = months.map((m) => Math.round(m.total_bill_pen));
  const seriesLine = months.map((m) =>
    lineMetric === "mwh"
      ? Number((m.medidor_kwh / 1000).toFixed(1))
      : Number(m.pu_efectivo_hp_usd_mwh.toFixed(1)),
  );

  // Regla oficial Zeia: umbral de referencia +30 % sobre el período anterior
  const selectedIndex = months.findIndex((m) => m.ym === selectedYm);
  const current =
    selectedIndex >= 0 ? months[selectedIndex] : months[months.length - 1];
  const previous = selectedIndex > 0 ? months[selectedIndex - 1] : undefined;

  const billChangePct =
    previous && current && previous.total_bill_pen > 0
      ? 100 * (current.total_bill_pen / previous.total_bill_pen - 1)
      : null;

  const energyChangePct =
    previous && current && previous.medidor_kwh > 0 && current.medidor_kwh > 0
      ? 100 * (current.medidor_kwh / previous.medidor_kwh - 1)
      : null;

  const exceedsEnergy30 = energyChangePct !== null && energyChangePct > 30;
  const exceedsBill30 = billChangePct !== null && billChangePct > 30;
  const hasCircuitAlerts = circuitAnomalies.length > 0;
  const thresholdActive =
    hasCircuitAlerts ||
    exceedsEnergy30 ||
    (energyChangePct === null && exceedsBill30);

  const useMwhThreshold = Boolean(
    lineMetric === "mwh" && previous && previous.medidor_kwh > 0,
  );
  const thresholdValue =
    useMwhThreshold && previous
      ? Number(((previous.medidor_kwh * 1.3) / 1000).toFixed(1))
      : previous && previous.total_bill_pen > 0
        ? Math.round(previous.total_bill_pen * 1.3)
        : null;
  const thresholdAxis: "y" | "y1" = useMwhThreshold ? "y1" : "y";

  const datasets: ChartDataset<"bar" | "line", number[]>[] = [
    {
      type: "bar",
      label: "Factura (S/)",
      data: bills,
      yAxisID: "y",
      backgroundColor: months.map((m) =>
        m.ym === (focusUsageMonth ?? selectedYm) ? "#185640" : "#a7c8b1",
      ),
      hoverBackgroundColor: "#103c2d",
      borderRadius: 6,
      barPercentage: 0.62,
    },
    {
      type: "line",
      label:
        lineMetric === "mwh"
          ? "Consumo medidor (MWh)"
          : "Tarifa Hora Punta (US$/MWh)",
      data: seriesLine,
      yAxisID: "y1",
      borderColor: lineMetric === "mwh" ? "#b45309" : "#dc2626",
      backgroundColor:
        lineMetric === "mwh"
          ? "rgba(180, 83, 9, 0.14)"
          : "rgba(220, 38, 38, 0.12)",
      pointBackgroundColor: lineMetric === "mwh" ? "#b45309" : "#dc2626",
      pointRadius: 4,
      pointHoverRadius: 6,
      borderWidth: 2.5,
      tension: 0.28,
    },
  ];

  if (thresholdValue !== null && months.length > 0) {
    datasets.push({
      type: "line",
      label: useMwhThreshold
        ? "Umbral +30 % consumo (MWh)"
        : "Referencia +30 % factura (S/)",
      data: months.map(() => thresholdValue),
      yAxisID: thresholdAxis,
      borderColor: "#b45309",
      borderDash: [6, 4],
      borderWidth: 1.6,
      pointRadius: 0,
      pointHoverRadius: 0,
      fill: false,
    });
  }

  const chartData: ChartData<"bar" | "line", number[], string> = {
    labels,
    datasets,
  };

  const options: ChartOptions<"bar" | "line"> = {
    responsive: true,
    maintainAspectRatio: false,
    interaction: { mode: "index", intersect: false },
    onClick: (_event, elements) => {
      if (!elements.length) return;
      const target = months[elements[0].index];
      if (target) onSelectMonth(target.ym);
    },
    plugins: {
      legend: {
        position: "bottom",
        labels: {
          boxWidth: 11,
          usePointStyle: true,
          color: "#43594f",
          font: { size: 11 },
        },
      },
      tooltip: {
        backgroundColor: "#173328",
        padding: 10,
        callbacks: {
          label: (ctx) => {
            const val = ctx.parsed.y ?? 0;
            if (ctx.datasetIndex === 0) return ` Factura: ${formatPEN(val)}`;
            if (ctx.datasetIndex === 1) {
              return lineMetric === "mwh"
                ? ` Consumo: ${months[ctx.dataIndex].medidor_kwh.toLocaleString("es-PE")} kWh`
                : ` Tarifa HP: US$ ${val.toLocaleString("es-PE")}/MWh`;
            }
            return useMwhThreshold
              ? ` Umbral +30 %: ${val.toLocaleString("es-PE")} MWh`
              : ` Ref. +30 %: ${formatPEN(val)}`;
          },
        },
      },
    },
    scales: {
      x: {
        grid: { display: false },
        ticks: { color: "#52675d", font: { size: 11 } },
      },
      y: {
        position: "left",
        grid: { color: "#edf2eb" },
        ticks: {
          color: "#52675d",
          font: { size: 11 },
          callback: (value) => `S/ ${Math.round(Number(value) / 1000)}k`,
        },
      },
      y1: {
        position: "right",
        grid: { drawOnChartArea: false },
        ticks: {
          color: lineMetric === "mwh" ? "#b45309" : "#dc2626",
          font: { size: 11 },
          callback: (value) =>
            lineMetric === "mwh" ? `${value} MWh` : `$${value}`,
        },
      },
    },
  };

  return (
    <div className="bill-chart-shell">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <div className="panel-title-row">
            <h2>
              Factura vs.{" "}
              {lineMetric === "mwh" ? "Consumo (MWh)" : "Tarifa Hora Punta"}
            </h2>
            <InfoTip
              label="Cómo leer el umbral +30 %"
              text="Siguiendo la regla Zeia, se dispara alerta cuando el consumo de un circuito/equipo o del mes supera en +30 % al promedio del mes anterior. Cambia entre Consumo MWh y Tarifa HP para ver si el aumento fue por uso interno o por precio."
            />
          </div>
          <span className="muted block">
            Haz clic en un mes para auditar ese período
          </span>
        </div>
        <div
          className="unifilar-filter no-print"
          role="group"
          aria-label="Indicador superpuesto"
        >
          <button
            type="button"
            aria-pressed={lineMetric === "mwh"}
            onClick={() => setMetricSelection({ metric: "mwh", guide: usageGuide })}
          >
            Consumo MWh
          </button>
          <button
            type="button"
            aria-pressed={lineMetric === "tariff"}
            onClick={() => setMetricSelection({ metric: "tariff", guide: usageGuide })}
          >
            Tarifa HP
          </button>
        </div>
      </div>

      <div className="chart-threshold-row">
        <span
          data-tour="agent-anomalies"
          className={`threshold-pill ${
            hasCircuitAlerts
              ? "is-alert"
              : !previous
                ? "is-neutral"
                : thresholdActive
                  ? "is-alert"
                  : exceedsBill30
                    ? "is-warn"
                    : "is-ok"
          }`}
        >
          {hasCircuitAlerts
            ? `${circuitAnomalies.length} ${circuitAnomalies.length === 1 ? "circuito supera +30 %" : "circuitos superan +30 %"}`
            : !previous
              ? "Regla +30 %: requiere mes anterior"
              : exceedsEnergy30
                ? `Sobreconsumo +${formatPct(energyChangePct ?? 0, 0)} % (supera +30 %)`
                : exceedsBill30
                  ? `Factura +${formatPct(billChangePct ?? 0, 0)} % (alza tarifaria)`
                  : "Consumo dentro del umbral +30 %"}
        </span>
        {thresholdValue !== null && (
          <small className="chart-threshold-ref">
            Línea punteada +30 %:{" "}
            <strong>
              {useMwhThreshold
                ? `${formatPct(thresholdValue, 1)} MWh`
                : formatPEN(thresholdValue)}
            </strong>
          </small>
        )}
      </div>

      {hasCircuitAlerts && (
        <ul
          className="mt-2 space-y-1 text-xs text-[#8a3f19]"
          aria-label="Alertas por circuito que supera promedio del mes anterior más 30 %"
        >
          {circuitAnomalies.slice(0, 3).map((anom) => (
            <li key={anom.circuit_id}>
              <strong>
                {anom.friendly_name} ({anom.circuit_code})
              </strong>
              : +{formatPct(anom.variacion_pct, 1)} % ({formatPct(anom.consumo_actual, 1)} vs.{" "}
              {formatPct(anom.promedio_mes_anterior, 1)} {anom.unit} mes previo · umbral{" "}
              {formatPct(anom.umbral_30_pct, 1)})
            </li>
          ))}
        </ul>
      )}

      <div className="mt-3 h-52 w-full" data-tour="agent-consumption">
        <Chart ref={chartRef} type="bar" data={chartData} options={options} />
      </div>

      <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
        <div
          className="flex flex-wrap gap-1.5 no-print"
          role="group"
          aria-label="Elegir mes por factura"
        >
          {months.map((row) => (
            <button
              key={row.ym}
              type="button"
              onClick={() => onSelectMonth(row.ym)}
              aria-pressed={row.ym === selectedYm}
              className={`rounded-md border px-2.5 py-1 text-xs font-medium transition ${
                row.ym === selectedYm
                  ? "border-[#185640] bg-[#185640] text-white"
                  : "border-[#d6ded5] bg-[#f8faf6] text-[#1c342c] hover:bg-[#e8f0e6]"
              }`}
            >
              {formatReportMonth(row.ym, row.label)}
            </button>
          ))}
        </div>

        <p className="chart-footnote">
          {previous ? (
            energyChangePct !== null ? (
              <>
                Frente a {formatReportMonth(previous.ym, previous.label)}: consumo{" "}
                <strong>
                  {energyChangePct > 0 ? "+" : ""}
                  {formatPct(energyChangePct)} %
                </strong>{" "}
                · factura{" "}
                <strong>
                  {billChangePct !== null && billChangePct > 0 ? "+" : ""}
                  {billChangePct !== null ? `${formatPct(billChangePct)} %` : "—"}
                </strong>
                .
              </>
            ) : (
              <>
                Frente a {formatReportMonth(previous.ym, previous.label)}: factura{" "}
                <strong>
                  {billChangePct !== null && billChangePct > 0 ? "+" : ""}
                  {billChangePct !== null ? `${formatPct(billChangePct)} %` : "—"}
                </strong>
                .
              </>
            )
          ) : (
            "La alerta +30 % requiere datos del mes anterior."
          )}
        </p>
      </div>
    </div>
  );
}

export function InProgressSpendChart({
  months,
  selectedYm,
  estimatedPen,
  onSelectMonth,
}: {
  months: ForensicBreakdown[];
  selectedYm: string;
  estimatedPen: number | null;
  onSelectMonth: (ym: string) => void;
}) {
  const closed = months.filter((row) => row.ym < selectedYm);
  const currentLabel = formatReportMonth(selectedYm);
  const labels = [...closed.map((m) => formatReportMonth(m.ym, m.label)), currentLabel];
  const values = [
    ...closed.map((m) => Math.round(m.total_bill_pen)),
    estimatedPen !== null ? Math.round(estimatedPen) : null,
  ];
  const barColors = [
    ...closed.map(() => "#185640"),
    "rgba(24, 86, 64, 0.32)",
  ];
  const borderColors = [
    ...closed.map(() => "#185640"),
    "#185640",
  ];

  const chartData: ChartData<"bar", (number | null)[], string> = {
    labels,
    datasets: [
      {
        type: "bar",
        label: "Gasto (S/)",
        data: values,
        backgroundColor: barColors,
        borderColor: borderColors,
        borderWidth: [...closed.map(() => 0), 2],
        borderRadius: 6,
        barPercentage: 0.56,
      },
    ],
  };

  const options: ChartOptions<"bar"> = {
    responsive: true,
    maintainAspectRatio: false,
    onClick: (_event, elements) => {
      if (!elements.length) return;
      const target = closed[elements[0].index];
      if (target) onSelectMonth(target.ym);
    },
    plugins: {
      legend: { display: false },
      tooltip: {
        backgroundColor: "#173328",
        padding: 10,
        callbacks: {
          label: (ctx) => {
            const index = ctx.dataIndex;
            if (index >= closed.length) {
              return estimatedPen !== null
                ? ` Cierre proyectado: ${formatPEN(estimatedPen)}`
                : " Pendiente de lecturas";
            }
            return ` Factura cerrada: ${formatPEN(closed[index].total_bill_pen)}`;
          },
        },
      },
    },
    scales: {
      x: { grid: { display: false }, ticks: { color: "#4a5f56", font: { size: 12 } } },
      y: {
        beginAtZero: true,
        grid: { color: "#e8ede7" },
        ticks: {
          color: "#4a5f56",
          font: { size: 11 },
          callback: (value) => formatPEN(Number(value)),
        },
      },
    },
  };

  return (
    <div className="bill-chart-shell">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <div className="panel-title-row">
            <h2>Cierre proyectado vs. facturas anteriores (S/)</h2>
          </div>
          <span className="muted block">
            {estimatedPen !== null
              ? `${currentLabel} muestra el cierre proyectado con la telemetría y la tarifa vigente.`
              : "Haz clic en un mes cerrado para auditar ese período."}
          </span>
        </div>
      </div>

      {closed.length || estimatedPen !== null ? (
        <div className="mt-3 h-52 w-full" data-tour="agent-consumption">
          <Chart type="bar" data={chartData} options={options} />
        </div>
      ) : <p className="chart-footnote mt-3" data-tour="agent-consumption">Aún no hay importes para mostrar.</p>}

      <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap gap-1.5 no-print" role="group" aria-label="Elegir mes">
          {closed.map((row) => (
            <button
              key={row.ym}
              type="button"
              onClick={() => onSelectMonth(row.ym)}
              aria-pressed={false}
              className="rounded-md border border-[#d6ded5] bg-[#f8faf6] px-2.5 py-1 text-xs font-medium text-[#1c342c] transition hover:bg-[#e8f0e6]"
            >
              {formatReportMonth(row.ym, row.label)}
            </button>
          ))}
          <span aria-current="true"
            className="rounded-md border border-[#185640] bg-[#185640] px-2.5 py-1 text-xs font-medium text-white">
            {currentLabel} · En proceso
          </span>
        </div>
      </div>
    </div>
  );
}

export function SpendCompositionChart({
  areas,
  wastePen,
  coveredPct,
  unmeteredPct,
  totalBillPen,
  isProjected = false,
  onInspect,
}: {
  areas: BusinessAreaCard[];
  wastePen: number;
  coveredPct: number;
  unmeteredPct: number;
  totalBillPen?: number;
  isProjected?: boolean;
  onInspect: (areaId: string) => void;
}) {
  const visible = [...areas]
    .filter((a) => a.cost_pen > 0 || a.share_pct > 0)
    .sort((a, b) => {
      if (a.area_id === "no_medido") return 1;
      if (b.area_id === "no_medido") return -1;
      return b.cost_pen - a.cost_pen;
    });

  if (!visible.length) {
    return (
      <section className="exec-panel" aria-label="Composición de gasto por área">
        <div className="panel-header">
          <div>
            <h2>Distribución del gasto mensual</h2>
            <p>Aún no hay reparto por áreas para este período.</p>
          </div>
        </div>
        <p className="panel-footnote">
          El recibo mide la sede completa: repartirlo por áreas requiere la telemetría por circuito del período.
        </p>
      </section>
    );
  }

  const hasMeasuredCoverage = coveredPct > 0 && !isProjected;
  const fallbackTotal = visible.reduce((sum, area) => sum + area.cost_pen, 0);
  const centerTotalPen =
    totalBillPen && totalBillPen > 0 ? totalBillPen : fallbackTotal;

  const data: ChartData<"doughnut", number[], string> = {
    labels: visible.map((a) => a.name),
    datasets: [
      {
        data: visible.map((a) => Math.round(a.cost_pen)),
        backgroundColor: visible.map(
          (a) => AREA_COLORS[a.area_id] ?? "#64748b",
        ),
        borderColor: "#ffffff",
        borderWidth: 2,
        hoverOffset: 6,
      },
    ],
  };

  const options: ChartOptions<"doughnut"> = {
    responsive: true,
    maintainAspectRatio: false,
    cutout: "66%",
    onClick: (_event, elements) => {
      if (!elements.length) return;
      const area = visible[elements[0].index];
      if (area && area.area_id !== "no_medido") onInspect(area.area_id);
    },
    plugins: {
      legend: { display: false },
      tooltip: {
        backgroundColor: "#173328",
        padding: 10,
        callbacks: {
          label: (ctx) => {
            const area = visible[ctx.dataIndex];
            if (!area) return "";
            return ` ${formatPEN(area.cost_pen)} (${area.share_pct.toFixed(1)}%)`;
          },
        },
      },
    },
  };

  return (
    <section
      className="exec-panel composition-card--exec"
      aria-label="Composición de gasto por área"
    >
      <div className="composition-copy">
        <div className="panel-title-row">
          <h2>Distribución del gasto mensual</h2>
          <InfoTip
            label="Sobre la cobertura de medición"
            text={
              hasMeasuredCoverage
                ? `Los tableros principales cubren ${coveredPct.toFixed(1)}% del medidor principal. El ${unmeteredPct.toFixed(1)}% restante se reporta con transparencia como sin medición propia.`
                : "Sin medidores conectados aún: la distribución usa un perfil de referencia estimado sobre la factura mensual. Conecta medidores o sube el histórico para ver cobertura medida."
            }
          />
        </div>
        <p>
          Desperdicio recuperable estimado este mes:{" "}
          <strong>{formatPEN(wastePen)}</strong>. Haz clic en un área para
          inspeccionar sus pisos.
        </p>

        <ul className="composition-legend composition-legend--exec">
          {visible.map((area) => {
            const color = AREA_COLORS[area.area_id] ?? "#64748b";
            const interactive = area.area_id !== "no_medido";
            const content = (
              <>
                <span
                  className="composition-dot"
                  style={{ backgroundColor: color }}
                  aria-hidden="true"
                />
                <span className="composition-name">
                  {area.name}
                  {!interactive && (
                    <InfoTip
                      label="Qué significa Sin medición propia"
                      text="Cargas auxiliares o locales sin submedidor conectado al sistema. No se atribuyen a ningún piso para evitar doble conteo."
                    />
                  )}
                </span>
                <span className="composition-figures">
                  <strong>{formatPEN(area.cost_pen)}</strong>
                  <small>{area.share_pct.toFixed(1)}%</small>
                </span>
              </>
            );

            return (
              <li key={area.area_id}>
                {interactive ? (
                  <button
                    type="button"
                    onClick={() => onInspect(area.area_id)}
                    className="composition-item"
                  >
                    {content}
                  </button>
                ) : (
                  <div className="composition-item composition-item-static is-static">
                    {content}
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      </div>

      <div className="composition-donut-wrap">
        <Doughnut data={data} options={options} />
        <div className="composition-center" aria-hidden="true">
          {hasMeasuredCoverage ? (
            <>
              <small>Cobertura</small>
              <strong>{coveredPct.toFixed(0)}%</strong>
            </>
          ) : (
            <>
              <small>Perfil ref.</small>
              <strong className="is-currency">
                {formatPEN(centerTotalPen)}
              </strong>
            </>
          )}
        </div>
      </div>
    </section>
  );
}
