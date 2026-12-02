import { useState } from "react";
import { ArrowUpRight, Fan, Lightbulb, Plug, Snowflake } from "lucide-react";
import { formatPEN, postToggleAction } from "@/lib/api";
import type { DashboardPayload, SavingsLedgerItem } from "@/lib/types";
import { BillVsUsageChart, SpendCompositionChart } from "./DashboardCharts";
import { InfoTip } from "./InfoTip";

export const number = (value: number, digits = 1) =>
  value.toLocaleString("es-PE", { maximumFractionDigits: digits });

export const areaTitles: Record<string, string> = {
  iluminacion: "Iluminación", climatizacion: "Climatización",
  ventilacion: "Ventilación", servicios: "Servicios generales", no_medido: "Sin medición propia",
};

const opportunities = {
  iluminacion: { icon: Lightbulb, title: "Revisar la iluminación de madrugada", detail: "Confirmar qué luces necesita la tienda para vigilancia y limpieza después del cierre." },
  climatizacion: { icon: Snowflake, title: "Escalonar el encendido de los enfriadores", detail: "Revisar los arranques en hora punta para evitar que los dos equipos eleven juntos la demanda del mes." },
  ventilacion: { icon: Fan, title: "Revisar los recargos por energía reactiva", detail: "Pedir a mantenimiento que revise la compensación eléctrica de los equipos de ventilación." },
  servicios: { icon: Plug, title: "Identificar los servicios que siguen activos", detail: "Distinguir los equipos esenciales de las cargas que podrían apagarse al cierre." },
};

export function EnergyReport({ data, onInspect, onMonth, onApproval }: {
  data: DashboardPayload;
  onInspect: (area: string) => void;
  onMonth: (month: string) => void;
  onApproval: (siteId: string, actionId: string, approved: boolean) => void;
}) {
  const [saving, setSaving] = useState<string | null>(null);
  const [approvalError, setApprovalError] = useState("");
  const current = data.current_kpis;
  const months = data.monthly_forensic;
  const previous = months[months.findIndex(row => row.ym === current.ym) - 1];
  const highestFloor = [...data.floor_comparison].sort((a, b) => b.est_night_pen - a.est_night_pen)[0];
  const measured = Boolean(highestFloor && data.telemetry_month === data.selected_month);
  const change = previous && previous.total_bill_pen > 0 ? 100 * (current.total_bill_pen / previous.total_bill_pen - 1) : null;
  const identifiedKwh = data.historical_metrics?.energy_kwh;
  const billedKwh = data.has_invoice !== false && current.medidor_kwh > 0 ? current.medidor_kwh : null;
  const available = data.savings_ledger.filter(item => item.monthly_savings_pen > 0 && item.area_id in opportunities);

  async function toggle(item: SavingsLedgerItem) {
    if (saving) return;
    setSaving(item.action_id);
    setApprovalError("");
    onApproval(data.site_id, item.action_id, !item.approved);
    try {
      const result = await postToggleAction({ site_id: data.site_id, action_id: item.action_id, approved: !item.approved });
      onApproval(result.site_id, result.action_id, result.approved);
    } catch (cause) {
      onApproval(data.site_id, item.action_id, item.approved);
      setApprovalError(cause instanceof Error ? cause.message : "No se pudo guardar la aprobación.");
    } finally {
      setSaving(null);
    }
  }
  return <>
    <section className="bill-panel" aria-label="Resumen de facturación" data-tour="bill-panel">
      <div className="bill-copy">
        <div className="flex items-center gap-2">
          <h2>{data.is_simulated ? "Factura proyectada" : "Factura del mes"}</h2>
          <InfoTip
            label="Cómo leer esta tarjeta"
            text="Separa el impacto de la tarifa externa en Hora Punta del gasto recuperable dentro de la sede (madrugada, picos de demanda y reactiva)."
          />
        </div>
        {data.has_invoice === false ? <p className="mt-3 text-lg font-semibold">{data.iot_status?.source === "historical_replay"
          && !data.iot_status.replay_finished && data.selected_month === "2026-09"
          ? "Septiembre en curso · Recibo disponible al cierre" : "Aún no hay recibo para este período."}</p> :
          <div className="bill-amount">{formatPEN(current.total_bill_pen)}</div>}
        {change !== null && previous && <p className="comparison"><strong>{change > 0 ? "+" : ""}{number(change)} %</strong> frente a {previous.label}</p>}
        {previous && <p className="bill-note">{current.total_bill_pen === previous.total_bill_pen
          ? "La factura mantuvo el mismo importe que el período anterior."
          : `La factura ${current.total_bill_pen > previous.total_bill_pen ? "subió" : "bajó"} ${formatPEN(Math.abs(current.total_bill_pen - previous.total_bill_pen))}. El precio de la energía en hora punta ${current.pu_efectivo_hp_usd_mwh === previous.pu_efectivo_hp_usd_mwh ? "se mantuvo" : current.pu_efectivo_hp_usd_mwh > previous.pu_efectivo_hp_usd_mwh ? "aumentó" : "disminuyó"} respecto al mes anterior.`}</p>}
        {data.has_invoice !== false && <details className="bill-conversion">
          <summary>Cómo se calcula el total en soles</summary>
          <p>Los cargos en dólares se convirtieron a S/ {number(data.exchange_rate, 4)} por US$ 1 y se sumaron a los cargos en soles.</p>
        </details>}
      </div>
      <div className="bill-history">
        <BillVsUsageChart months={months} selectedYm={current.ym} onSelectMonth={onMonth} />
      </div>
    </section>
    {identifiedKwh != null && <section className="evidence-panel" aria-label="Conciliación del consumo">
      <h2 className="font-semibold">Consumo del período</h2>
      <dl className="mt-3 grid gap-3 sm:grid-cols-3">
        <div><dt>Consumo facturado</dt><dd className="font-semibold">{billedKwh == null ? "Recibo pendiente" : `${number(billedKwh, 0)} kWh`}</dd></div>
        <div><dt>Consumo identificado en las lecturas</dt><dd className="font-semibold">{number(identifiedKwh, 0)} kWh</dd></div>
        <div><dt>Diferencia por conciliar</dt><dd className="font-semibold">{billedKwh == null ? "Pendiente de recibo" : `${number(billedKwh - identifiedKwh, 0)} kWh`}</dd></div>
      </dl>
    </section>}
    <SpendCompositionChart
      areas={data.business_areas}
      wastePen={current.desperdicio_total_pen}
      coveredPct={current.covered_pct}
      unmeteredPct={current.unmetered_pct}
      onInspect={onInspect}
    />
    <section className="opportunities" data-tour="opportunities">
      <div className="section-intro"><div><h2>Oportunidades de ahorro</h2><p>Estimación mensual por área, ordenada por impacto.</p></div></div>
      {approvalError && <p role="alert" className="status-note">{approvalError}</p>}
      {available.map(item => {
        const action = opportunities[item.area_id as keyof typeof opportunities];
        const Icon = action.icon;
        return <article className="opportunity" key={item.action_id}>
          <span className="area-icon"><Icon size={22}/></span>
          <span className="action-text"><strong>{action.title}</strong><span>{item.area_id === "iluminacion" && measured && highestFloor
            ? `${highestFloor.floor_label} concentra el mayor gasto de iluminación de madrugada: ${formatPEN(highestFloor.est_night_pen)} en el mes. Revisar qué luces deben seguir encendidas.` : action.detail}</span></span>
          <span className="op-amount"><strong>{formatPEN(item.monthly_savings_pen)}</strong><small>{areaTitles[item.area_id]} · al mes</small></span>
          <div className="op-controls">
            <button className="op-arrow" type="button" onClick={() => onInspect(item.area_id)}>Ver por qué <ArrowUpRight size={15} aria-hidden="true"/></button>
            <button className="approval-button" type="button" aria-pressed={item.approved}
              aria-label={`${item.approved ? "Aprobada" : "Aprobar medida"} · ${item.area_name}`}
              disabled={saving !== null} onClick={() => void toggle(item)}>
              {item.approved ? "Aprobada" : "Aprobar medida"}
            </button>
          </div>
        </article>;
      })}
      {!available.length && <p>Este período todavía no tiene oportunidades cuantificadas.</p>}
    </section>
  </>;
}
