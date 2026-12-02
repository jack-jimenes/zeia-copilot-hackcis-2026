import { useRef, useState } from "react";
import { Box, Droplets, Fan, Lightbulb, Plug, Snowflake } from "lucide-react";
import { billedEnergyRate, estimatedSpend, formatInfrastructureSpend, unavailableSpend } from "@/lib/infrastructure";
import type { DashboardPayload, LocatedEquipment, SiteUnifilar } from "@/lib/types";
import { SingleLineExplorer } from "./SingleLineExplorer";
import { ExecutiveInfrastructure } from "./ExecutiveInfrastructure";

const icons = {
  climatizacion: Snowflake, refrigeracion: Snowflake, iluminacion: Lightbulb,
  bombeo: Droplets, ventilacion: Fan, tomas: Plug,
};

export function InfrastructureBill({ data }: { data: DashboardPayload }) {
  const bill = data.has_invoice !== false && data.current_kpis.ym === data.selected_month && data.selected_month;
  return <div className="infra-bill">
    <div><span>Recibo de la sede</span><strong>{bill ? formatInfrastructureSpend(data.current_kpis.total_bill_pen) : "Sin recibo del período"}</strong></div>
    <p>El gasto por equipo se estima con lo que mide su circuito y el precio promedio del recibo.</p>
  </div>;
}

function InventoryExplorer({ items, data, focusCircuit }: { items: LocatedEquipment[]; data: DashboardPayload; focusCircuit?: string }) {
  const matches = focusCircuit ? items.filter(item => item.meter_code === focusCircuit) : [];
  const focus = matches.length === 1 ? matches[0] : undefined;
  const [selectedFloor, setSelectedFloor] = useState(focus?.floor);
  const [selectedId, setSelectedId] = useState(focus?.id);
  const detailRef = useRef<HTMLElement>(null);
  const floors = new Map(items.map(item => [item.floor, item.floor_name]));
  const floor = selectedFloor ?? (floors.has(0) ? 0 : floors.has(1) ? 1 : items[0]?.floor);
  const floorItems = items.filter(item => item.floor === floor);
  const active = floorItems.find(item => item.id === selectedId) ?? floorItems[0];
  const rooms = new Map<string | null, LocatedEquipment[]>();
  for (const item of floorItems) {
    if (!rooms.has(item.room)) rooms.set(item.room, []);
    rooms.get(item.room)?.push(item);
  }
  const rate = billedEnergyRate(data);
  const floorMetrics = data.floors.find(item => item.label === active?.floor_name)?.metrics;
  const floorSpend = estimatedSpend(rate, floorMetrics?.energy_kwh);

  function itemSpend(item: LocatedEquipment) {
    const energy = item.meter_code ? data.historical_circuit_metrics?.[item.meter_code]?.energy_kwh : undefined;
    const spend = estimatedSpend(rate, energy);
    return spend === null
      ? item.meter_code ? unavailableSpend(rate, energy) : "Sin medición vinculada"
      : formatInfrastructureSpend(spend);
  }

  return <section className="evidence-panel inventory-panel" aria-labelledby="inventory-heading">
    <div className="unifilar-header">
      <div>
        <h2 id="inventory-heading">Equipos por piso</h2>
        <p>Croquis de los ambientes y equipos indicados en el plano.</p>
      </div>
      {floor !== undefined && <label className="inventory-picker">
        <span>Piso</span>
        <select value={floor} onChange={event => {
          setSelectedFloor(Number(event.target.value));
          setSelectedId(undefined);
        }}>
          {[...floors].sort(([a], [b]) => a - b).map(([id, name]) => <option key={id} value={id}>{name}</option>)}
        </select>
      </label>}
    </div>
    {floorSpend !== null && <p>Gasto estimado según las lecturas del piso <strong>{formatInfrastructureSpend(floorSpend)}</strong></p>}
    {active ? <div className="inventory-workspace">
      <div className="inventory-rooms">
        {[...rooms].map(([room, equipment]) => <section key={room ?? "unknown"} className={room ? "inventory-room" : "inventory-room unknown-room"}>
          <h3>{room ?? "Ubicación exacta por confirmar"}</h3>
          <div className="inventory-equipment">
            {equipment.map(item => {
              const Icon = icons[item.kind as keyof typeof icons] ?? Box;
              return <button key={item.id} aria-pressed={item.id === active.id} type="button"
                data-agent-equipment={item.id === focus?.id ? focusCircuit : undefined}
                onClick={() => {
                  setSelectedId(item.id);
                  if (window.matchMedia("(max-width: 760px)").matches) {
                    detailRef.current?.scrollIntoView({ block: "start" });
                  }
                }}>
                <Icon size={17} aria-hidden="true"/>
                <span><strong>{item.name}</strong>
                  {item.circuit && equipment.some(other => other.id !== item.id && other.name === item.name) &&
                    <small>{item.circuit}</small>}
                  <small>{itemSpend(item)}</small>
                </span>
              </button>;
            })}
          </div>
        </section>)}
      </div>
      <aside ref={detailRef} className="unifilar-detail inventory-detail" aria-live="polite" aria-label="Detalle del equipo">
        <h3>{active.name}</h3>
        <p>{active.floor_name}{active.room ? ` · ${active.room}` : ""}</p>
        <div className="inventory-amount"><span>Gasto estimado del período</span><strong>{itemSpend(active)}</strong></div>
        {active.circuit && <p>Circuito o tablero <strong>{active.circuit}</strong></p>}
      </aside>
    </div> : <p className="unifilar-notice" role="status">
      No se encontraron equipos con un piso indicado en el dibujo. Puedes revisar qué alimenta cada salida en Distribución eléctrica.
    </p>}
  </section>;
}

export function CadInfrastructure({ topology, data, focusCircuit }: {
  topology: SiteUnifilar; data: DashboardPayload; focusCircuit?: string;
}) {
  const [view, setView] = useState<"floors" | "distribution">(topology.inventory?.length ? "floors" : "distribution");
  if (topology.executive) return <div className="space-y-4">
    <InfrastructureBill data={data}/>
    {!data.historical_metrics && <section className="evidence-panel unifilar-header" aria-label="Histórico de consumo">
      <p>El gasto por piso y tablero se calcula cuando hay lecturas para el período seleccionado.</p>
    </section>}
    <ExecutiveInfrastructure topology={{ ...topology, executive: topology.executive }} data={data} focusCircuit={focusCircuit}/>
  </div>;
  return <div className="space-y-4">
    <InfrastructureBill data={data}/>
    <div className="unifilar-filter inventory-switch" role="group" aria-label="Vista de infraestructura">
      <button type="button" aria-pressed={view === "floors"} onClick={() => setView("floors")}>Por piso</button>
      <button type="button" aria-pressed={view === "distribution"} onClick={() => setView("distribution")}>Distribución eléctrica</button>
    </div>
    {view === "floors"
      ? <InventoryExplorer items={topology.inventory ?? []} data={data} focusCircuit={focusCircuit}/>
      : <SingleLineExplorer topology={topology} data={data}/>}
  </div>;
}
