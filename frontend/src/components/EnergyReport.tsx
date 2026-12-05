"use client";

import { useState } from "react";
import {
  ArrowDownRight,
  ArrowUpRight,
  Check,
  ChevronDown,
  ChevronUp,
  Download,
  Fan,
  Lightbulb,
  Plug,
  Snowflake,
  TrendingUp,
} from "lucide-react";
import { formatPEN, formatReportMonth, postToggleAction } from "@/lib/api";
import { estimatedSpend, type InfrastructureTarget } from "@/lib/infrastructure";
import type {
  AgentGuide,
  BusinessAreaCard,
  DashboardPayload,
  ForensicBreakdown,
  HourlyPoint,
  SavingsLedgerItem,
} from "@/lib/types";
import { BillVsUsageChart, InProgressSpendChart, SpendCompositionChart } from "./DashboardCharts";
import { InfoTip } from "./InfoTip";

export const number = (value: number, digits = 1) =>
  value.toLocaleString("es-PE", { maximumFractionDigits: digits });

export const areaTitles: Record<string, string> = {
  iluminacion: "Iluminación",
  climatizacion: "Climatización",
  ventilacion: "Ventilación",
  servicios: "Servicios generales",
  no_medido: "Sin medición propia",
};

type AreaMeta = {
  icon: typeof Lightbulb;
  title: string;
  detail: string;
  reviewStep: string;
  effort: string;
  timeframe: string;
  owner: string;
};

const opportunities: Record<string, AreaMeta> = {
  iluminacion: {
    icon: Lightbulb,
    title: "Apagar iluminación de madrugada",
    detail: "Apaga las luces no esenciales del salón al cerrar la tienda.",
    reviewStep:
      "Dejar solo las luces mínimas de vigilancia y apagar el alumbrado comercial al cerrar.",
    effort: "Fácil",
    timeframe: "Se ve en 1 mes",
    owner: "jefe de tienda",
  },
  climatizacion: {
    icon: Snowflake,
    title: "Escalonar el aire acondicionado",
    detail: "Evita que los equipos arranquen juntos en la hora más cara.",
    reviewStep:
      "Programar el encendido por etapas en la franja de mayor tarifa para no subir el cargo del mes.",
    effort: "Media",
    timeframe: "Próximo recibo",
    owner: "mantenimiento",
  },
  ventilacion: {
    icon: Fan,
    title: "Evitar recargos en ventilación",
    detail: "Corrige extractores que trabajan sin pausa y generan cobros extra.",
    reviewStep:
      "Revisar los horarios de los extractores y la compensación eléctrica de esta área.",
    effort: "Media",
    timeframe: "Próximo recibo",
    owner: "mantenimiento",
  },
  servicios: {
    icon: Plug,
    title: "Apagar servicios no esenciales al cierre",
    detail: "Separa los equipos críticos de los que pueden descansar de noche.",
    reviewStep:
      "Validar la rutina de cierre de los equipos de apoyo sin atención al público.",
    effort: "Fácil",
    timeframe: "Se ve en 1 mes",
    owner: "jefe de tienda",
  },
};

function getAreaMeta(item: SavingsLedgerItem): AreaMeta {
  if (item.area_id in opportunities) {
    return opportunities[item.area_id];
  }
  return {
    icon: Plug,
    title: item.title || `Revisar ${item.area_name}`,
    detail: item.event_impact_text || "Oportunidad detectada en este período.",
    reviewStep: "Validar los horarios de uso con operaciones y mantenimiento.",
    effort: "Media",
    timeframe: "Se ve en 1 mes",
    owner: "operaciones",
  };
}

// Geometría del gráfico de madrugada (viewBox 600 x 220)
const NIGHT_CHART = { width: 600, top: 44, bottom: 186 };
const NIGHT_BAND_END_HOUR = 7;
const HOUR_TICKS = [0, 6, 12, 18, 23];

// Silueta referencial (x en px, valor normalizado 0–1) cuando aún no hay histórico horario
const FALLBACK_SHAPE: Array<[number, number]> = [
  [0, 0.41],
  [40, 0.36],
  [100, 0.33],
  [175, 0.38],
  [225, 0.66],
  [285, 0.885],
  [350, 0.934],
  [420, 0.9],
  [485, 0.967],
  [545, 0.74],
  [600, 0.44],
];

function hourToX(hour: number): number {
  return Math.round(
    (Math.min(23, Math.max(0, hour)) / 23) * NIGHT_CHART.width,
  );
}

function buildHourlyPaths(points: HourlyPoint[]): {
  linePath: string;
  areaPath: string;
  isFallback: boolean;
} {
  const { width, top, bottom } = NIGHT_CHART;

  const sorted = [...points]
    .filter((pt) => Number.isFinite(pt.hr) && Number.isFinite(pt.total_kw))
    .sort((a, b) => a.hr - b.hr);

  if (sorted.length < 4) {
    const coords = FALLBACK_SHAPE.map(([x, norm]) => {
      const y = Math.round(bottom - norm * (bottom - top));
      return `${x} ${y}`;
    });
    const fallbackLine = `M${coords.join(" L")}`;
    return {
      linePath: fallbackLine,
      areaPath: `${fallbackLine} L${width} ${bottom} L0 ${bottom} Z`,
      isFallback: true,
    };
  }

  const maxKw = Math.max(1, ...sorted.map((pt) => Math.max(0, pt.total_kw)));
  const coords = sorted.map((pt) => {
    const x = hourToX(pt.hr);
    const y = Math.round(
      bottom - (Math.max(0, pt.total_kw) / maxKw) * (bottom - top),
    );
    return `${x} ${y}`;
  });

  const linePath = `M${coords.join(" L")}`;
  return {
    linePath,
    areaPath: `${linePath} L${width} ${bottom} L0 ${bottom} Z`,
    isFallback: false,
  };
}

export function EnergyReport({
  data,
  onInspect,
  onMonth,
  onApproval,
  usageGuide,
}: {
  data: DashboardPayload;
  onInspect: (area: string, location?: Omit<InfrastructureTarget, "areaId">) => void;
  onMonth: (month: string) => void;
  onApproval: (siteId: string, actionId: string, approved: boolean) => void;
  usageGuide?: AgentGuide;
}) {
  const [saving, setSaving] = useState<string | null>(null);
  const [approvalError, setApprovalError] = useState("");
  const [expandedIds, setExpandedIds] = useState<Record<string, boolean>>({});

  const current = data.current_kpis;
  const months = data.monthly_forensic;
  const currentIndex = months.findIndex((row) => row.ym === current.ym);
  const previous = currentIndex > 0 ? months[currentIndex - 1] : undefined;

  const billChangePct =
    previous && previous.total_bill_pen > 0
      ? 100 * (current.total_bill_pen / previous.total_bill_pen - 1)
      : null;

  // Oportunidades ordenadas de mayor a menor impacto económico
  const available = [...data.savings_ledger]
    .filter((item) => item.monthly_savings_pen > 0)
    .sort((a, b) => b.monthly_savings_pen - a.monthly_savings_pen);

  const areaById = new Map<string, BusinessAreaCard>(
    data.business_areas.map((area) => [area.area_id, area]),
  );

  const recoverableMonthly =
    available.length > 0
      ? available.reduce((sum, item) => sum + item.monthly_savings_pen, 0)
      : Math.max(0, current.desperdicio_total_pen);

  const recoverableAnnual =
    available.length > 0
      ? available.reduce(
          (sum, item) =>
            sum +
            (item.annual_savings_pen > 0
              ? item.annual_savings_pen
              : item.monthly_savings_pen * 12),
          0,
        )
      : recoverableMonthly * 12;

  const recoverablePct =
    current.total_bill_pen > 0
      ? (100 * recoverableMonthly) / current.total_bill_pen
      : 0;

  const approvedItems = available.filter((item) => item.approved);
  const approvedMonthly = approvedItems.reduce(
    (sum, item) => sum + item.monthly_savings_pen,
    0,
  );
  const approvedAnnual = approvedItems.reduce(
    (sum, item) =>
      sum +
      (item.annual_savings_pen > 0
        ? item.annual_savings_pen
        : item.monthly_savings_pen * 12),
    0,
  );
  const planProgressPct =
    recoverableMonthly > 0
      ? Math.min(100, (100 * approvedMonthly) / recoverableMonthly)
      : 0;

  // KPI 3: tarifa externa vs. desperdicio controlable
  const marketEffectPen = current.efecto_mercado_pen;
  const controllableWastePen =
    current.desperdicio_total_pen > 0
      ? current.desperdicio_total_pen
      : recoverableMonthly;
  const positiveMarket = Math.max(0, marketEffectPen);
  const splitDenominator = Math.max(1, positiveMarket + controllableWastePen);
  const marketSplitPct = (100 * positiveMarket) / splitDenominator;
  const wasteSplitPct = (100 * controllableWastePen) / splitDenominator;

  // Anticípate a tu factura (proyección 30 días)
  const projectedBaseline30d =
    data.forecast_30d && data.forecast_30d.projected_30d_pen > 0
      ? data.forecast_30d.projected_30d_pen
      : current.total_bill_pen;

  const projectedFull30d =
    data.forecast_30d && data.forecast_30d.optimized_30d_pen > 0
      ? data.forecast_30d.optimized_30d_pen
      : Math.max(0, projectedBaseline30d - recoverableMonthly);

  const usingActivePlan = approvedMonthly > 0;
  const projectedWithPlan30d = usingActivePlan
    ? Math.max(0, projectedBaseline30d - approvedMonthly)
    : projectedFull30d;

  const projectedDelta30d = Math.max(
    0,
    projectedBaseline30d - projectedWithPlan30d,
  );
  const projectedReductionPct =
    projectedBaseline30d > 0
      ? (100 * projectedDelta30d) / projectedBaseline30d
      : 0;

  // Fila extra: lo que aún falta por recuperar si se suman todas las medidas
  const showFullPlanRow =
    usingActivePlan &&
    approvedItems.length < available.length &&
    projectedFull30d < projectedWithPlan30d;

  const barWidth = (value: number) =>
    projectedBaseline30d > 0
      ? Math.max(8, Math.min(100, (100 * value) / projectedBaseline30d))
      : 100;

  // Perfil horario 00–24h y puertas cerradas (23:00–07:00)
  const nightSharePct = (() => {
    if (
      data.historical_metrics &&
      data.historical_metrics.night_share_pct > 0
    ) {
      return data.historical_metrics.night_share_pct;
    }
    if (data.hourly_profile.length > 0) {
      const totalKw = data.hourly_profile.reduce(
        (sum, pt) => sum + Math.max(0, pt.total_kw),
        0,
      );
      const nightKw = data.hourly_profile
        .filter((pt) => pt.hr >= 23 || pt.hr < 7)
        .reduce((sum, pt) => sum + Math.max(0, pt.total_kw), 0);
      if (totalKw > 0) return (100 * nightKw) / totalKw;
    }
    return null;
  })();

  const closedDoors = data.closed_doors_analysis;
  const nightPen =
    closedDoors && closedDoors.cost_pen > 0
      ? closedDoors.cost_pen
      : current.desperdicio_nocturno_pen;
  const nightUsd =
    closedDoors && closedDoors.cost_usd > 0
      ? closedDoors.cost_usd
      : current.desperdicio_nocturno_usd ??
        (data.exchange_rate > 0 ? nightPen / data.exchange_rate : 0);

  const hourlySvg = buildHourlyPaths(data.hourly_profile);
  const nightBandWidth = hourToX(NIGHT_BAND_END_HOUR);
  const lateNightBandStart = hourToX(22.5);
  const hasNightStats =
    nightSharePct !== null ||
    nightPen > 0 ||
    Boolean(closedDoors?.high_consumption_circuits?.length);
  const peakHp = data.peak_demand_hp;

  const sortedFloors = [...data.floor_comparison].sort(
    (a, b) =>
      b.est_night_pen - a.est_night_pen || b.est_total_pen - a.est_total_pen,
  );
  const highestFloor = sortedFloors[0];
  const measured = Boolean(
    highestFloor && data.telemetry_month === data.selected_month,
  );
  const maxFloorSpend = Math.max(
    1,
    ...sortedFloors.map((floor) =>
      floor.est_night_pen > 0 ? floor.est_night_pen : floor.est_total_pen,
    ),
  );

  // Cobertura de medición: evita mostrar "Cobertura 0%" cuando no hay medidores
  const hasMeters = !data.is_simulated && current.covered_pct >= 1;
  const coveredShown = hasMeters ? current.covered_pct : 0;
  const unmeteredShown = hasMeters ? current.unmetered_pct : 0;
  const showCoverageBar = hasMeters && current.unmetered_pct > 0;

  function toggleExpand(actionId: string) {
    setExpandedIds((prev) => ({ ...prev, [actionId]: !prev[actionId] }));
  }

  async function toggle(item: SavingsLedgerItem) {
    if (saving) return;
    setSaving(item.action_id);
    setApprovalError("");
    onApproval(data.site_id, item.action_id, !item.approved);
    try {
      const result = await postToggleAction({
        site_id: data.site_id,
        action_id: item.action_id,
        approved: !item.approved,
      });
      onApproval(result.site_id, result.action_id, result.approved);
    } catch (cause) {
      onApproval(data.site_id, item.action_id, item.approved);
      setApprovalError(
        cause instanceof Error
          ? cause.message
          : "No se pudo guardar la medida en el plan.",
      );
    } finally {
      setSaving(null);
    }
  }

  if (data.has_invoice === false) {
    const measured = data.historical_metrics;
    const period = data.selected_month;
    const reference = months.reduce<ForensicBreakdown | undefined>((latest, row) => {
      const valid = (row.medidor_kwh > 0 && row.total_bill_pen > 0) || (Number.isFinite(row.kwh_hfp_pen) && row.kwh_hfp_pen > 0);
      return row.ym < period && valid && (!latest || row.ym > latest.ym) ? row : latest;
    }, undefined);
    const referenceRate = reference
      ? (reference.medidor_kwh > 0 && reference.total_bill_pen > 0 ? reference.total_bill_pen / reference.medidor_kwh : reference.kwh_hfp_pen)
      : null;
    const spend = estimatedSpend(referenceRate, measured?.energy_kwh);
    const [yearNum, monthNum] = period.split("-").map(Number);
    const monthDays = Number.isFinite(yearNum) && Number.isFinite(monthNum)
      ? new Date(Date.UTC(yearNum, monthNum, 0)).getUTCDate() : 30;
    const coveredHours = measured?.covered_hours ?? (measured?.measured_minutes ? measured.measured_minutes / 60 : null);
    const hourlySpend = spend !== null && coveredHours && coveredHours > 0 ? spend / coveredHours : null;
    const projectedSpend = hourlySpend !== null ? hourlySpend * monthDays * 24 : null;
    return (
      <>
        <section className="exec-kpis" aria-label="Resumen económico del mes en proceso">
          <article className="kpi-card kpi-card--hero">
            <p className="kpi-label">Gasto acumulado estimado</p>
            <strong className={spend === null ? "kpi-empty" : "kpi-value"}>
              {spend !== null ? formatPEN(spend) : measured ? "Sin tarifa de referencia" : "Pendiente del primer corte"}
            </strong>
            {spend !== null && reference && <p className="kpi-sub">
              Hasta el último corte · Tarifa de referencia de {formatReportMonth(reference.ym, reference.label)}
            </p>}
          </article>
          <article className="kpi-card">
            <p className="kpi-label">Proyección mensual</p>
            <strong className={projectedSpend === null ? "kpi-empty" : "kpi-value"}>
              {projectedSpend !== null ? formatPEN(projectedSpend) : "Pendiente de lecturas"}
            </strong>
            <p className="kpi-sub">
              {hourlySpend !== null ? `${formatPEN(hourlySpend)}/h promedio en el período` : "Se calcula con los cortes medidos."}
            </p>
          </article>
          <article className="kpi-card" data-tour="agent-bill">
            <p className="kpi-label">Factura del mes</p>
            <strong className="kpi-empty">Recibo pendiente</strong>
            <p className="kpi-sub">Aún no se carga el recibo del período.</p>
          </article>
          <article className="kpi-card" data-tour="agent-reactive">
            <p className="kpi-label">Cargo por reactiva</p>
            <strong className="kpi-empty">Por confirmar</strong>
            <p className="kpi-sub">Se confirma con el recibo del mes.</p>
          </article>
        </section>
        <section className="exec-panel agent-evidence" data-tour="bill-panel" aria-label="Historial de gasto">
          <InProgressSpendChart months={months} selectedYm={period} estimatedPen={spend} onSelectMonth={onMonth}/>
        </section>
      </>
    );
  }

  return (
    <>
      {/* 1. CUATRO KPIs EJECUTIVOS: lo que importa en soles, de un vistazo */}
      <section className="exec-kpis" aria-label="Resumen económico del mes">
        <article className="kpi-card kpi-card--hero">
          <div className="kpi-head">
            <span className="kpi-label-group">
              <span className="kpi-label">Ahorro recuperable</span>
              <InfoTip
                label="Cómo se estima el ahorro recuperable"
                text="Lo que dejarías de pagar si aplicas las medidas de abajo: horarios de luces, aire acondicionado, ventilación y equipos al cierre."
              />
            </span>
            {recoverablePct > 0 && (
              <span className="kpi-delta is-hero">
                {number(recoverablePct)} % del recibo
              </span>
            )}
          </div>
          <strong className="kpi-value">
            {formatPEN(recoverableAnnual)}
            <small>/año</small>
          </strong>
          <p className="kpi-sub">
            <strong>{formatPEN(recoverableMonthly)}/mes</strong> en{" "}
            {available.length}{" "}
            {available.length === 1 ? "oportunidad" : "oportunidades"}
          </p>
        </article>

        <article className="kpi-card" data-tour="agent-bill">
          <div className="kpi-head">
            <span className="kpi-label-group">
              <span className="kpi-label">
                {data.is_simulated ? "Factura proyectada" : "Factura del mes"}
              </span>
              <InfoTip
                label="Cómo leer Factura del mes"
                text="Total del recibo actual, convertido a soles, frente al mes anterior."
              />
            </span>
            {billChangePct !== null && (
              <span
                className={`kpi-delta ${billChangePct > 0 ? "is-up" : "is-down"}`}
              >
                {billChangePct > 0 ? (
                  <ArrowUpRight size={14} aria-hidden="true" />
                ) : (
                  <ArrowDownRight size={14} aria-hidden="true" />
                )}
                {billChangePct > 0 ? "+" : ""}
                {number(billChangePct)} %
              </span>
            )}
          </div>
          <strong className="kpi-value">{formatPEN(current.total_bill_pen)}</strong>
          <p className="kpi-sub">
            {previous
              ? `vs. ${formatReportMonth(previous.ym, previous.label)} (${formatPEN(previous.total_bill_pen)})`
              : "Período seleccionado"}
          </p>
          <details className="kpi-conversion no-print">
            <summary>Tipo de cambio</summary>
            <p>S/ {number(data.exchange_rate, 4)} por US$ 1.</p>
          </details>
        </article>

        <article className="kpi-card">
          <div className="kpi-head">
            <span className="kpi-label-group">
              <span className="kpi-label">Tarifa vs. desperdicio</span>
              <InfoTip
                label="Tarifa externa vs. desperdicio"
                text="La tarifa la fija el mercado eléctrico y no depende de ti. El desperdicio sale de horarios y equipos de tu tienda, y sí puedes corregirlo."
              />
            </span>
          </div>
          <div className="kpi-split-values">
            <div>
              <small>Alza de tarifa</small>
              <strong>
                {marketEffectPen > 0
                  ? `+${formatPEN(marketEffectPen)}`
                  : formatPEN(Math.max(0, marketEffectPen))}
              </strong>
              <em>no depende de ti</em>
            </div>
            <div>
              <small>Desperdicio</small>
              <strong className="text-waste">
                {formatPEN(controllableWastePen)}
              </strong>
              <em>sí lo corriges</em>
            </div>
          </div>
          <div className="kpi-split-bar" aria-hidden="true">
            <span
              className="split-market"
              style={{ width: `${marketSplitPct}%` }}
            />
            <span
              className="split-waste"
              style={{ width: `${wasteSplitPct}%` }}
            />
          </div>
        </article>

        <article className="kpi-card">
          <div className="kpi-head">
            <span className="kpi-label-group">
              <span className="kpi-label">Tu plan Zeia</span>
              <InfoTip
                label="Cómo funciona tu plan Zeia"
                text="Suma al instante las medidas que incluyes abajo y actualiza tu cierre proyectado a 30 días."
              />
            </span>
            <span className="kpi-delta is-good">
              {approvedItems.length}/{available.length}
            </span>
          </div>
          <strong className="kpi-value kpi-value--green">
            {formatPEN(approvedMonthly)}
            <small>/mes</small>
          </strong>
          <p className="kpi-sub">
            {approvedMonthly > 0
              ? `${formatPEN(approvedAnnual)}/año en curso`
              : "Incluye medidas abajo para empezar"}
          </p>
          <div
            className="plan-progress"
            role="img"
            aria-label={`Avance del plan: ${number(planProgressPct, 0)} por ciento`}
          >
            <span style={{ width: `${planProgressPct}%` }} />
          </div>
        </article>
      </section>

      {/* 2. FACTURA VS CONSUMO/TARIFA (+30 %) Y ANTICÍPATE A TU FACTURA */}
      <section
        className="report-grid"
        aria-label="Historial de facturación y proyección de cierre"
        data-tour="bill-panel"
      >
        <div className="exec-panel">
          <BillVsUsageChart
            months={months}
            selectedYm={current.ym}
            onSelectMonth={onMonth}
            circuitAnomalies={data.circuit_anomalies_30pct}
            usageGuide={usageGuide}
          />
        </div>

        <div className="exec-panel forecast-card">
          <div className="panel-header">
            <div className="panel-title-row">
              <h2>Anticípate a tu factura</h2>
              <InfoTip
                label="Cómo se proyecta el cierre"
                text="Cierre estimado a 30 días: tu tendencia actual comparada con lo que pagarías aplicando tu plan Zeia."
              />
            </div>
            <span className="forecast-tag">
              <TrendingUp size={14} aria-hidden="true" />
              30 días
            </span>
          </div>

          <div className="forecast-compare">
            <div className="forecast-row">
              <div className="forecast-row-head">
                <span>Sin cambios</span>
                <strong>{formatPEN(projectedBaseline30d)}</strong>
              </div>
              <div className="forecast-bar-track">
                <span
                  className="forecast-bar-baseline"
                  style={{ width: "100%" }}
                />
              </div>
            </div>

            <div className="forecast-row">
              <div className="forecast-row-head">
                <span>
                  {usingActivePlan
                    ? `Con tu plan (${approvedItems.length} ${approvedItems.length === 1 ? "medida" : "medidas"})`
                    : "Con todas las medidas"}
                </span>
                <strong className="text-green">
                  {formatPEN(projectedWithPlan30d)}
                </strong>
              </div>
              <div className="forecast-bar-track">
                <span
                  className="forecast-bar-optimized"
                  style={{ width: `${barWidth(projectedWithPlan30d)}%` }}
                />
              </div>
            </div>

            {showFullPlanRow && (
              <div className="forecast-row forecast-row--potential">
                <div className="forecast-row-head">
                  <span>Con las {available.length} medidas</span>
                  <strong>{formatPEN(projectedFull30d)}</strong>
                </div>
                <div className="forecast-bar-track">
                  <span
                    className="forecast-bar-potential"
                    style={{ width: `${barWidth(projectedFull30d)}%` }}
                  />
                </div>
              </div>
            )}
          </div>

          <div className="forecast-callout">
            <small>
              {usingActivePlan
                ? "Ahorro proyectado a 30 días"
                : "Potencial en los próximos 30 días"}
            </small>
            <strong>
              {formatPEN(projectedDelta30d)}
              {projectedReductionPct > 0 && (
                <span> ({number(projectedReductionPct)} % menos)</span>
              )}
            </strong>
          </div>
        </div>
      </section>

      {/* 3. DÓNDE SE VA EL GASTO Y CONSUMO CON LA TIENDA CERRADA */}
      <section
        className="patterns-grid"
        aria-label="Distribución del gasto y consumo con la tienda cerrada"
      >
        <div className="composition-stack">
          <SpendCompositionChart
            areas={data.business_areas}
            wastePen={recoverableMonthly}
            coveredPct={coveredShown}
            unmeteredPct={unmeteredShown}
            totalBillPen={current.total_bill_pen}
            isProjected={!hasMeters}
            onInspect={onInspect}
          />
          {current.reactive_billed_pen != null && <p className="chart-footnote" data-tour="agent-reactive">
            Exceso de reactiva facturado · {number(current.reactive_billed_kvarh ?? 0)} kVArh · <strong>{formatPEN(current.reactive_billed_pen)}</strong> con IGV
          </p>}

          <aside
            className="coverage-strip"
            aria-label="Por qué el detalle por áreas no es el 100 % medido"
          >
            <div className="coverage-strip-text">
              {showCoverageBar ? (
                <p>
                  Medido por áreas: <strong>{number(coveredShown)} %</strong>
                  <span aria-hidden="true"> · </span>
                  Otras cargas y pérdidas de transformación:{" "}
                  <strong>{number(unmeteredShown)} %</strong>
                </p>
              ) : (
                <p>
                  <strong>Otras cargas</strong> reúne equipos sin medidor
                  propio y pérdidas de transformación.
                </p>
              )}
              <InfoTip
                label="Por qué una parte del gasto no se asigna a un área"
                text={`El recibo mide la energía a la entrada, antes de los transformadores, y tus medidores están después. La diferencia${unmeteredShown > 0 ? ` (cerca del ${number(unmeteredShown, 0)} %)` : ""} son pérdidas de transformación y cargas sin medidor propio. Se paga igual en tu recibo, por eso se muestra completa.`}
              />
            </div>
            {showCoverageBar && (
              <div className="coverage-strip-bar" aria-hidden="true">
                <span
                  className="coverage-measured"
                  style={{ width: `${coveredShown}%` }}
                />
                <span
                  className="coverage-gap"
                  style={{ width: `${unmeteredShown}%` }}
                />
              </div>
            )}
          </aside>
        </div>

        <div className="exec-panel night-panel" data-tour="agent-night">
          <div className="panel-header">
            <div>
              <div className="panel-title-row">
                <h2>Tu tienda sigue gastando cerrada</h2>
                <InfoTip
                  label="Consumo con puertas cerradas (23:00 a 07:00)"
                  text="Consumo por hora del día. La franja rosada marca el horario de cierre (23:00 a 07:00), identificando si Iluminación o Aire Acondicionado siguen consumiendo alto y cuánto dinero en S/ y US$ se quema."
                />
              </div>
              <p>Puertas cerradas, de 23:00 a 07:00 (11:00 p. m. a 7:00 a. m.).</p>
            </div>
          </div>

          {hasNightStats ? (
            <div className="night-stats">
              <div>
                <small>De tu energía</small>
                <strong>
                  {nightSharePct !== null
                    ? `${number(nightSharePct, 1)} %`
                    : "—"}
                </strong>
              </div>
              <div>
                <small>Quemado cerrada (23:00–07:00)</small>
                <strong className="text-waste">
                  {nightPen > 0 ? formatPEN(nightPen) : "—"}
                </strong>
                {nightUsd > 0 && (
                  <small>US$ {number(nightUsd, 2)} / mes</small>
                )}
              </div>
            </div>
          ) : (
            <p className="panel-footnote">
              Sube el histórico horario para medir el gasto de 23:00 a 07:00.
            </p>
          )}

          {closedDoors && (closedDoors.high_consumption_circuits.length > 0 || data.historical_metrics) && (
            <div className="mt-1 space-y-1 text-xs text-[#52675d]">
              {closedDoors.high_consumption_circuits.length > 0 ? (
                <>
                  <p className="font-semibold text-[#8a3f19]">
                    Consumo alto de madrugada:{" "}
                    {[
                      closedDoors.lighting_high_night ? "Iluminación" : null,
                      closedDoors.hvac_high_night ? "Aire Acondicionado" : null,
                    ]
                      .filter(Boolean)
                      .join(" y ")}
                  </p>
                  <ul className="space-y-0.5">
                    {closedDoors.high_consumption_circuits.slice(0, 3).map((c) => (
                      <li key={c.circuit_id}>
                        • {c.friendly_name} ({c.area_label}):{" "}
                        <strong>{number(c.night_avg_kw, 1)} kW</strong> ·{" "}
                        {formatPEN(c.est_night_pen)} (US$ {number(c.est_night_usd, 2)})
                      </li>
                    ))}
                  </ul>
                </>
              ) : (
                <p>
                  Iluminación y Aire Acondicionado dentro de rango mínimo entre 23:00 y 07:00.
                </p>
              )}
            </div>
          )}

          <div className="night-chart-box">
            <svg
              viewBox="0 0 600 220"
              className="night-chart-svg"
              role="img"
              aria-label="Consumo por hora del día con la franja de puertas cerradas de 23h a 07h resaltada"
            >
              <rect
                x="0"
                y="0"
                width={nightBandWidth}
                height={NIGHT_CHART.bottom}
                rx="6"
                fill="#f6dccd"
              />
              <rect
                x={lateNightBandStart}
                y="0"
                width={NIGHT_CHART.width - lateNightBandStart}
                height={NIGHT_CHART.bottom}
                rx="4"
                fill="#f6dccd"
              />
              <path d={hourlySvg.areaPath} fill="#a9cbb5" fillOpacity="0.88" />
              <path
                d={hourlySvg.linePath}
                fill="none"
                stroke="#185640"
                strokeWidth="2.8"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
              <text
                x="10"
                y="22"
                fontSize="12"
                fontWeight="700"
                fill="#8a3f19"
              >
                Tienda cerrada, aún consume
              </text>
              <line
                x1="0"
                y1={NIGHT_CHART.bottom}
                x2="600"
                y2={NIGHT_CHART.bottom}
                stroke="#d6ded5"
                strokeWidth="1"
              />
              <g fontSize="11.5" fill="#52675d">
                {HOUR_TICKS.map((hour, idx) => (
                  <text
                    key={hour}
                    x={hourToX(hour)}
                    y="208"
                    textAnchor={
                      idx === 0
                        ? "start"
                        : idx === HOUR_TICKS.length - 1
                          ? "end"
                          : "middle"
                    }
                  >
                    {String(hour).padStart(2, "0")}h
                  </text>
                ))}
              </g>
            </svg>
            {hourlySvg.isFallback && (
              <small className="night-chart-caption">
                Curva referencial · sube el histórico CSV para ver tu perfil
                medido.
              </small>
            )}
          </div>

          {sortedFloors.length > 0 && (
            <div className="floors-compact">
              <div className="floors-compact-head">
                <strong>Pisos con mayor gasto nocturno</strong>
                {highestFloor && (
                  <span>
                    Lidera {highestFloor.floor_label} (
                    {formatPEN(highestFloor.est_night_pen)}/mes)
                  </span>
                )}
              </div>
              <ul className="floor-bars">
                {sortedFloors.slice(0, 4).map((floor) => {
                  const spend =
                    floor.est_night_pen > 0
                      ? floor.est_night_pen
                      : floor.est_total_pen;
                  const widthPct = Math.max(6, (100 * spend) / maxFloorSpend);
                  const isTop = highestFloor?.circuit_id === floor.circuit_id;
                  return (
                    <li
                      key={floor.circuit_id}
                      className={isTop ? "is-top" : undefined}
                    >
                      <div className="floor-bar-label">
                        <span>
                          <strong>{floor.floor_label}</strong>
                        </span>
                        <strong>{formatPEN(spend)}</strong>
                      </div>
                      <div className="floor-bar-track">
                        <span style={{ width: `${widthPct}%` }} />
                      </div>
                    </li>
                  );
                })}
              </ul>
            </div>
          )}
        </div>
      </section>

      {peakHp && (peakHp.peak_kw > 0 || peakHp.devices.length > 0) && (
        <section
          className="exec-panel reconcile-panel"
          aria-label="Picos de potencia en Hora Punta de 18:00 a 23:00"
          data-tour="agent-peak"
        >
          <div className="panel-header">
            <div>
              <div className="panel-title-row">
                <h2>Pico de potencia en Hora Punta (18:00 a 23:00)</h2>
                <InfoTip
                  label="Cómo impacta el pico en Hora Punta"
                  text={peakHp.impact_explanation}
                />
              </div>
              <p>
                {peakHp.peak_timestamp
                  ? `Pico máximo simultáneo registrado el ${peakHp.peak_timestamp}.`
                  : "Franja de 6:00 p. m. a 11:00 p. m. que define el cargo de potencia del recibo."}
              </p>
            </div>
            <span className="threshold-pill is-warn">
              Infla hasta 5x el costo de potencia
            </span>
          </div>

          <dl className="reconcile-grid">
            <div>
              <dt>Pico máximo simultáneo (kW)</dt>
              <dd>{peakHp.peak_kw > 0 ? `${number(peakHp.peak_kw, 1)} kW` : "—"}</dd>
            </div>
            <div>
              <dt>Impacto recuperable en potencia</dt>
              <dd className="text-waste">
                {formatPEN(peakHp.recoverable_peak_pen)}/mes
                <small className="block font-normal">
                  US$ {number(peakHp.recoverable_peak_usd, 2)} ·{" "}
                  {number(peakHp.recoverable_peak_kw, 1)} kW escalonables
                </small>
              </dd>
            </div>
            <div>
              <dt>Cargo estimado por pico HP</dt>
              <dd>
                {peakHp.est_peak_billing_pen > 0
                  ? formatPEN(peakHp.est_peak_billing_pen)
                  : "—"}
                {peakHp.est_peak_billing_usd > 0 && (
                  <small className="block font-normal">
                    US$ {number(peakHp.est_peak_billing_usd, 2)} al mes
                  </small>
                )}
              </dd>
            </div>
          </dl>

          {peakHp.devices.length > 0 ? (
            <div>
              <small className="block font-semibold text-[#1c342c]">
                Dispositivos responsables del pico simultáneo:
              </small>
              <div className="opp-pills mt-1.5">
                {peakHp.devices.slice(0, 6).map((dev) => (
                  <span key={dev.circuit_id} className="opp-pill">
                    {dev.friendly_name} ({dev.circuit_code}):{" "}
                    <strong className="ml-1">
                      {number(dev.kw, 1)} kW ({number(dev.share_pct, 1)} %)
                    </strong>
                  </span>
                ))}
              </div>
            </div>
          ) : (
            <p className="panel-footnote">{peakHp.impact_explanation}</p>
          )}
        </section>
      )}

      {/* 4. QUÉ HACER PRIMERO: oportunidades ordenadas por soles */}
      <section
        className="opportunities opportunities--exec"
        aria-label="Oportunidades de ahorro accionables"
        data-tour="opportunities"
      >
        <div className="section-intro section-intro--exec">
          <div>
            <h2>Qué hacer primero</h2>
            <p>De mayor a menor ahorro mensual en soles.</p>
          </div>
          <button
            type="button"
            className="print-button no-print"
            onClick={() => window.print()}
          >
            <Download size={16} aria-hidden="true" />
            Descargar informe ejecutivo
          </button>
        </div>

        {approvalError && (
          <p role="alert" className="status-note">
            {approvalError}
          </p>
        )}

        <div className="opp-list">
          {available.map((item, idx) => {
            const action = getAreaMeta(item);
            const Icon = action.icon;
            const areaCard = areaById.get(item.area_id);
            const mapFloor = item.area_id === "iluminacion" && measured ? highestFloor : undefined;
            const isExpanded = Boolean(expandedIds[item.action_id]);
            const annualSavings =
              item.annual_savings_pen > 0
                ? item.annual_savings_pen
                : item.monthly_savings_pen * 12;

            const summaryLine =
              mapFloor
                ? `${mapFloor.floor_label} concentra ${formatPEN(mapFloor.est_night_pen)}/mes de madrugada.`
                : action.detail;

            const detectedPattern =
              areaCard?.plain_diagnosis ||
              item.event_impact_text ||
              summaryLine;
            const reviewAction = areaCard?.plain_strategy || action.reviewStep;

            const billSharePct =
              current.total_bill_pen > 0
                ? (100 * item.monthly_savings_pen) / current.total_bill_pen
                : 0;
            const savingsSharePct =
              recoverableMonthly > 0
                ? (100 * item.monthly_savings_pen) / recoverableMonthly
                : 0;

            return (
              <article
                className={`opp-card ${item.approved ? "is-in-plan" : ""}`}
                key={item.action_id}
              >
                <div className="opp-main">
                  <span className="area-icon">
                    <Icon size={20} aria-hidden="true" />
                  </span>

                  <div className="action-text">
                    <strong>
                      {idx + 1}. {action.title}
                    </strong>
                    <span>{summaryLine}</span>
                    <div className="opp-pills">
                      <span className="opp-pill">{action.effort}</span>
                      <span className="opp-pill">{action.timeframe}</span>
                      <span className="opp-pill">Lo hace: {action.owner}</span>
                    </div>
                  </div>

                  <div className="op-amount">
                    <strong>{formatPEN(item.monthly_savings_pen)}</strong>
                    <small>al mes · {formatPEN(annualSavings)}/año</small>
                  </div>

                  <div className="op-controls no-print">
                    <button
                      type="button"
                      className="opp-expand-btn"
                      aria-expanded={isExpanded}
                      onClick={() => toggleExpand(item.action_id)}
                    >
                      Ver patrón y por qué
                      {isExpanded ? (
                        <ChevronUp size={15} aria-hidden="true" />
                      ) : (
                        <ChevronDown size={15} aria-hidden="true" />
                      )}
                    </button>

                    {item.area_id !== "no_medido" && (mapFloor || areaCard) ? <button
                      className="op-arrow"
                      type="button"
                      onClick={() => onInspect(item.area_id, mapFloor && {
                        circuitId: mapFloor.circuit_id,
                        floorLabel: mapFloor.floor_label,
                      })}
                    >
                      Ver en mapa <ArrowUpRight size={15} aria-hidden="true" />
                    </button> : <small>Ubicación pendiente</small>}

                    <button
                      className="approval-button"
                      type="button"
                      aria-pressed={item.approved}
                      aria-label={`${item.approved ? "En plan de ahorro" : "Incluir en plan"} · ${item.area_name}`}
                      disabled={saving !== null}
                      onClick={() => void toggle(item)}
                    >
                      {item.approved ? (
                        <span className="approval-check">
                          <Check size={14} aria-hidden="true" /> En plan de
                          ahorro
                        </span>
                      ) : (
                        "Incluir en plan"
                      )}
                    </button>
                  </div>
                </div>

                {isExpanded && (
                  <div className="opp-details">
                    <div>
                      <small>Qué detectamos</small>
                      <p>{detectedPattern}</p>
                    </div>
                    <div>
                      <small>Qué hacer</small>
                      <p>{reviewAction}</p>
                    </div>
                    <div>
                      <small>Qué pesa</small>
                      <p>
                        {billSharePct > 0 ? (
                          <>
                            <strong>{number(billSharePct)} %</strong> de tu
                            recibo y {number(savingsSharePct, 0)} % de tu
                            ahorro recuperable.
                          </>
                        ) : (
                          <>
                            {number(savingsSharePct, 0)} % de tu ahorro
                            recuperable.
                          </>
                        )}
                      </p>
                    </div>
                  </div>
                )}
              </article>
            );
          })}

          {!available.length && (
            <p className="panel-footnote">
              Este período todavía no tiene oportunidades cuantificadas.
            </p>
          )}
        </div>
      </section>
    </>
  );
}
