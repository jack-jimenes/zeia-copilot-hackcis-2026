import { useState } from "react";
import { Area, AreaChart, CartesianGrid, ReferenceArea, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { ChevronRight, FileText, Network } from "lucide-react";
import { areaTitles, number } from "./EnergyReport";
import type { DashboardPayload, FloorComparisonItem } from "@/lib/types";

function FloorSection({ floors, selected, onSelect }: {
  floors: FloorComparisonItem[]; selected?: string; onSelect: (id: string) => void;
}) {
  const topDown = [...floors].reverse();
  const max = Math.max(1, ...floors.map(f => f.night_avg_kw));
  return <svg viewBox={`0 0 440 ${70 + 53 * floors.length}`} className="floor-section" role="group" aria-label="Corte esquemático, seleccionar piso de iluminación">
    <defs><pattern id="plan-grid" width="20" height="20" patternUnits="userSpaceOnUse"><path d="M20 0H0V20" fill="none" stroke="#c5d5ca" strokeWidth=".55"/></pattern></defs>
    <rect width="100%" height="100%" fill="url(#plan-grid)" />
    {topDown.map((f, i) => {
      const y = 46 + i * 53;
      const active = f.circuit_id === selected;
      const shade = 95 - 35 * f.night_avg_kw / max;
      return <g key={f.circuit_id} role="button" tabIndex={0} aria-pressed={active}
        aria-label={`${f.floor_label}, ${number(f.night_avg_kw)} kW de madrugada`}
        onClick={() => onSelect(f.circuit_id)} onKeyDown={e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onSelect(f.circuit_id); } }}
        className={active ? "floor selected" : "floor"} transform={`translate(0 ${y})`}>
        <title>{f.floor_label} · {number(f.night_avg_kw)} kW</title>
        <rect x="17" y="-19" width="408" height="51" fill="transparent"/>
        <g stroke={active ? "#145b46" : "#658579"} strokeWidth={active ? 1.6 : 1} strokeLinejoin="round">
          <path d="M31 0 L76 -21 H273 L226 0 Z" fill="#f1f5ed"/>
          <path d="M226 0 L273 -21 V8 L226 30 Z" fill={`hsl(151 21% ${shade - 8}%)`}/>
          <path d="M31 0 H226 V30 H31 Z" fill={`hsl(150 32% ${shade}%)`}/>
          {[50, 79, 108, 137, 166, 195].map(x => <path key={x} d={`M${x} 2 V27 M${x+3} 2 V27`} fill="none" opacity=".65"/>)}
          <path d="M31 26 H226 L273 5 V10 L226 32 H31Z" fill="#ebf0e8"/>
        </g>
        <path d="M276 -6 H294" stroke={active ? "#145b46" : "#81988c"}/>
        <text x="303" y="-2" fontSize="15" fontWeight="650" fill="#183c30">{f.floor_label}</text>
        <text x="303" y="17" fontSize="13" fill="#315846">{number(f.night_avg_kw)} kW</text>
        {active && <circle cx="292" cy="-6" r="3.5" fill="#145b46"/>}
      </g>;
    })}
  </svg>;
}

export function BuildingExplorer({ data, areaId, onArea, onPlan }: {
  data: DashboardPayload; areaId: string; onArea: (id: string) => void; onPlan: () => void;
}) {
  const area = data.business_areas.find(a => a.area_id === areaId) ?? data.business_areas[0];
  const [selection, setSelection] = useState<string>();
  const lighting = area?.area_id === "iluminacion";
  const audited = data.site_id === "salaverry";
  const ownMonth = audited && (!data.telemetry_month || data.telemetry_month === data.selected_month);
  const floors = data.floor_comparison;
  const floor = floors.find(f => f.circuit_id === selection) ?? floors.find(f => f.is_top_offender) ?? floors[0];
  const equipment = area?.equipment_list.find(e => e.id === selection) ?? area?.equipment_list[0];
  const circuitId = lighting ? floor?.circuit_id : equipment?.id;
  const circuit = data.pareto_circuits.find(c => c.circuit_id === circuitId);
  const profile = circuitId && data.circuit_profiles?.[circuitId];
  const hours = new Map(profile ? profile.map(p => [p.hr, p.kw]) : []);
  const curve = Array.from({ length: 24 }, (_, hr) => ({hr, kw: hours.get(hr) ?? null}));
  if (!area) return <p>Esta sede aún no tiene infraestructura registrada.</p>;
  if (!audited) return <section className="evidence-panel"><Network/><h2>Infraestructura pendiente de verificar</h2><p>Esta sede dispone de una estimación de gasto. Para ubicar equipos y comparar pisos se necesitan mediciones vinculadas a su diagrama unifilar.</p>{data.plan_asset_url && <a className="simple-link" href={data.plan_asset_url} target="_blank" rel="noreferrer">Abrir plano de la sede</a>}</section>;
  return <>
    <div className="explorer-controls"><label>Sistema <select aria-label="Sistema" value={area.area_id} onChange={e => onArea(e.target.value)}>{data.business_areas.map(a => <option key={a.area_id} value={a.area_id}>{areaTitles[a.area_id] ?? a.name}</option>)}</select></label>
      <button className="simple-link" onClick={onPlan}><FileText size={16}/> Ver esquema eléctrico</button></div>
    {!ownMonth && <p className="status-note">Este mes no tiene lecturas propias. El desglose de referencia corresponde a {data.telemetry_month}.</p>}
    <div className="infrastructure-grid">
      <section className="drawing-panel"><h2>{lighting ? "Iluminación por piso" : areaTitles[area.area_id] ?? area.name}</h2>
        {lighting && floors.length > 0 ? <>
          <p>Potencia media por piso entre las 00 y las 07 h.</p>
          <FloorSection floors={floors} selected={floor?.circuit_id} onSelect={setSelection}/>
          <small>Corte esquemático de la sede · Selecciona un piso</small>
        </> : <><p>{area.subtitle}</p><div className="system-list">{area.equipment_list.map(eq => <button key={eq.id} onClick={() => setSelection(eq.id)} aria-pressed={equipment?.id === eq.id}><span>{eq.name}<small>{eq.technical_ref}</small></span><ChevronRight size={16}/></button>)}</div>
          {!area.equipment_list.length && <p>Esta parte del consumo está incluida en el medidor principal y pendiente de identificar por circuito.</p>}</>}
      </section>
      <section className="evidence-panel" aria-live="polite"><h2>{lighting ? `Consumo de iluminación · ${floor?.floor_label ?? "sin piso"}` : equipment?.name ?? "Consumo sin identificar"}</h2>
        {circuit ? <><p className="circuit-ref">Tablero {data.pareto_circuits.find(c => c.circuit_id === circuit.parent_id)?.dwg_code ?? "general"} <ChevronRight size={13}/> {circuit.dwg_code}</p>
          <div className="circuit-stats"><div><small>Consumo del mes{ownMonth ? "" : " de referencia"}</small><strong>{number(circuit.total_kwh,0)} kWh</strong></div><div><small>Media de madrugada</small><strong>{number(circuit.night_avg_kw)} kW</strong></div></div>
          {hours.size ? <figure><figcaption>Potencia media por hora <span>· kW</span></figcaption>
            <div className="curve-chart"><ResponsiveContainer width="100%" height="100%"><AreaChart data={curve} margin={{top:12,right:14,bottom:0,left:0}}>
              <CartesianGrid vertical={false} stroke="#e3e8e2"/><XAxis type="number" dataKey="hr" domain={[0,23]} ticks={[0,6,12,18,23]} tickFormatter={v => `${v} h`} tick={{fontSize:11}} axisLine={false} tickLine={false}/>
              <YAxis width={34} tick={{fontSize:11}} axisLine={false} tickLine={false}/><Tooltip labelFormatter={v => `${v}:00 h`}/>
              <ReferenceArea x1={0} x2={7} fill="#f1e3c4" fillOpacity={.7}/><Area dataKey="kw" name="Potencia" unit=" kW" stroke="#247052" fill="#93b7a0" fillOpacity={.24} strokeWidth={2.4} isAnimationActive={false}/>
            </AreaChart></ResponsiveContainer></div><small>Franja sombreada · madrugada, de 00 a 07 h.</small>
          </figure> : <p>Sin perfil horario disponible para este circuito en el mes elegido.</p>}
        </> : <p>{number(data.current_kpis.unmetered_pct)} % del consumo del medidor principal carece de medición desglosada. No se puede atribuir a un equipo específico.</p>}
      </section>
    </div>
    <section className="distribution">
      <h2>¿Dónde se concentra el gasto?</h2>
      <p>Distribución estimada del importe de la factura por sistema.</p>
      <div className="distribution-bar" aria-hidden="true">{data.business_areas.map(a =>
        <span key={a.area_id} data-system={a.area_id} style={{ flexGrow: Math.max(0,a.share_pct) }}/>)}</div>
      <ul>{data.business_areas.map(a => <li key={a.area_id}><i data-system={a.area_id}/>{areaTitles[a.area_id] ?? a.name} <strong>{number(a.share_pct)} %</strong></li>)}</ul>
      <p className="coverage-note">Los circuitos identificados cubren el {number(data.current_kpis.covered_pct)} % del consumo{ownMonth ? " del mes" : " de referencia"}. El resto solo se registra en el medidor principal.</p>
    </section>
  </>;
}
