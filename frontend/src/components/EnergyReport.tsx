import { ArrowUpRight, Fan, Lightbulb, Plug, Snowflake } from "lucide-react";
import { formatPEN } from "@/lib/api";
import type { DashboardPayload } from "@/lib/types";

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

export function EnergyReport({ data, onInspect, onMonth }: {
  data: DashboardPayload; onInspect: (area: string) => void; onMonth: (month: string) => void;
}) {
  const current = data.current_kpis;
  const months = data.monthly_forensic;
  const previous = months[months.findIndex(row => row.ym === current.ym) - 1];
  const maxBill = Math.max(1, ...months.map(row => row.total_bill_pen));
  const highestFloor = [...data.floor_comparison].sort((a, b) => b.est_night_pen - a.est_night_pen)[0];
  const measured = data.site_id === "salaverry" && (!data.telemetry_month || data.telemetry_month === data.selected_month);
  const change = previous && previous.total_bill_pen > 0 ? 100 * (current.total_bill_pen / previous.total_bill_pen - 1) : null;
  const available = data.savings_ledger.filter(item => item.monthly_savings_pen > 0 && item.area_id in opportunities);
  const totalOpportunity = available.reduce((sum, item) => sum + item.monthly_savings_pen, 0);
  return <>
    <section className="bill-panel" aria-label="Resumen de facturación">
      <div className="bill-copy">
        <h2>{data.is_simulated ? "Factura proyectada" : "Factura del mes"}</h2>
        <div className="bill-amount">{formatPEN(current.total_bill_pen)}</div>
        {change !== null && previous && <p className="comparison"><strong>{change > 0 ? "+" : ""}{number(change)} %</strong> frente a {previous.label}</p>}
        {previous && <p className="bill-note">{current.total_bill_pen === previous.total_bill_pen
          ? "La factura mantuvo el mismo importe que el período anterior."
          : `La factura ${current.total_bill_pen > previous.total_bill_pen ? "subió" : "bajó"} ${formatPEN(Math.abs(current.total_bill_pen - previous.total_bill_pen))}. El precio de la energía en hora punta ${current.pu_efectivo_hp_usd_mwh === previous.pu_efectivo_hp_usd_mwh ? "se mantuvo" : current.pu_efectivo_hp_usd_mwh > previous.pu_efectivo_hp_usd_mwh ? "aumentó" : "disminuyó"} respecto al mes anterior.`}</p>}
        <details className="bill-conversion">
          <summary>Cómo se calcula el total en soles</summary>
          <p>Los cargos en dólares se convirtieron a S/ {number(data.exchange_rate, 4)} por US$ 1 y se sumaron a los cargos en soles.</p>
        </details>
      </div>
      <div className="bill-history"><h3>Historial de la factura</h3><span className="muted">Miles de soles</span>
        <div className="bill-bars" role="group" aria-label="Elegir mes por factura">
          {months.map(row => <button key={row.ym} onClick={() => onMonth(row.ym)} aria-pressed={row.ym === current.ym} aria-label={`${row.label}, ${formatPEN(row.total_bill_pen)}`}>
            <span className="bar-track"><span className="bar-fill" style={{ height: `${100 * row.total_bill_pen / maxBill}%` }}><b>{number(row.total_bill_pen / 1000, 0)}</b></span></span>
            <span className="bar-month">{row.label}</span>
          </button>)}
        </div>
      </div>
    </section>
    <section className="opportunities">
      <div className="section-intro"><div><h2>Oportunidades de ahorro</h2><p>{available.length ? `${formatPEN(totalOpportunity)} al mes en oportunidades identificadas. Los controles del simulador aplican otros supuestos.` : "Estimación mensual por área."}</p></div></div>
      {available.map(item => {
        const action = opportunities[item.area_id as keyof typeof opportunities];
        const Icon = action.icon;
        return <button className="opportunity" key={item.action_id} onClick={() => onInspect(item.area_id)}>
          <span className="area-icon"><Icon size={22}/></span>
          <span className="action-text"><strong>{action.title}</strong><span>{item.area_id === "iluminacion" && measured && highestFloor
            ? `${highestFloor.floor_label} concentra el mayor gasto de iluminación de madrugada: ${formatPEN(highestFloor.est_night_pen)} en el mes. Revisar qué luces deben seguir encendidas.` : action.detail}</span></span>
          <span className="op-amount"><strong>{formatPEN(item.monthly_savings_pen)}</strong><small>{areaTitles[item.area_id]} · al mes</small></span>
          <span className="op-arrow">Ver por qué <ArrowUpRight size={15} aria-hidden="true"/></span>
        </button>;
      })}
      {!available.length && <p>Este período todavía no tiene oportunidades cuantificadas.</p>}
    </section>
  </>;
}
