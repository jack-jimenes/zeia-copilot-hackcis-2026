"use client";

import { useRef, useState } from "react";
import { Activity, ArrowDownRight, ArrowRight, ArrowUpRight, CalendarRange, ChartNoAxesCombined, Lightbulb, Printer, ReceiptText, X, Zap } from "lucide-react";
import type { ChartOptions } from "chart.js";
import { Bar } from "react-chartjs-2";
import { formatPEN, formatReportMonth, postToggleAction } from "@/lib/api";
import type { DashboardPayload, MeterForecast, MonthProgress, SavingsLedgerItem } from "@/lib/types";
import type { InfrastructureTarget } from "@/lib/infrastructure";
import { AnomalyPanel } from "./AnomalyPanel";
import { BillBreakdownPanel } from "./BillBreakdown";
import { InfoTip } from "./InfoTip";
import "./DashboardCharts";

export const number = (value: number, digits = 1) => value.toLocaleString("es-PE", { maximumFractionDigits: digits });
export const areaTitles: Record<string, string> = {
  iluminacion: "Iluminación", climatizacion: "Climatización", ventilacion: "Ventilación",
  servicios: "Servicios generales", no_medido: "Sin medición propia",
};

const money = (value: number) => "S/ " + value.toLocaleString("es-PE", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const wholeMoney = (value: number) => "S/ " + value.toLocaleString("es-PE", { maximumFractionDigits: 0 });
const direction = (value: number) => value < 0 ? "menos" : "más";
const difference = (value: number) => value === 0 ? "Sin cambio" : money(Math.abs(value)) + " " + direction(value);
const signedMoney = (value: number) => (value < 0 ? "−" : value > 0 ? "+" : "") + money(Math.abs(value));
const energy = (value: number) => number(value, 0) + " kWh";
const horizontalBars: ChartOptions<"bar"> = {
  indexAxis: "y",
  responsive: true,
  maintainAspectRatio: false,
  animation: false,
  scales: {
    x: { border: { display: false }, ticks: { display: false }, grid: { color: ({ tick }) => tick.value === 0 ? "#aebfb6" : "transparent" } },
    y: { border: { display: false }, ticks: { display: false }, grid: { display: false } },
  },
  plugins: { legend: { display: false } },
};
const titleByAction: Record<string, string> = {
  ACT_NOCTURNO_PISOS: "Revisar qué luces quedan encendidas de noche",
  ACT_NOCTURNO_CLIMA: "Revisar el horario del aire acondicionado",
  ACT_SERVICIOS_BASE: "Revisar qué equipos siguen activos de noche",
  ACT_PEAK_CHILLERS: "Escalonar el encendido de equipos",
  ACT_REACTIVA_VENT: "Pedir a mantenimiento que revise el recargo por energía reactiva",
};

const monthNames = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"];
const monthName = (ym: string) => monthNames[Number(ym.slice(5, 7)) - 1] ?? ym;
// Espacio sin salto antes de «%» para que la cifra y el signo no queden en líneas distintas.
const NO_BREAK_SPACE = String.fromCharCode(160);
const percent = (value: number) => number(Math.abs(value), 1) + NO_BREAK_SPACE + "%";
const signedPct = (value: number) => (value < 0 ? "−" : value > 0 ? "+" : "") + percent(value);

function joinNames(items: string[]) {
  return items.length > 1 ? items.slice(0, -1).join(", ") + " y " + items[items.length - 1] : items[0] ?? "";
}

/** Mes sin recibo: lo medido frente a días equivalentes del mes anterior, con la tarifa vigente. */
function ProgressChange({ progress }: { progress: MonthProgress }) {
  const first = Number(progress.first_day.slice(8, 10));
  const last = Number(progress.last_day.slice(8, 10));
  const month = monthName(progress.month);
  const previous = monthName(progress.previous_month);
  const period = last - first + 1 === progress.days
    ? `Del ${first} al ${last} de ${month}`
    : `En ${progress.days} días completos entre el ${first} y el ${last} de ${month}`;
  const pct = progress.delta_pct;
  const comparison = pct == null || Math.abs(pct) < 0.05 ? "lo mismo" : `${percent(pct)} ${direction(progress.delta_kwh)}`;
  const factors = progress.hp_delta_pen != null && progress.hfp_delta_pen != null ? [
    { name: "Hora punta (18:00 a 23:00)", amount: progress.hp_delta_pen },
    { name: "Fuera de hora punta", amount: progress.hfp_delta_pen },
  ] : [];
  const night = progress.night_delta_pct;
  return <>
    <p>{period}, la sede consumió {energy(progress.kwh)}: {comparison} que en los mismos días de la semana de {previous}.</p>
    {factors.length ? <div className="brief-factor-chart">
      <dl className="brief-factors" aria-label="Efecto del consumo en el gasto">
        {factors.map(factor => <div key={factor.name}><dt>{factor.name}</dt><dd>{signedMoney(factor.amount)}</dd></div>)}
      </dl>
      <div className="brief-factor-canvas" aria-hidden="true"><Bar data={{ labels: factors.map(factor => factor.name),
        datasets: [{ data: factors.map(factor => factor.amount), backgroundColor: factors.map(factor => factor.amount < 0 ? "#287457" : "#b96a32"),
          borderRadius: 5, borderSkipped: false, maxBarThickness: 18 }] }}
        options={{ ...horizontalBars, plugins: { ...horizontalBars.plugins, tooltip: {
          callbacks: { label: ({ parsed }) => signedMoney(parsed.x ?? 0) },
        } } }}/></div>
    </div> : <p>Falta un recibo con tarifa para expresar la diferencia en soles.</p>}
    {progress.delta_pen != null && progress.tariff_source_ym && <p className="brief-muted">
      Efecto en energía hasta el día {last}: {signedMoney(progress.delta_pen)}, con los precios del recibo de {formatReportMonth(progress.tariff_source_ym)}.
    </p>}
    <p className="brief-check" data-tour="agent-night">
      {night != null && Math.abs(night) >= 1 && `De noche (23:00 a 07:00) el consumo ${night < 0 ? "bajó" : "subió"} ${percent(night)}. `}
      {progress.circuits.length > 0 && `Cambiaron más: ${joinNames(progress.circuits.map(item => `${item.friendly_name} (${signedPct(item.delta_pct)})`))}. `}
      Queda por confirmar si cambiaron los turnos, la actividad o los equipos.
    </p>
    <details><summary>Ver cómo se calculó</summary>
      <p className="brief-muted">Cada día medido se compara con el promedio del mismo día de la semana en {previous}. Solo cuentan los días con las 96 lecturas de 15 minutos.</p>
      {factors.length > 0 && <p className="brief-muted">Los soles aplican los precios del recibo vigente a la diferencia de kWh de cada horario. La potencia, la reactiva y el efecto del precio se separan cuando llegue el recibo.</p>}
      {progress.circuits.map(item => <p key={item.circuit_id} className="brief-muted">{item.friendly_name}: {number(item.kwh_day, 1)} kWh/día frente a {number(item.previous_kwh_day, 1)} kWh/día en {previous}.</p>)}
    </details>
  </>;
}

function Forecast({ forecast }: { forecast: MeterForecast }) {
  return <div>
    <p className="brief-muted">{formatReportMonth(forecast.month)} · Datos hasta {formatReportMonth(forecast.through_month)}</p>
    <div className={forecast.complete ? "brief-factor-chart" : undefined}>
    <dl className="brief-forecast">
      <div><dt>Consumo previsto</dt><dd>{number(forecast.expected_kwh, 2)} kWh</dd></div>
      <div><dt>{forecast.complete ? "Medido al cierre" : "Medido hasta el corte"}</dt>
        <dd>{forecast.observed_kwh == null ? "Pendiente" : `${number(forecast.observed_kwh, 2)} kWh`}</dd></div>
    </dl>
    {forecast.complete && forecast.observed_kwh != null && <div className="brief-forecast-chart" aria-hidden="true">
      <Bar data={{ labels: ["Previsto", "Medido"], datasets: [{ data: [forecast.expected_kwh, forecast.observed_kwh],
        backgroundColor: ["#8eb6a4", "#185640"], borderRadius: 4, borderSkipped: false, maxBarThickness: 10 }] }}
        options={{ ...horizontalBars, plugins: { ...horizontalBars.plugins, tooltip: {
          callbacks: { label: ({ parsed }) => `${number(parsed.x ?? 0, 2)} kWh` },
        } } }}/>
    </div>}
    </div>
    {forecast.diff_kwh != null ? <p>{forecast.diff_kwh === 0 ? "El consumo coincidió con la previsión."
      : `${number(Math.abs(forecast.diff_kwh), 2)} kWh ${direction(forecast.diff_kwh)} de lo previsto.`}</p>
      : forecast.days_observed > 0 && <p className="brief-muted">Hay lecturas de {forecast.days_observed} días. El contraste final se calcula al completar el mes.</p>}
  </div>;
}

export function AnnualEnergyReport({ year, data, onMonth }: {
  year: string;
  data: DashboardPayload;
  onMonth: (month: string) => void;
}) {
  const receipts = data.monthly_forensic.filter(row => !row.estimated && row.ym.startsWith(year + "-"));
  const amounts = new Map(receipts.map(row => [row.ym, row.total_bill_pen]));
  const months = Array.from({ length: 12 }, (_, index) => year + "-" + String(index + 1).padStart(2, "0"));
  const total = receipts.reduce((sum, row) => sum + row.total_bill_pen, 0);
  const withConsumption = receipts.filter(row => row.medidor_kwh > 0);
  const consumption = withConsumption.reduce((sum, row) => sum + row.medidor_kwh, 0);
  const increase = data.annual_findings?.bill_increases[year];
  const event = data.anomaly_report?.annual_highlights?.[year];
  const september = data.annual_findings?.september_forecasts[year];
  const driver = increase ? [
    { name: "El precio de la energía", amount: increase.energy_price_pen ?? 0 },
    { name: "El consumo por horario", amount: increase.energy_volume_pen ?? 0 },
    { name: "Los demás cargos", amount: increase.other_pen ?? 0 },
  ].filter(factor => factor.amount > 0).sort((a, b) => b.amount - a.amount)[0] : undefined;

  return <div className="manager-brief">
    <section className="brief-spend-card" aria-labelledby="annual-spend" data-tour="bill-panel">
      <h2 id="annual-spend"><ReceiptText size={19} aria-hidden="true"/> Consolidado {year}</h2>
      {receipts.length ? <>
        <p className="brief-period">Gasto facturado</p>
        <div className="brief-balance">{money(total)}</div>
        <p className="brief-change">{receipts.length} de 12 meses con recibo.</p>
        {!!withConsumption.length && <p className="brief-muted">
          {energy(consumption)} facturados{withConsumption.length < receipts.length && ` en ${withConsumption.length} meses con consumo disponible`}.
        </p>}
      </> : <p>Aún no hay recibos para este año.</p>}
    </section>
    {!!receipts.length && <section aria-labelledby="annual-trend">
      <h2 id="annual-trend"><ChartNoAxesCombined size={19} aria-hidden="true"/> Gasto por mes
        <InfoTip label="Qué significan los espacios sin barra" text="El gráfico usa los recibos registrados. Los meses sin recibo quedan en blanco."/>
      </h2>
      <div className="brief-annual-chart" aria-hidden="true">
        <Bar data={{
          labels: months.map(month => formatReportMonth(month).split(" ")[0]),
          datasets: [{ data: months.map(month => amounts.get(month) ?? null), backgroundColor: "#287457", borderRadius: 4 }],
        }} options={{
          responsive: true, maintainAspectRatio: false, animation: false,
          scales: { x: { grid: { display: false } }, y: { beginAtZero: true, ticks: { maxTicksLimit: 4 } } },
          plugins: { legend: { display: false }, tooltip: { callbacks: { label: ({ parsed }) => money(parsed.y ?? 0) } } },
        }}/>
      </div>
      <details><summary>Ver importes y abrir un mes</summary>
        {receipts.map(row => <button key={row.ym} type="button" className="brief-history" onClick={() => onMonth(row.ym)}>
          {formatReportMonth(row.ym)} <strong>{money(row.total_bill_pen)}</strong>
        </button>)}
      </details>
    </section>}
    <section className="brief-annual-findings" aria-labelledby="annual-findings">
      <h2 id="annual-findings"><Activity size={19} aria-hidden="true"/> Qué detectó Zeia
        <InfoTip label="De dónde salen los hallazgos" text="El gasto se comprueba con los recibos. Los eventos y la previsión se calculan con las lecturas del CSV. El costo de un evento es una estimación, y el ahorro requiere comprobar una medida aplicada."/>
      </h2>
      <div className="brief-findings-grid">
        <article>
          <h3>Mayor aumento del gasto</h3>
          {increase ? <>
            <strong>{money(increase.bill_delta)} más</strong>
            <p>De {formatReportMonth(increase.previous_month)} a {formatReportMonth(increase.month)}.</p>
            {driver && <p>{driver.name} {driver.name === "Los demás cargos" ? "aportaron" : "aportó"} {money(driver.amount)} al aumento.</p>}
            {increase.kwh_delta != null && increase.kwh_delta !== 0 && <p>El consumo facturado {increase.kwh_delta < 0 ? "bajó" : "subió"} {energy(Math.abs(increase.kwh_delta))}.</p>}
            <button type="button" className="brief-link" onClick={() => onMonth(increase.month)}>Ver el mes <ArrowRight size={15} aria-hidden="true"/></button>
          </> : <p>El mayor aumento se muestra cuando hay recibos consecutivos y se registra un alza.</p>}
        </article>
        <article>
          <h3>Evento de mayor impacto estimado</h3>
          {event ? <>
            <strong>{event.impact_pen != null ? money(event.impact_pen) : `${number(event.excess_kwh)} kWh de exceso`}</strong>
            <p>{event.name}{event.floor_number != null && ` · Piso ${event.floor_number}`}.</p>
            <p>{event.occurrences > 1 ? "Primer episodio el " : "Empezó el "}{event.start.slice(0, 10).split("-").reverse().join("/")} a las {event.start.slice(11, 16)}.</p>
            {event.impact_pen == null && <p>Falta tarifa para estimar el costo.</p>}
            <button type="button" className="brief-link" onClick={() => onMonth(event.ym)}>Ver eventos del mes <ArrowRight size={15} aria-hidden="true"/></button>
          </> : <p>Sin eventos de consumo adicional disponibles para este año.</p>}
        </article>
        <article>
          <h3>Previsión de septiembre</h3>
          {september ? <>
            <Forecast forecast={september}/>
            {september.diff_kwh != null && september.expected_kwh > 0 && <p className="brief-muted">
              Diferencia del {number(100 * Math.abs(september.diff_kwh) / september.expected_kwh, 2)} % frente a la previsión.
            </p>}
          </> : <p>El contraste requiere lecturas hasta agosto y datos de septiembre.</p>}
        </article>
      </div>
    </section>
  </div>;
}

export function EnergyReport({ data, onInspect, onMonth, onApproval }: {
  data: DashboardPayload;
  onInspect: (area: string, location?: Omit<InfrastructureTarget, "areaId">) => void;
  onMonth: (month: string) => void;
  onApproval: (siteId: string, actionId: string, approved: boolean) => void;
}) {
  const [saving, setSaving] = useState<string | null>(null);
  const [error, setError] = useState("");
  const receiptDialog = useRef<HTMLDialogElement>(null);
  const current = data.current_kpis;
  const billed = data.has_invoice === true && !current.estimated;
  const outlook = data.month_outlook;
  const projected = !billed && current.estimated && outlook?.tariff.source_ym;
  const change = billed ? data.monthly_change : null;
  const progress = billed ? null : data.month_progress ?? null;
  const factors = change ? [
    { name: "Precio de la energía", amount: change.energy_price_pen },
    { name: "Consumo por horario", amount: change.energy_volume_pen },
    { name: "Otros cargos", amount: change.other_pen },
  ].flatMap(factor => factor.amount == null ? [] : [{ name: factor.name, amount: factor.amount }]) : [];
  const opportunities = data.savings_ledger.filter(item => item.monthly_savings_pen > 0)
    .sort((a, b) => b.monthly_savings_pen - a.monthly_savings_pen);
  const savings = opportunities.reduce((sum, item) => sum + item.monthly_savings_pen, 0);
  const report = data.anomaly_report;
  const events = report?.events ?? [];
  const ongoing = events.filter(item => item.ongoing).length;
  const range = projected && outlook?.current && outlook.current.high_pen > 0 ? outlook.current : null;
  const meterForecast = outlook?.meter_forecast;
  const nextForecast = outlook?.next_meter_forecast;

  async function toggle(item: SavingsLedgerItem) {
    if (saving) return;
    setSaving(item.action_id);
    setError("");
    try {
      const result = await postToggleAction({ site_id: data.site_id, action_id: item.action_id, approved: !item.approved });
      onApproval(result.site_id, result.action_id, result.approved);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "No se pudo guardar la medida.");
    } finally {
      setSaving(null);
    }
  }

  function action(item: SavingsLedgerItem) {
    return <div className="brief-action" key={item.action_id}>
      <div><strong>{titleByAction[item.action_id] ?? item.title}</strong>
        <p>Hasta {formatPEN(item.monthly_savings_pen)} de ahorro estimado en el período.</p></div>
      <button type="button" className="approval-button no-print" disabled={saving !== null} aria-pressed={item.approved}
        onClick={() => void toggle(item)}>{item.approved ? "Quitar del plan" : "Incluir en plan"}</button>
      <details><summary>Ver fundamento</summary><p>{item.event_impact_text}</p>
        {data.business_areas.some(area => area.area_id === item.area_id) &&
          <button className="simple-link" onClick={() => onInspect(item.area_id)}>Ver ubicación</button>}</details>
    </div>;
  }

  return <div className="manager-brief manager-brief--monthly">
    <section className="brief-spend-card brief-hero" aria-labelledby="monthly-spend" data-tour="bill-panel">
      <div className="brief-hero-head">
        <div className="brief-monthly-total">
          <span className="brief-hero-label"><ReceiptText size={16} aria-hidden="true"/> {projected ? "Proyección del mes en curso" : billed ? "Recibo del mes" : "Mes sin recibo"}</span>
          <h2 id="monthly-spend">{projected ? "Gasto estimado al cierre" : "Gasto facturado"} · {formatReportMonth(data.selected_month)}</h2>
          <div className="brief-balance" data-tour="agent-bill">{billed || projected ? money(current.total_bill_pen) : "Sin recibo del mes"}</div>
          {projected && <p className="brief-hero-note">Estimación con la tarifa de {formatReportMonth(projected)}.</p>}
        </div>
        {data.monthly_forensic.some(row => !row.estimated) && <button type="button" className="brief-hero-button no-print"
          onClick={event => { event.currentTarget.focus(); receiptDialog.current?.showModal(); }}>
          <ReceiptText size={17} aria-hidden="true"/> Consultar recibos
        </button>}
      </div>
      <dl className="brief-hero-metrics">
        <div className="brief-monthly-usage"><dt><Zap size={16} aria-hidden="true"/> Consumo del mes</dt>
          <dd data-tour="agent-consumption">{billed && current.medidor_kwh > 0
            ? energy(current.medidor_kwh) + " facturados"
            : data.historical_metrics ? energy(data.historical_metrics.energy_kwh) + " medidos" : "Pendiente de medición"}</dd></div>
        {change ? <div className="brief-monthly-change"><dt><CalendarRange size={16} aria-hidden="true"/> Frente a {formatReportMonth(change.previous_month)}</dt>
          <dd className="brief-change">{change.bill_delta < 0 ? <ArrowDownRight size={17} aria-hidden="true"/> : change.bill_delta > 0 && <ArrowUpRight size={17} aria-hidden="true"/>}
            <span>{difference(change.bill_delta)}{change.bill_pct != null && change.bill_delta !== 0 && ` (${number(Math.abs(change.bill_pct), 2)} %)`}</span>
          </dd></div>
          : range && <div><dt><CalendarRange size={16} aria-hidden="true"/> Rango probable</dt>
            <dd>{wholeMoney(range.low_pen)} – {range.high_pen.toLocaleString("es-PE", { maximumFractionDigits: 0 })}</dd>
            <small>{range.days_measured} de {range.days_in_month} días medidos</small></div>}
        <div><dt><Lightbulb size={16} aria-hidden="true"/> Ahorro estimado</dt>
          <dd>{savings > 0 ? money(savings) : "Sin medidas"}</dd>
          {savings > 0 && <small>{opportunities.length} {opportunities.length === 1 ? "medida" : "medidas"} en el período</small>}</div>
        <div><dt><Activity size={16} aria-hidden="true"/> Fuera de lo habitual</dt>
          <dd>{report ? `${events.length} ${events.length === 1 ? "evento" : "eventos"}` : "Sin lecturas"}</dd>
          {ongoing > 0 && <small>{ongoing} en curso</small>}</div>
      </dl>
      <dialog ref={receiptDialog} className="brief-dialog" aria-labelledby="brief-receipt-title">
        <div className="brief-dialog-head">
          <h2 id="brief-receipt-title">Recibos de la sede</h2>
          <form method="dialog"><button type="submit" aria-label="Cerrar recibos"><X size={20} aria-hidden="true"/></button></form>
        </div>
        <p>Importes en soles. Los cargos en dólares se convierten a S/ {number(data.exchange_rate, 4)} por dólar en todos los meses.</p>
        {data.monthly_forensic.filter(row => !row.estimated).map(row => <button key={row.ym} className="brief-history" type="button"
          aria-current={row.ym === data.selected_month ? "true" : undefined}
          onClick={() => { receiptDialog.current?.close(); onMonth(row.ym); }}>{formatReportMonth(row.ym)} <strong>{money(row.total_bill_pen)}</strong></button>)}
        {data.bill_breakdown && <BillBreakdownPanel breakdown={data.bill_breakdown}/>}
      </dialog>
    </section>
    <section className="brief-cause-card" aria-labelledby="cause-title">
      <h2 id="cause-title"><ChartNoAxesCombined size={19} aria-hidden="true"/> Qué explica el cambio
        <InfoTip label="Cómo leer el gráfico" text={progress && !change
          ? "Las barras hacia la izquierda reducen el gasto y hacia la derecha lo aumentan. Comparan lo medido en el mes con días equivalentes del mes anterior, con la tarifa vigente."
          : "Las barras hacia la izquierda reducen el gasto. Las barras hacia la derecha lo aumentan. Los tres importes juntos explican el cambio del recibo."}/>
      </h2>
      {!change && progress ? <ProgressChange progress={progress}/> : change ? <>
        <p>{change.kwh_delta == null ? "Falta el consumo desglosado para comparar los dos recibos." :
          change.kwh_delta === 0 ? "El consumo facturado se mantuvo." :
          `El recibo registra ${energy(Math.abs(change.kwh_delta))} ${direction(change.kwh_delta)} que el mes anterior.`}</p>
        {factors.length ? <div className="brief-factor-chart">
          <dl className="brief-factors" aria-label="Efecto en el gasto">
            {factors.map(factor => <div key={factor.name}><dt>{factor.name}</dt><dd>{signedMoney(factor.amount)}</dd></div>)}
          </dl>
          <div className="brief-factor-canvas" aria-hidden="true"><Bar data={{ labels: factors.map(factor => factor.name),
            datasets: [{ data: factors.map(factor => factor.amount), backgroundColor: factors.map(factor => factor.amount < 0 ? "#287457" : "#b96a32"),
              borderRadius: 5, borderSkipped: false, maxBarThickness: 18 }] }}
            options={{ ...horizontalBars, plugins: { ...horizontalBars.plugins, tooltip: {
              callbacks: { label: ({ parsed }) => signedMoney(parsed.x ?? 0) },
            } } }}/></div>
        </div> : <p>Falta el detalle de precios para separar el efecto de la tarifa.</p>}
        <p className="brief-check" data-tour="agent-night">{change.night_kw_delta != null && (change.night_kw_delta === 0
          ? "El uso promedio de los equipos por la noche se mantuvo. " : `El uso promedio de los equipos por la noche ${change.night_kw_delta < 0 ? "bajó" : "subió"}. `)}
          Queda por confirmar si cambiaron los turnos, la actividad o los equipos.</p>
        {!!factors.length && <details><summary>Ver cómo se calculó</summary>
          {change.largest_other && <p>Entre los demás cargos, el que más varió fue «{change.largest_other.label}» ({difference(change.largest_other.delta)}).</p>}
          <p className="brief-muted">Para separar precio y consumo se aplican los precios del recibo anterior a la cantidad usada en cada horario del mes actual.</p>
        </details>}
      </> : <p>{billed ? "Falta el recibo del mes calendario anterior para explicar la variación." :
        projected ? "Con una semana de lecturas completas se compara el consumo con el mes anterior. El efecto del precio se separa cuando llegue el recibo." :
        "Con el recibo del período se podrá comparar el gasto y separar el efecto del precio y del consumo."}</p>}
    </section>
    <section className="brief-action-card" data-tour="opportunities" aria-labelledby="first-action">
      <h2 id="first-action"><Lightbulb size={19} aria-hidden="true"/> Qué revisar primero</h2>
      {error && <p role="alert">{error}</p>}
      {opportunities.length ? action(opportunities[0]) : <p>Todavía no hay una medida con ahorro cuantificado.</p>}
      {opportunities.length > 1 && <details><summary>Otras medidas ({opportunities.length - 1})</summary>{opportunities.slice(1).map(action)}</details>}
    </section>
    <section className="brief-events-card" aria-labelledby="unusual-title" data-tour="agent-anomalies">
      <h2 id="unusual-title"><Activity size={19} aria-hidden="true"/> Consumo fuera de lo habitual</h2>
      {report && (events.length > 0 || report.watch.length > 0) ? <details className="brief-event-details">
        <summary>{events.length ? `Ver ${events.length} ${events.length === 1 ? "evento" : "eventos"}${ongoing ? ` · ${ongoing} en curso` : ""}` : "Ver lecturas en observación"}</summary>
        <AnomalyPanel report={report} onInspect={onInspect}/>
      </details> : <p>{report ? "Sin eventos confirmados en el período." : "Faltan lecturas por equipo."}</p>}
      {report && events.length === 0 && report.watch.length === 0 && report.months.length > 0 &&
        <details><summary>Ver historial de eventos</summary><AnomalyPanel report={report} onInspect={onInspect}/></details>}
    </section>
    <section className="brief-forecast-card" aria-labelledby="forecast-title">
      <h2 id="forecast-title"><ChartNoAxesCombined size={19} aria-hidden="true"/> Previsión de consumo
        <InfoTip label="Cómo se calcula la previsión" text="La previsión se calcula con lecturas anteriores al mes. La comparación utiliza las lecturas de los medidores del mes previsto."/>
      </h2>
      {meterForecast ? <Forecast forecast={meterForecast}/> : !nextForecast && <p>Falta histórico anterior para estimar el consumo.</p>}
      {nextForecast && (meterForecast ? <details><summary>Previsión para {formatReportMonth(nextForecast.month)}</summary><Forecast forecast={nextForecast}/></details> : <Forecast forecast={nextForecast}/>)}
    </section>
    <button type="button" className="brief-link no-print" onClick={() => window.print()}><Printer size={16} aria-hidden="true"/> Imprimir informe</button>
  </div>;
}
