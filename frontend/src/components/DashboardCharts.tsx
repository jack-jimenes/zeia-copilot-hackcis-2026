"use client";

import { useState } from "react";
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
  type ChartOptions,
} from "chart.js";
import { Chart, Doughnut } from "react-chartjs-2";
import { formatPEN } from "@/lib/api";
import type { BusinessAreaCard, ForensicBreakdown } from "@/lib/types";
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

export function BillVsUsageChart({
  months,
  selectedYm,
  onSelectMonth,
}: {
  months: ForensicBreakdown[];
  selectedYm: string;
  onSelectMonth: (ym: string) => void;
}) {
  const [lineMetric, setLineMetric] = useState<"mwh" | "tariff">("mwh");
  const labels = months.map((m) => m.label);
  const bills = months.map((m) => Math.round(m.total_bill_pen));
  const seriesLine = months.map((m) =>
    lineMetric === "mwh" ? Number((m.medidor_kwh / 1000).toFixed(1)) : Number(m.pu_efectivo_hp_usd_mwh.toFixed(1)),
  );

  const chartData: ChartData<"bar" | "line", number[], string> = {
    labels,
    datasets: [
      {
        type: "bar",
        label: "Factura (S/)",
        data: bills,
        yAxisID: "y",
        backgroundColor: months.map((m) => (m.ym === selectedYm ? "#185640" : "#a7c8b1")),
        hoverBackgroundColor: "#103c2d",
        borderRadius: 6,
        barPercentage: 0.62,
      },
      {
        type: "line",
        label: lineMetric === "mwh" ? "Consumo medidor (MWh)" : "Tarifa Hora Punta (US$/MWh)",
        data: seriesLine,
        yAxisID: "y1",
        borderColor: lineMetric === "mwh" ? "#b45309" : "#dc2626",
        backgroundColor: lineMetric === "mwh" ? "rgba(180, 83, 9, 0.14)" : "rgba(220, 38, 38, 0.12)",
        pointBackgroundColor: lineMetric === "mwh" ? "#b45309" : "#dc2626",
        pointRadius: 4,
        pointHoverRadius: 6,
        borderWidth: 2.5,
        tension: 0.28,
      },
    ],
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
            return lineMetric === "mwh"
              ? ` Consumo: ${val.toLocaleString("es-PE")} MWh`
              : ` Tarifa HP: US$ ${val.toLocaleString("es-PE")}/MWh`;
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
          callback: (value) => (lineMetric === "mwh" ? `${value} MWh` : `$${value}`),
        },
      },
    },
  };

  return (
    <div className="bill-chart-shell">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3>Factura vs. {lineMetric === "mwh" ? "Consumo (MWh)" : "Tarifa Hora Punta"}</h3>
          <span className="muted">Haz clic en un mes para auditar ese período</span>
        </div>
        <div className="unifilar-filter" role="group" aria-label="Indicador superpuesto">
          <button type="button" aria-pressed={lineMetric === "mwh"} onClick={() => setLineMetric("mwh")}>
            Consumo MWh
          </button>
          <button type="button" aria-pressed={lineMetric === "tariff"} onClick={() => setLineMetric("tariff")}>
            Tarifa HP
          </button>
        </div>
      </div>

      <div className="mt-3 h-48 w-full">
        <Chart type="bar" data={chartData} options={options} />
      </div>

      <div className="mt-2 flex flex-wrap gap-1.5" role="group" aria-label="Elegir mes por factura">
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
            {row.label}
          </button>
        ))}
      </div>
    </div>
  );
}

export function SpendCompositionChart({
  areas,
  wastePen,
  coveredPct,
  unmeteredPct,
  onInspect,
}: {
  areas: BusinessAreaCard[];
  wastePen: number;
  coveredPct: number;
  unmeteredPct: number;
  onInspect: (areaId: string) => void;
}) {
  const visible = areas.filter((a) => a.cost_pen > 0 || a.share_pct > 0);
  if (!visible.length) return null;

  const data: ChartData<"doughnut", number[], string> = {
    labels: visible.map((a) => a.name),
    datasets: [
      {
        data: visible.map((a) => Math.round(a.cost_pen)),
        backgroundColor: visible.map((a) => AREA_COLORS[a.area_id] ?? "#64748b"),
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
            return ` ${formatPEN(area.cost_pen)} (${area.share_pct.toFixed(1)}%)`;
          },
        },
      },
    },
  };

  return (
    <section className="composition-card" aria-label="Composición de gasto por área">
      <div className="composition-copy">
        <div className="flex items-center gap-2">
          <h2>Distribución del gasto mensual</h2>
          <InfoTip
            label="Sobre la cobertura de medición"
            text={`Los tableros principales cubren ${coveredPct.toFixed(1)}% del medidor principal. El ${unmeteredPct.toFixed(1)}% restante se reporta con transparencia como sin medición propia.`}
          />
        </div>
        <p>
          Desperdicio recuperable estimado este mes: <strong>{formatPEN(wastePen)}</strong>. Haz clic en un área para inspeccionar sus pisos.
        </p>

        <ul className="composition-legend">
          {visible.map((area) => {
            const color = AREA_COLORS[area.area_id] ?? "#64748b";
            const interactive = area.area_id !== "no_medido";
            return (
              <li key={area.area_id}>
                <button
                  type="button"
                  disabled={!interactive}
                  onClick={() => interactive && onInspect(area.area_id)}
                  className="composition-item"
                >
                  <span className="composition-dot" style={{ backgroundColor: color }} aria-hidden="true" />
                  <span className="composition-name">
                    {area.name}
                    {area.area_id === "no_medido" && (
                      <InfoTip
                        label="Qué significa Sin medición propia"
                        text="Cargas auxiliares o locales sin submedidor conectado al sistema. No se atribuyen a ningún piso para evitar doble conteo."
                      />
                    )}
                  </span>
                  <strong>{area.share_pct.toFixed(1)}%</strong>
                </button>
              </li>
            );
          })}
        </ul>
      </div>

      <div className="composition-donut-wrap">
        <Doughnut data={data} options={options} />
        <div className="composition-center" aria-hidden="true">
          <small>Cobertura</small>
          <strong>{coveredPct.toFixed(0)}%</strong>
        </div>
      </div>
    </section>
  );
}
