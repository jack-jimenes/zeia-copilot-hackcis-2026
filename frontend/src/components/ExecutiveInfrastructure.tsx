import { useEffect, useId, useMemo, useRef, useState } from "react";
import { AlertTriangle, Box, CircuitBoard, Droplets, Lightbulb, Maximize2, Plug, Radio, Snowflake } from "lucide-react";
import { assignCadElement, fetchProtectedAsset } from "@/lib/api";
import { billedEnergyRate, estimatedSpend, formatDesignPower, formatInfrastructureSpend, unavailableSpend } from "@/lib/infrastructure";
import type { CadArea, CadBoard, CadCategory, CadConnection, CadExecutive, CadFloor, DashboardPayload, SiteUnifilar } from "@/lib/types";
import { FloorZoomModal } from "./FloorZoomModal";
import { IsometricBuilding } from "./IsometricBuilding";
import { NodeLocatorBar } from "./NodeLocatorBar";
import { SingleLineExplorer } from "./SingleLineExplorer";
import { buildRackFromCad } from "./iso/rackModel";

const categories = {
  climatizacion: { name: "Climatización", icon: Snowflake, color: "#215a75" },
  iluminacion: { name: "Iluminación", icon: Lightbulb, color: "#79551c" },
  emergencia: { name: "Iluminación de emergencia", icon: Lightbulb, color: "#9c542c" },
  tomas: { name: "Tomacorrientes y oficinas", icon: Plug, color: "#2d6350" },
  fuerza: { name: "Fuerza y bombas", icon: Droplets, color: "#344e7e" },
  seguridad: { name: "Seguridad y comunicaciones", icon: Radio, color: "#674e7a" },
  reserva: { name: "Reserva", icon: Box, color: "#52635a" },
} satisfies Record<CadCategory, { name: string; icon: typeof Box; color: string }>;

function amount(data: DashboardPayload, meter: string | null) {
  const rate = billedEnergyRate(data);
  const kwh = meter ? data.historical_circuit_metrics?.[meter]?.energy_kwh : undefined;
  const value = estimatedSpend(rate, kwh);
  return value === null ? unavailableSpend(rate, kwh) : formatInfrastructureSpend(value);
}

function svgLabel(text: string, max = 32) {
  return text.length <= max ? text : `${text.slice(0, max - 1).trimEnd()}…`;
}

function FloorDiagram({ floor, board, connections, selected, data }: {
  floor: CadFloor; board?: CadBoard; connections: CadConnection[]; selected?: CadConnection; data: DashboardPayload;
}) {
  const id = useId();
  const figure = useRef<HTMLElement>(null);
  const [compact, setCompact] = useState(false);
  useEffect(() => {
    if (!figure.current) return;
    const observer = new ResizeObserver(([entry]) => setCompact(entry.contentRect.width < 460));
    observer.observe(figure.current);
    return () => observer.disconnect();
  }, []);
  const zones = new Map<string, CadArea[]>();
  for (const item of floor.areas) {
    const name = item.ambiente || "Ambiente por confirmar";
    zones.set(name, [...(zones.get(name) ?? []), item]);
  }
  const all = new Set(connections.flatMap(line => line.areas_ids));
  const active = new Set(selected?.areas_ids);
  const uses = [...new Set(floor.areas.flatMap(area => area.categoria ?? []))];
  let height = board ? 99 : 18;
  const width = compact ? 316 : 620;
  const center = width / 2;
  const rooms = [...zones].map(([name, items], index, list) => {
    const y = height;
    if (compact || index % 2 === 1 || index === list.length - 1) {
      const rowSize = !compact && index % 2 === 1 ? Math.max(items.length, list[index - 1][1].length) : items.length;
      height += rowSize * 39 + 63;
    }
    return { name, items, x: !compact && index % 2 ? 324 : 18, y, depth: items.length * 39 + 49 };
  });
  return <figure className="cad-plan" ref={figure}>
    <figcaption><strong>{floor.nombre}</strong><small>Esquema de ambientes y conexiones según el plano</small></figcaption>
    {rooms.length ? <>
      <svg viewBox={`0 0 ${width} ${height + 4}`} role="img" aria-labelledby={id}>
        <title id={id}>Esquema de {floor.nombre}{board ? ` y tablero ${board.codigo}` : ""}</title>
        {board && <>
          {rooms.filter(room => room.items.some(item => all.has(item.id))).map(room => (
            <path key={room.name} d={compact ? `M${center} 62 V78 H8 V${room.y + 24} H18` :
              `M${center} 62 V${room.y + 24} H${room.x < center ? 298 : 324}`}
              className={room.items.some(item => active.has(item.id)) ? "cad-wire active" : "cad-wire"}/>
          ))}
          <rect x={center - 105} y="14" width="210" height="48" rx="8" fill="#185640"/>
          <CircuitBoard x={center - 91} y={26} width={24} height={24} color="#f0f7ee" aria-hidden="true"/>
          <text x={center - 56} y="44" className="cad-board-label">{svgLabel(board.codigo, 22)}</text>
        </>}
        {rooms.map(room => <g key={room.name}>
          <rect x={room.x} y={room.y} width="280" height={room.depth} rx="9"
            className={room.items.some(item => active.has(item.id)) ? "cad-room active" : "cad-room"}/>
          <title>{room.name}</title>
          <text x={room.x + 13} y={room.y + 22} className="cad-room-label">{svgLabel(room.name)}</text>
          {room.items.map((item, index) => {
            const meta = item.categoria ? categories[item.categoria] : undefined;
            const Icon = meta?.icon ?? Box;
            const y = room.y + 43 + index * 39;
            const spend = amount(data, item.meter_code);
            return <g key={item.id} className={active.has(item.id) ? "cad-device active" : "cad-device"}>
              <title>{item.nombre} · {spend}{item.manual ? " · Ubicación asignada" : ""}</title>
              <rect x={room.x + 8} y={y - 14} width="264" height="38" rx="5"/>
              <Icon x={room.x + 15} y={y - 7} width={19} height={19} color={meta?.color ?? "#52635a"} aria-hidden="true"/>
              <text x={room.x + 44} y={y} className="cad-device-label">{svgLabel(item.nombre)}</text>
              <text x={room.x + 44} y={y + 15} className="cad-device-spend">{spend}{item.manual ? " · Asignado" : ""}</text>
            </g>;
          })}
        </g>)}
      </svg>
      {uses.length > 0 && <ul className="cad-legend" aria-label="Leyenda del esquema">{uses.map(key => {
        const { icon: Icon, name, color } = categories[key];
        return <li key={key}><Icon size={15} color={color} aria-hidden="true"/>{name}</li>;
      })}</ul>}
    </> : <p>El plano aún no identifica ambientes en este piso.</p>}
  </figure>;
}

function ByFloor({
  document,
  data,
  externalFloorId,
  externalBoardId,
  externalLineId,
  onOpenZoom,
}: {
  document: CadExecutive;
  data: DashboardPayload;
  externalFloorId?: string;
  externalBoardId?: string;
  externalLineId?: string;
  onOpenZoom?: () => void;
}) {
  const [boardId, setBoard] = useState<string>();
  const [lineId, setLine] = useState<string>();
  const [hoverId, setHover] = useState<string>();
  const detailsId = useId();
  const floor = document.pisos.find(row => row.id === externalFloorId) ?? document.pisos.find(row => row.id === "nivel:1") ?? document.pisos[0];
  if (!floor) return <p className="evidence-panel">El plano todavía no tiene niveles identificados. Puedes asignarlos en Por revisar.</p>;
  const floorLines = document.conexiones_identificadas.filter(line => line.pisos_ids.includes(floor.id));
  const byBoard = new Map<string, number>();
  for (const line of floorLines) byBoard.set(line.tablero_id, (byBoard.get(line.tablero_id) ?? 0) + 1);
  const chosenBoard = boardId ?? externalBoardId;
  const board = floor.tableros.find(row => row.id === chosenBoard) ??
    [...floor.tableros].sort((a, b) => (byBoard.get(b.id) ?? 0) - (byBoard.get(a.id) ?? 0))[0];
  const connections = floorLines.filter(line => line.tablero_id === board?.id);
  const assigned = board ? document.por_revisar.filter(row => row.asignacion?.tablero_id === board.id &&
    (!row.asignacion.piso_id || row.asignacion.piso_id === floor.id)) : [];
  const active = connections.find(line => line.id === (hoverId ?? lineId ?? externalLineId)) ?? connections[0];
  const affected = new Set(document.pisos.flatMap(level => level.areas.filter(area => active?.areas_ids.includes(area.id))
    .map(area => `${area.ambiente || area.nombre} (${level.nombre})`)));
  const rate = billedEnergyRate(data);
  const activePower = active?.capacidad_plano?.potencia_kw;
  const designCost = estimatedSpend(rate, activePower);
  const energyByFloor = new Map(data.floors.map(item => [item.label, item.metrics?.energy_kwh]));
  const floorSpend = estimatedSpend(rate, energyByFloor.get(floor.nombre));
  return <section id={detailsId} className="evidence-panel cad-level-content" aria-labelledby={`${detailsId}-title`}>
      <div className="unifilar-header">
        <div aria-live="polite"><h2 id={`${detailsId}-title`}>{floor.nombre}</h2>
          {floor.detalle && <p>{floor.detalle}</p>}
          {floorSpend !== null && <p>Gasto estimado del nivel <strong>{formatInfrastructureSpend(floorSpend)}</strong></p>}</div>
        <div className="flex flex-wrap items-center gap-3">
          {floor.tableros.length > 0 && <label className="inventory-picker">Tablero
            <select value={board?.id} onChange={event => { setBoard(event.target.value); setLine(undefined); setHover(undefined); }}>
              {floor.tableros.map(row => <option key={row.id} value={row.id}>{row.codigo}</option>)}
            </select>
          </label>}
          {onOpenZoom && <button type="button" className="approval-button inline-flex items-center gap-1.5" onClick={onOpenZoom}>
            <Maximize2 size={14} aria-hidden="true"/>Zoom y Mapa de Calor
          </button>}
        </div>
      </div>
      <div className="cad-split">
        <div className="cad-lines">
          <h3>Circuitos del tablero ({connections.length})</h3>
          {connections.length === 0 && <p>Este nivel aún no tiene circuitos vinculados.</p>}
          {connections.map(line => <button type="button" key={line.id} aria-pressed={active?.id === line.id}
            onPointerEnter={event => { if (event.pointerType !== "touch") setHover(line.id); }}
            onPointerLeave={() => setHover(undefined)} onFocus={() => setHover(line.id)} onBlur={() => setHover(undefined)}
            onClick={() => setLine(line.id)}>
            <small>{line.codigo}</small><strong>{line.nombre}</strong>
            <span>{line.categoria === "reserva" ? "Reserva" : amount(data, line.meter_code)}</span>
            {line.categoria !== "reserva" && line.capacidad_plano?.potencia_kw !== undefined &&
              <span>Diseño: {formatDesignPower(line.capacidad_plano.potencia_kw)}</span>}
          </button>)}
          {assigned.length > 0 && <p>{assigned.length} {assigned.length === 1 ? "elemento asignado" : "elementos asignados"} en revisión.</p>}
        </div>
        <div className="cad-map-column">
          {active && <aside className="cad-impact" aria-live="polite">
            <AlertTriangle size={20} aria-hidden="true"/>
            <div><h3>¿Qué pasa si apago {active.codigo}?</h3>
              {active.categoria === "reserva" ? <p>El plano indica que esta salida está en reserva.</p>
                : affected.size ? <><p>Según el plano, podrían quedar sin energía:</p>
                  <ul>{[...affected].map(area => <li key={area}>{area}</li>)}</ul></>
                : <p>Las áreas afectadas están por confirmar. El plano identifica el destino como {active.nombre}.</p>}
              {active.contexto && <p>{active.contexto}</p>}
              {active.categoria !== "reserva" && <p>Gasto estimado del período <strong>{amount(data, active.meter_code)}</strong></p>}
              {active.categoria !== "reserva" && activePower !== undefined && <p>Potencia de diseño <strong>{formatDesignPower(activePower)}</strong>
                {designCost !== null && <> · 1 h a plena carga <strong>≈ {formatInfrastructureSpend(designCost)}</strong></>}
              </p>}
            </div>
          </aside>}
          <FloorDiagram floor={floor} board={board} connections={connections} selected={active} data={data}/>
        </div>
      </div>
    </section>;
}

const pageSize = 10;
function ReviewQueue({
  document,
  site,
  focusedPendingId,
  onSave,
}: {
  document: CadExecutive;
  site: string;
  focusedPendingId?: string | null;
  onSave: (value: CadExecutive) => void;
}) {
  const [assigned, setAssigned] = useState(false);
  const [page, setPage] = useState(0);
  const [edit, setEdit] = useState<string | undefined>(focusedPendingId ?? undefined);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const pending = document.por_revisar.filter(item => Boolean(item.asignacion) === assigned);
  const pages = Math.max(1, Math.ceil(pending.length / pageSize));
  const focusedIdx = focusedPendingId && !assigned ? pending.findIndex(item => item.id === focusedPendingId) : -1;
  const current = focusedIdx >= 0 && edit === focusedPendingId ? Math.floor(focusedIdx / pageSize) : Math.min(page, pages - 1);
  const floors = document.pisos.filter(floor => floor.id !== "sin-piso");
  return <section className="evidence-panel cad-review" aria-labelledby="cad-review-heading">
    <div className="unifilar-header">
      <div><h2 id="cad-review-heading">Por revisar</h2><p>Ubica los rótulos que el plano deja sin una asignación clara.</p></div>
      <div className="unifilar-filter" role="group" aria-label="Estado de revisión">
        {[false, true].map(value => <button key={String(value)} type="button" aria-pressed={assigned === value}
          disabled={busy} onClick={() => { setAssigned(value); setPage(0); setEdit(undefined); setError(""); }}>
          {value ? "Asignados" : "Pendientes"}
        </button>)}
      </div>
    </div>
    {pending.length === 0 && <p>No hay elementos en esta vista.</p>}
    <ul>{pending.slice(current * pageSize, (current + 1) * pageSize).map(item => <li key={item.id}>
      <div className="cad-review-row"><div>
        <strong>{item.texto}</strong><p>{item.motivo}</p>
        {item.coordenadas.x !== null && item.coordenadas.y !== null &&
          <small>X {item.coordenadas.x.toFixed(2)} · Y {item.coordenadas.y.toFixed(2)}</small>}
        {item.asignacion && <p>{[document.pisos.find(row => row.id === item.asignacion?.piso_id)?.nombre,
          document.tableros.find(row => row.id === item.asignacion?.tablero_id)?.codigo].filter(Boolean).join(" · ")}</p>}
      </div>
        <button type="button" className="simple-link" disabled={busy} aria-expanded={edit === item.id}
          onClick={() => { setEdit(edit === item.id ? undefined : item.id); setError(""); }}>
          {item.asignacion ? "Editar" : "Asignar"}
        </button>
      </div>
      {edit === item.id && <form className="cad-review-form" onSubmit={async event => {
        event.preventDefault();
        if (busy) return;
        const fields = new FormData(event.currentTarget);
        const floor = String(fields.get("floor") ?? "");
        const name = String(fields.get("name") ?? "").trim();
        const board = String(fields.get("board") ?? "");
        if (floor && name) { setError("Selecciona un piso o escribe uno nuevo."); return; }
        if (!floor && !name && !board) { setError("Indica un piso o un tablero."); return; }
        setBusy(true);
        setError("");
        try {
          onSave(await assignCadElement(site, item.id, { piso_id: floor || null, piso_nombre: name || null, tablero_id: board || null }));
          setEdit(undefined);
        } catch (failure) {
          setError(failure instanceof Error ? failure.message : "No se pudo guardar la asignación.");
        } finally {
          setBusy(false);
        }
      }}>
        <label>Piso<select name="floor" defaultValue={item.asignacion?.piso_id ?? ""}><option value="">Seleccionar</option>
          {floors.map(floor => <option key={floor.id} value={floor.id}>{floor.nombre}</option>)}
        </select></label>
        <label>O escribe un piso nuevo<input name="name" maxLength={65} placeholder="Ej. Piso 2"/></label>
        <label>Tablero<select name="board" defaultValue={item.asignacion?.tablero_id ?? item.tablero_id ?? ""}><option value="">Seleccionar</option>
          {document.tableros.map(board => <option key={board.id} value={board.id}>{board.codigo}</option>)}
        </select></label>
        <button type="submit" className="primary-action" disabled={busy}>{busy ? "Guardando…" : "Guardar asignación"}</button>
        {error && <p role="alert">{error}</p>}
      </form>}
    </li>)}</ul>
    {pages > 1 && <div className="cad-pagination">
      <button type="button" className="simple-link" disabled={current === 0 || busy} onClick={() => { setPage(current - 1); setEdit(undefined); }}>Anterior</button>
      <span>Página {current + 1} de {pages}</span>
      <button type="button" className="simple-link" disabled={current === pages - 1 || busy} onClick={() => { setPage(current + 1); setEdit(undefined); }}>Siguiente</button>
    </div>}
  </section>;
}

export function ExecutiveInfrastructure({ topology, data }: { topology: SiteUnifilar & { executive: CadExecutive }; data: DashboardPayload }) {
  const [view, setView] = useState<"floor" | "distribution" | "review">("floor");
  const [edited, setEdited] = useState<CadExecutive>();
  const [downloadError, setDownloadError] = useState("");
  const [zoomOpen, setZoomOpen] = useState(false);
  const [selectedLevelId, setSelectedLevelId] = useState<string>("nivel:2");
  const [selectedBoardId, setSelectedBoardId] = useState<string | null>(null);
  const [selectedCircuitId, setSelectedCircuitId] = useState<string | null>(null);
  const [focusedPendingId, setFocusedPendingId] = useState<string | null>(null);
  const document = edited ?? topology.executive;
  const audit = document.metricas_auditoria;
  const rack = useMemo(() => buildRackFromCad(document, data), [document, data]);
  const effectiveLevelId = rack.levels.some((l) => l.id === selectedLevelId)
    ? selectedLevelId
    : rack.levels.find((l) => l.id === "nivel:1")?.id ?? rack.levels[0]?.id ?? "";

  return <div className="space-y-4">
    <section className="evidence-panel cad-audit" aria-labelledby="cad-audit-title">
      <div className="unifilar-header">
        <div><h2 id="cad-audit-title">{document.resumen_gerencial.titulo}</h2><p>{document.resumen_gerencial.descripcion}</p>
          {document.resumen_gerencial.contexto && <p>{document.resumen_gerencial.contexto}</p>}</div>
        <button type="button" className="simple-link" onClick={async () => {
          try {
            setDownloadError("");
            const file = await fetchProtectedAsset(`/api/sites/${encodeURIComponent(data.site_id)}/cad/evidence`);
            const url = URL.createObjectURL(file);
            const link = window.document.createElement("a");
            link.href = url;
            link.download = "evidencia-cad.json.gz";
            link.click();
            window.setTimeout(() => URL.revokeObjectURL(url), 1000);
          } catch {
            setDownloadError("No pudimos descargar la evidencia del plano.");
          }
        }}>Descargar evidencia CAD</button>
      </div>
      {downloadError && <p role="status">{downloadError}</p>}
      <dl>
        <div><dt>Tableros detectados</dt><dd>{audit.total_tableros}</dd></div>
        <div><dt>Circuitos activos según el plano</dt><dd>{audit.circuitos_activos}</dd></div>
        <div><dt>En reserva</dt><dd>{audit.circuitos_reserva}</dd>
          {!!audit.reservas_sin_tablero && <small>{audit.reservas_sin_tablero} rótulos sin tablero vinculado</small>}</div>
        <div><dt>Conexiones identificadas</dt><dd>{audit.porcentaje_identificadas === null ? "—" : `${audit.porcentaje_identificadas}%`}</dd>
          <small>{audit.porcentaje_por_revisar === null ? "Sin elementos evaluados" : `${audit.porcentaje_por_revisar}% por revisar`}</small></div>
      </dl>
    </section>

    <NodeLocatorBar
      rack={rack}
      onJumpToLocation={({ levelId, boardId, circuitId, openZoom }) => {
        setView("floor");
        setSelectedLevelId(levelId);
        setSelectedBoardId(boardId ?? null);
        setSelectedCircuitId(circuitId ?? null);
        if (openZoom) setZoomOpen(true);
      }}
      onJumpToPending={(pendingId) => {
        setFocusedPendingId(pendingId);
        setView("review");
      }}
    />

    <div className="unifilar-filter inventory-switch" role="group" aria-label="Vista de infraestructura">
      <button type="button" aria-pressed={view === "floor"} onClick={() => setView("floor")}>Por nivel</button>
      <button type="button" aria-pressed={view === "distribution"} onClick={() => setView("distribution")}>Distribución eléctrica</button>
      <button type="button" aria-pressed={view === "review"} onClick={() => setView("review")}>Por revisar <span>{audit.por_revisar}</span></button>
    </div>
    {view === "floor" && <>
      <IsometricBuilding
        rack={rack}
        activeLevelId={effectiveLevelId}
        onSelectLevel={(level) => {
          setSelectedLevelId(level.id);
          setSelectedBoardId(null);
          setSelectedCircuitId(null);
        }}
        onOpenZoom={(level) => {
          setSelectedLevelId(level.id);
          setZoomOpen(true);
        }}
      />
      <ByFloor
        key={`${effectiveLevelId}/${selectedBoardId ?? ""}/${selectedCircuitId ?? ""}`}
        document={document}
        data={data}
        externalFloorId={effectiveLevelId}
        externalBoardId={selectedBoardId ?? undefined}
        externalLineId={selectedCircuitId ?? undefined}
        onOpenZoom={() => setZoomOpen(true)}
      />
      <FloorZoomModal
        open={zoomOpen}
        rack={rack}
        selectedLevelId={effectiveLevelId}
        initialBoardId={selectedBoardId}
        initialCircuitId={selectedCircuitId}
        onSelectLevelId={(id) => {
          setSelectedLevelId(id);
          setSelectedBoardId(null);
          setSelectedCircuitId(null);
        }}
        onOpenReview={() => setView("review")}
        onClose={() => setZoomOpen(false)}
      />
    </>}
    {view === "distribution" && <SingleLineExplorer topology={topology} data={data}/>}
    {view === "review" && <ReviewQueue key={focusedPendingId ?? "review"} document={document} site={data.site_id} focusedPendingId={focusedPendingId} onSave={setEdited}/>}
  </div>;
}
