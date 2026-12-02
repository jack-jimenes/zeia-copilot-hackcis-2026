import { useEffect, useRef, useState } from "react";
import { Area, AreaChart, CartesianGrid, ReferenceArea, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { ChevronRight, FileText, Network } from "lucide-react";
import { fetchFloorPlanBlobUrl, fetchSiteCircuits, formatPEN } from "@/lib/api";
import { billedEnergyRate, estimatedSpend, formatInfrastructureSpend, isInfrastructureCircuit, isInfrastructureFloor, liveEnergyRate, matchInfrastructureSystem, unavailableSpend, type InfrastructureMatcher } from "@/lib/infrastructure";
import { areaTitles, number } from "./EnergyReport";
import { CadInfrastructure, InfrastructureBill } from "./CadInfrastructure";
import { BuildingCutaway } from "./BuildingCutaway";
import { FloorZoomModal } from "./FloorZoomModal";
import { IsometricBuilding } from "./IsometricBuilding";
import { ZeiaLoading } from "./ZeiaLoading";
import { buildRackFromDashboard } from "./iso/rackModel";
import type { DashboardPayload, FloorComparisonItem, HistoryMetrics, SiteCatalog } from "@/lib/types";

const equipmentLabels: Record<string, string> = {
  climatizacion: "Climatización", iluminacion: "Iluminación", ventilacion: "Ventilación",
  refrigeracion: "Refrigeración", bombeo: "Bombeo", servicios: "Servicios generales",
};

function Consumption({ metrics, rate }: { metrics?: HistoryMetrics | null; rate: number | null }) {
  const spend = estimatedSpend(rate, metrics?.energy_kwh);
  const night = estimatedSpend(rate, metrics?.night_kwh);
  return <dl className="mt-4 grid grid-cols-2 gap-3 text-sm">
    <div className="rounded-lg bg-[#eef4ed] p-3"><dt>Gasto estimado</dt><dd className="mt-1 font-semibold">
      {spend === null ? unavailableSpend(rate, metrics?.energy_kwh) : formatInfrastructureSpend(spend)}
    </dd></div>
    {night !== null && <div className="rounded-lg bg-[#eef4ed] p-3"><dt>Gasto de madrugada</dt><dd className="mt-1 font-semibold">{formatInfrastructureSpend(night)}</dd></div>}
  </dl>;
}

function FloorExplorer({ data, matchSystem, onPlan, catalogRevision, catalog, focusCircuit, focusFloorLabel }: Omit<ExplorerProps, "onArea"> & {
  catalog: SiteCatalog;
  matchSystem?: InfrastructureMatcher;
}) {
  const focus = catalog.circuits.find(item => isInfrastructureCircuit(focusCircuit, item.normalized_code));
  const matchingCircuits = matchSystem
    ? catalog.circuits.filter(item => item === focus || matchSystem(item.area_id || item.equipment_type, item.normalized_code))
    : catalog.circuits;
  const counts = new Map<number, number>();
  for (const circuit of matchingCircuits) counts.set(circuit.floor_number, (counts.get(circuit.floor_number) ?? 0) + 1);
  const firstFloor = data.floors.find(item => isInfrastructureFloor(focusFloorLabel, item.label, item.floor_number))
    ?? (matchSystem ? data.floors.find(item => counts.has(item.floor_number)) : undefined) ?? data.floors[0];
  const [selectedFloor, setSelectedFloor] = useState(focus?.floor_number ?? firstFloor.floor_number);
  const floor = data.floors.find(item => item.floor_number === selectedFloor) ?? data.floors[0];
  const [selection, setSelection] = useState(focus?.normalized_code);
  const [image, setImage] = useState<{ floor: number; revision: number; source: string | null }>();
  const [zoomOpen, setZoomOpen] = useState(false);
  const equipmentPanel = useRef<HTMLElement>(null);
  const { floor_number: floorNumber, image_url: floorImage } = floor;

  useEffect(() => {
    if (!focusFloorLabel) return;
    const frame = requestAnimationFrame(() => equipmentPanel.current?.focus());
    return () => cancelAnimationFrame(frame);
  }, [focusFloorLabel]);

  useEffect(() => {
    if (!floorImage) return;
    const controller = new AbortController();
    let url: string | undefined;
    fetchFloorPlanBlobUrl(data.site_id, floorNumber, catalogRevision, controller.signal).then(source => {
      if (controller.signal.aborted) {
        URL.revokeObjectURL(source);
        return;
      }
      url = source;
      setImage({ floor: floorNumber, revision: catalogRevision, source });
    }).catch(() => {
      if (!controller.signal.aborted) setImage({ floor: floorNumber, revision: catalogRevision, source: null });
    });
    return () => {
      controller.abort();
      if (url) URL.revokeObjectURL(url);
    };
  }, [data.site_id, floorNumber, floorImage, catalogRevision]);

  const circuits = matchingCircuits.filter(item => item.floor_number === floorNumber);
  const selected = circuits.find(item => item.normalized_code === selection) ?? circuits[0];
  const usage = selected ? data.historical_circuit_metrics?.[selected.normalized_code] : undefined;
  const liveCircuit = selected ? floor.live?.readings.find(item => item.normalized_code === selected.normalized_code) : undefined;
  const displayedImage = image?.floor === floorNumber && image.revision === catalogRevision ? image : undefined;
  const rate = billedEnergyRate(data);
  const liveRate = liveEnergyRate(data);
  const floorPace = estimatedSpend(liveRate, floor.live?.demand_kw);
  const circuitPace = estimatedSpend(liveRate, liveCircuit?.active_kw);
  const rack = buildRackFromDashboard(data);
  const activeIsoId = `nivel:${floorNumber}`;
  return <div className="space-y-4">
    <InfrastructureBill data={data}/>
    <IsometricBuilding
      rack={rack}
      activeLevelId={activeIsoId}
      onSelectLevel={(level) => {
        if (level.floorNumber != null && level.floorNumber !== floorNumber) {
          setSelectedFloor(level.floorNumber);
          setSelection(undefined);
          setImage(undefined);
        }
      }}
      onOpenZoom={(level) => {
        if (level.floorNumber != null && level.floorNumber !== floorNumber) {
          setSelectedFloor(level.floorNumber);
          setSelection(undefined);
          setImage(undefined);
        }
        setZoomOpen(true);
      }}
    />
    <FloorZoomModal
      open={zoomOpen}
      rack={rack}
      selectedLevelId={activeIsoId}
      onSelectLevelId={(id) => {
        const match = id.match(/^nivel:(\d+)$/);
        if (match) {
          setSelectedFloor(Number(match[1]));
          setSelection(undefined);
          setImage(undefined);
        }
      }}
      onClose={() => setZoomOpen(false)}
    />
    <div className="explorer-controls">
      <div role="group" aria-label="Seleccionar piso" className="flex flex-wrap gap-2">
        {data.floors.map(item => <button key={item.floor_number} type="button"
          aria-pressed={item.floor_number === floorNumber}
          className="approval-button" onClick={() => {
            if (item.floor_number === floorNumber) return;
            setSelectedFloor(item.floor_number);
            setSelection(undefined);
            setImage(undefined);
          }}>
          {item.label}{matchSystem && counts.has(item.floor_number) ? ` · ${counts.get(item.floor_number)}` : ""}
        </button>)}
      </div>
      {data.plan_asset_url && <button type="button" className="simple-link" onClick={onPlan}><FileText size={16}/>Ver plano original</button>}
    </div>
    <div className="infrastructure-grid">
      <section className="drawing-panel">
        {floorImage && !displayedImage ? <ZeiaLoading title="Cargando el plano del piso…" detail={floor.label}/> : <>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2>{floor.label}</h2>
          <span className={`rounded-md px-2 py-1 text-xs font-semibold ${floor.live || floor.metrics ? "bg-emerald-100 text-emerald-900" : "bg-amber-100 text-amber-900"}`}>
            {floor.data_status}
          </span>
        </div>
        <p>Esquema de referencia de las zonas identificadas.</p>
        {displayedImage?.source && <img className="mt-4 w-full rounded-xl border border-zinc-100" src={displayedImage.source} alt={`Esquema 2D de ${floor.label}`}/>}
        {displayedImage?.source === null && <p role="alert">No pudimos abrir el plano de este piso.</p>}
        {floorPace !== null && <p className="mt-4 rounded-lg bg-[#eef4ed] px-3 py-2 text-sm">
          Al ritmo de la última lectura <strong>{formatInfrastructureSpend(floorPace)} por hora</strong>
        </p>}
        <Consumption metrics={floor.metrics} rate={rate}/>
        </>}
      </section>
      <section className="evidence-panel" tabIndex={-1} ref={equipmentPanel} aria-labelledby="floor-equipment-title">
        <h2 id="floor-equipment-title">Equipos del piso</h2>
        {circuits.length === 0 ? <p role="status">{matchSystem
            ? counts.size ? "Este piso aún no tiene equipos identificados para este sistema." : "La sede aún no tiene equipos identificados para este sistema."
            : data.plan_asset_url
            ? "No se detectaron equipos para este piso. Usa una copia con rótulos legibles o el unifilar DWG/DXF."
            : "Esta sede aún no tiene equipos identificados para este piso."}</p> :
          <div className="system-list">{circuits.map(item => <button key={item.normalized_code} type="button"
            data-agent-equipment={item === focus ? focusCircuit : item.normalized_code}
            aria-pressed={selected?.normalized_code === item.normalized_code} onClick={() => setSelection(item.normalized_code)}>
            <span>{item.friendly_name}<small>{equipmentLabels[item.equipment_type] ?? "Equipo de la sede"}</small></span>
            <ChevronRight size={16} aria-hidden="true"/>
          </button>)}</div>}
        {selected && <div className="mt-4 border-t border-zinc-200 pt-3" aria-live="polite">
          <h3 className="font-semibold">{selected.friendly_name}</h3>
          {circuitPace !== null && <p>Al ritmo de la última lectura <strong>{formatInfrastructureSpend(circuitPace)} por hora</strong></p>}
          <Consumption metrics={usage} rate={rate}/>
        </div>}
      </section>
    </div>
  </div>;
}

function monthlyEnergyCost(profile?: { cost_pen?: number }[]): number | null {
  if (!profile?.length) return null;
  let cost = 0;
  for (const hour of profile) {
    if (hour.cost_pen === undefined) return null;
    cost += hour.cost_pen;
  }
  return cost;
}

function FloorSection({ floors, selected, onSelect }: {
  floors: FloorComparisonItem[]; selected?: string; onSelect: (id: string) => void;
}) {
  return <BuildingCutaway label="Corte esquemático, seleccionar piso de iluminación" selected={selected} onSelect={onSelect}
    levels={[...floors].reverse().map(floor => ({
      id: floor.circuit_id, label: floor.floor_label, metric: formatPEN(floor.est_night_pen),
      weight: floor.est_night_pen, accessibleMetric: `${formatPEN(floor.est_night_pen)} de madrugada en el mes`,
    }))}/>;
}

type ExplorerProps = {
  data: DashboardPayload; areaId?: string; onArea: (id?: string) => void; onPlan: () => void;
  catalogRevision: number;
  focusCircuit?: string;
  focusFloorLabel?: string;
};

export function BuildingExplorer(props: ExplorerProps) {
  const expectsCad = props.data.plan_type === "application/acad" || props.data.plan_type === "application/dxf"
    || Boolean(props.data.plan_asset_url && props.data.floors?.some(floor => floor.label === "Unifilar de la sede"));
  const areaName = props.data.business_areas.find(area => area.area_id === props.areaId)?.name
    ?? (props.areaId && areaTitles[props.areaId]);
  return <div data-tour="agent-infrastructure">
    {areaName && <div className="explorer-controls mb-4" role="group" aria-label="Filtro de infraestructura">
      <strong>Sistema: {areaName}</strong>
      <button type="button" className="approval-button" onClick={() => props.onArea(undefined)}>Quitar filtro</button>
    </div>}
    {expectsCad || props.data.floors?.length
    ? <CatalogExplorer key={props.data.site_id} {...props} expectsCad={expectsCad}/>
    : <LegacyBuildingExplorer key={`${props.data.site_id}/${props.data.selected_month}/${props.areaId}`} {...props}/>}</div>;
}

function CatalogExplorer({ data, catalogRevision, expectsCad, ...props }: ExplorerProps & { expectsCad: boolean }) {
  const [attempt, setAttempt] = useState(0);
  const [state, setState] = useState<{ revision: number; attempt: number; catalog?: SiteCatalog; failed?: boolean }>();
  const current = state?.revision === catalogRevision && state.attempt === attempt ? state : undefined;

  useEffect(() => {
    const controller = new AbortController();
    fetchSiteCircuits(data.site_id, controller.signal).then(result => {
      if (!controller.signal.aborted) setState({ revision: catalogRevision, attempt, catalog: result });
    }).catch(() => {
      if (!controller.signal.aborted) setState({ revision: catalogRevision, attempt, failed: true });
    });
    return () => controller.abort();
  }, [data.site_id, catalogRevision, attempt]);

  if (!current) return <ZeiaLoading title={expectsCad ? "Cargando el plano de la sede…" : "Cargando la infraestructura…"}
    detail={expectsCad ? "La primera lectura de un plano CAD puede tardar unos segundos." : undefined}/>;
  const catalog = current.catalog;
  const focusKey = JSON.stringify([props.areaId, props.focusCircuit, props.focusFloorLabel]);
  const matchSystem = props.areaId ? matchInfrastructureSystem(props.areaId, data.business_areas) : undefined;
  if (catalog?.unifilar) return <CadInfrastructure key={focusKey} topology={catalog.unifilar} data={data}
    focusCircuit={props.focusCircuit} focusFloorLabel={props.focusFloorLabel} matchSystem={matchSystem}/>;
  if (!catalog || expectsCad) return <section className="evidence-panel">
    <h2>Infraestructura</h2>
    <p role="alert">{current.failed ? "No pudimos cargar la infraestructura de esta sede." : "El catálogo todavía no incluye el plano de esta sede."}</p>
    <button type="button" className="approval-button mt-3" onClick={() => setAttempt(value => value + 1)}>Reintentar</button>
  </section>;

  return <FloorExplorer key={focusKey} {...props} data={data} catalogRevision={catalogRevision} catalog={catalog} matchSystem={matchSystem}/>;
}

function LegacyBuildingExplorer({ data, areaId, onArea, onPlan, focusCircuit }: ExplorerProps) {
  const area = data.business_areas.find(a => a.area_id === (areaId ?? "iluminacion")) ?? data.business_areas[0];
  const [selection, setSelection] = useState<string>();
  const lighting = area?.area_id === "iluminacion";
  const audited = data.floor_comparison.length > 0 || data.pareto_circuits.length > 0;
  const ownMonth = audited && (!data.telemetry_month || data.telemetry_month === data.selected_month);
  const floors = data.floor_comparison;
  const floor = floors.find(f => f.circuit_id === (selection ?? focusCircuit)) ?? [...floors].sort((a,b) => b.est_night_pen - a.est_night_pen)[0];
  const equipment = area?.equipment_list.find(e => e.id === (selection ?? focusCircuit)) ?? area?.equipment_list[0];
  const circuitId = lighting ? floor?.circuit_id : equipment?.id;
  const circuit = data.pareto_circuits.find(c => c.circuit_id === circuitId);
  const profile = circuitId ? data.circuit_profiles?.[circuitId] : undefined;
  const hours = new Map(profile?.map(point => [point.hr, point.cost_pen]));
  const monthlyCost = monthlyEnergyCost(profile);
  const curve = Array.from({ length: 24 }, (_, hr) => ({hr, soles: hours.get(hr) ?? null}));
  if (!area) return <p>Esta sede aún no tiene infraestructura registrada.</p>;
  if (!audited) return <section className="evidence-panel">
    <Network/>
    <h2>Infraestructura de la sede</h2>
    <p>Distribución estimada a partir del recibo. El gasto por equipo y piso se puede verificar con mediciones propias.</p>
    {areaId && <p role="status">La sede aún no tiene equipos identificados para este sistema.</p>}
    {data.plan_asset_url && <button type="button" className="simple-link mt-3" onClick={onPlan}>Abrir plano de la sede</button>}
    <ul className="mt-5 grid gap-2 text-sm">
      {data.business_areas.map(item => <li key={item.area_id} className="flex justify-between gap-4"><span>{item.name}</span><strong>{formatPEN(item.cost_pen)}</strong></li>)}
    </ul>
  </section>;
  return <>
    <div className="explorer-controls"><label>Sistema <select aria-label="Sistema" value={area.area_id} onChange={e => onArea(e.target.value)}>{data.business_areas.map(a => <option key={a.area_id} value={a.area_id}>{areaTitles[a.area_id] ?? a.name}</option>)}</select></label>
      <button className="simple-link" onClick={onPlan}><FileText size={16}/> Ver esquema eléctrico</button></div>
    {!ownMonth && <p className="status-note">Este mes no tiene lecturas propias. El desglose de referencia corresponde a {data.telemetry_month}.</p>}
    <div className="infrastructure-grid">
      <section className="drawing-panel"><h2>{lighting ? "Iluminación por piso" : areaTitles[area.area_id] ?? area.name}</h2>
        {lighting && floors.length > 0 ? <>
          <p>Gasto estimado de iluminación entre medianoche y las 7 a. m., acumulado en el mes.</p>
          <FloorSection floors={floors} selected={floor?.circuit_id} onSelect={setSelection}/>
          <small>Corte esquemático de la sede · Selecciona un piso</small>
        </> : <><p>{area.subtitle}</p><div className="system-list">{area.equipment_list.map(eq => {
          const cost = monthlyEnergyCost(data.circuit_profiles?.[eq.id]);
          return <button key={eq.id} onClick={() => setSelection(eq.id)} aria-pressed={equipment?.id === eq.id}><span>{eq.name}<small>{cost === null ? eq.technical_ref : `${formatPEN(cost)} en energía durante el mes`}</small></span><ChevronRight size={16}/></button>;
        })}</div>
          {!area.equipment_list.length && <p>Esta parte del consumo está incluida en el medidor principal y pendiente de identificar por circuito.</p>}</>}
      </section>
      <section className="evidence-panel" aria-live="polite"><h2>{lighting ? `Gasto de iluminación · ${floor?.floor_label ?? "sin piso"}` : equipment?.name ?? "Gasto sin identificar"}</h2>
        {circuit ? <>
          <div className="circuit-stats"><div><small>Energía del mes · costo estimado</small><strong className="monthly-cost">{monthlyCost !== null ? formatPEN(monthlyCost) : "Sin estimación"}</strong></div><div><small>De madrugada{ownMonth ? "" : " · referencia"}</small><strong>{formatPEN(circuit.est_night_pen)}</strong></div></div>
          {monthlyCost !== null ? <figure><figcaption>¿A qué horas se concentra el gasto?</figcaption><p className="chart-unit">Soles acumulados durante el mes por hora del día</p>
            <div className="curve-chart"><ResponsiveContainer width="100%" height="100%"><AreaChart data={curve} margin={{top:12,right:14,bottom:0,left:0}}>
              <CartesianGrid vertical={false} stroke="#e3e8e2"/><XAxis type="number" dataKey="hr" domain={[0,23]} ticks={[0,6,12,18,23]} tickFormatter={v => `${v} h`} tick={{fontSize:11}} axisLine={false} tickLine={false}/>
              <YAxis width={52} tickFormatter={v => number(v, 0)} tick={{fontSize:11}} axisLine={false} tickLine={false}/><Tooltip labelFormatter={v => `De ${v}:00 a ${Number(v) + 1}:00`} formatter={v => [`S/ ${number(Number(v), 2)}`, "Gasto del mes"]}/>
              <ReferenceArea x1={0} x2={7} fill="#f1e3c4" fillOpacity={.7}/><Area dataKey="soles" name="Gasto estimado" stroke="#247052" fill="#93b7a0" fillOpacity={.24} strokeWidth={2.4} isAnimationActive={false}/>
            </AreaChart></ResponsiveContainer></div><small>Franja sombreada · madrugada, de 00 a 07 h.</small>
          </figure> : <p>Sin desglose de gasto por hora para el mes elegido.</p>}
          <details className="cost-method"><summary>Cómo se calcula y qué se midió</summary>
            <p>El gasto variable se estima con las lecturas de 15 minutos y la tarifa de energía vigente en cada franja. Los cargos fijos y por potencia se contabilizan en la factura de la sede.</p>
            <p className="circuit-ref">Tablero {data.pareto_circuits.find(c => c.circuit_id === circuit.parent_id)?.dwg_code ?? "general"} <ChevronRight size={13}/> {circuit.dwg_code}</p>
            <p>{number(circuit.total_kwh,0)} kWh en el período · {number(circuit.night_avg_kw)} kW de media de madrugada.</p>
          </details>
        </> : <p>Se estima que {formatPEN(area.cost_pen)} de la factura corresponden a equipos sin medición individual.</p>}
      </section>
    </div>
    <section className="distribution">
      <h2>¿Dónde se concentra el gasto?</h2>
      <p>Distribución estimada del importe de la factura por sistema.</p>
      <div className="distribution-bar" aria-hidden="true">{data.business_areas.map(a =>
        <span key={a.area_id} data-system={a.area_id} style={{ flexGrow: Math.max(0,a.share_pct) }}/>)}</div>
      <ul>{data.business_areas.map(a => <li key={a.area_id}><i data-system={a.area_id}/>{areaTitles[a.area_id] ?? a.name} <strong>{formatPEN(a.cost_pen)}</strong> ({number(a.share_pct)} %)</li>)}</ul>
      <p className="coverage-note">Los circuitos identificados cubren el {number(data.current_kpis.covered_pct)} % del consumo{ownMonth ? " del mes" : " de referencia"}. El resto solo se registra en el medidor principal.</p>
    </section>
  </>;
}
