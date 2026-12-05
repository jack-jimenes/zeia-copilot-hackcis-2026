import { useEffect, useId, useMemo, useRef, useState } from "react";
import { AlertTriangle, Cable, ChartNoAxesCombined, Clock3, Layers3, Route, ScanLine, SlidersHorizontal, Wallet } from "lucide-react";
import { assignCadElement, fetchProtectedAsset } from "@/lib/api";
import { buildExecutiveSpend, formatInfrastructureSpend, isInfrastructureCircuit, isInfrastructureFloor, type InfrastructureMatcher } from "@/lib/infrastructure";
import type { CadBoard, CadCategory, CadExecutive, DashboardPayload, SiteUnifilar } from "@/lib/types";
import { CadFloorPlan } from "./CadFloorPlan";
import { BuildingTwin, TwinFloorRail, type TwinLevel } from "./BuildingTwin";
import { FloorZoomModal } from "./FloorZoomModal";
import { startInfrastructureTour } from "./GuidedTour";
import { NodeLocatorBar } from "./NodeLocatorBar";
import { SingleLineExplorer } from "./SingleLineExplorer";
import { ZeiaLoading } from "./ZeiaLoading";
import { buildRackFromCad } from "./iso/rackModel";

const categoryNames: Record<CadCategory, string> = {
  climatizacion: "Climatización", iluminacion: "Iluminación", emergencia: "Iluminación de emergencia",
  tomas: "Tomacorrientes y oficinas", fuerza: "Fuerza y bombas", seguridad: "Seguridad y comunicaciones", reserva: "Reserva",
};

function friendlyName(name: string, category?: CadCategory | null) {
  const clean = name.replace(/\b(?:T(?:TA|[DGFAEP][A-Z]{0,3})\s*-\s*[A-Z0-9]+(?:-[A-Z0-9]+)*|(?:AA|UMA)-\d[\w-]*|\d+x\d+(?:[.,]\d+)?\s*A)\b/gi, "")
    .replace(/\(\s*\)|[·:;\s-]+$/g, "").trim();
  return clean || (category ? categoryNames[category] : "Alimentación eléctrica");
}

function boardName(board: CadBoard) {
  const known: Record<string, string> = {
    tgtr1: "Suministro de tienda", tgetr1: "Suministro de emergencia", tdfe: "Equipos de emergencia",
    tgtr2: "Suministro de climatización", ttatr1: "Acometida principal",
    tfbahp: "Bombas primarias de climatización", tfbahs: "Bombas secundarias de climatización",
    tfumas1: "Manejadora de aire 1", tfumas2: "Manejadora de aire 2", tfvm: "Ventilación mecánica",
  };
  const code = board.codigo.toLowerCase().replace(/[^a-z0-9]/g, "");
  if (known[code]) return known[code];
  if (/^tda[1-4]$/.test(code)) return `Iluminación del piso ${code.at(-1)}`;
  return board.nombre === "Tablero" ? "Tablero de distribución" : friendlyName(board.nombre);
}


const pageSize = 10;
function ReviewQueue({
  document,
  site,
  technical,
  focusedPendingId,
  onSave,
}: {
  document: CadExecutive;
  site: string;
  technical: boolean;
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
        <strong>{technical ? item.texto : friendlyName(item.texto.replace(/^C\s*-?\s*\d+\b/i, ""))}</strong><p>{item.motivo}</p>
        {technical && item.coordenadas.x !== null && item.coordenadas.y !== null &&
          <small>X {item.coordenadas.x.toFixed(2)} · Y {item.coordenadas.y.toFixed(2)}</small>}
        {item.asignacion && <p>{[document.pisos.find(row => row.id === item.asignacion?.piso_id)?.nombre,
          document.tableros.filter(row => row.id === item.asignacion?.tablero_id)
            .map(row => technical ? row.codigo : boardName(row))[0]].filter(Boolean).join(" · ")}</p>}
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
          {document.tableros.map(board => <option key={board.id} value={board.id}>{technical ? board.codigo : boardName(board)}</option>)}
        </select></label>
        <button type="submit" className="primary-action" disabled={busy}>Guardar asignación</button>
        {busy && <ZeiaLoading layout="inline" title="Guardando la asignación…"/>}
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

export function ExecutiveInfrastructure({ topology, data, focusCircuit, focusFloorLabel, matchSystem }: {
  topology: SiteUnifilar & { executive: CadExecutive }; data: DashboardPayload; focusCircuit?: string;
  focusFloorLabel?: string; matchSystem?: InfrastructureMatcher;
}) {
  const referenceFloor = topology.executive.pisos.find(level => {
    const levelNumber = level.id.match(/^nivel:(-?\d+)$/)?.[1];
    return isInfrastructureFloor(focusFloorLabel, level.nombre, levelNumber === undefined ? undefined : Number(levelNumber));
  });
  const levels = referenceFloor ? [referenceFloor] : topology.executive.pisos;
  const areas = focusCircuit ? levels.flatMap(level =>
    level.areas.filter(area => isInfrastructureCircuit(focusCircuit, area.meter_code)).map(area => ({ floor: level.id, area: area.id }))) : [];
  const boards = focusCircuit && !areas.length ? levels.flatMap(level =>
    level.tableros.filter(board => isInfrastructureCircuit(focusCircuit, board.meter_code ?? board.codigo)).map(board => ({ floor: level.id, id: board.id }))) : [];
  const lines = focusCircuit && !areas.length && !boards.length ? levels.flatMap(level =>
    topology.executive.conexiones_identificadas.filter(line => line.categoria !== "reserva" && isInfrastructureCircuit(focusCircuit, line.meter_code ?? line.codigo) && line.pisos_ids.includes(level.id))
      .map(line => ({ floor: level.id, id: line.id }))) : [];
  const areaFocus = areas.length === 1 ? areas[0] : undefined;
  const boardFocus = boards.length === 1 ? boards[0] : undefined;
  const lineFocus = lines.length === 1 ? lines[0] : undefined;
  const [view, setView] = useState<"floor" | "distribution" | "review">("floor");
  const [technical, setTechnical] = useState(false);
  const [edited, setEdited] = useState<CadExecutive>();
  const [downloadError, setDownloadError] = useState("");
  const [downloading, setDownloading] = useState(false);
  const [zoomOpen, setZoomOpen] = useState(false);
  const [referenceRate, setReferenceRate] = useState("");
  const [selectedLevelId, setSelectedLevelId] = useState(areaFocus?.floor ?? boardFocus?.floor ?? lineFocus?.floor ?? referenceFloor?.id);
  const [selectedBoardId, setSelectedBoardId] = useState(boardFocus?.id);
  const [selectedEquipmentId, setSelectedEquipmentId] = useState(areaFocus?.area);
  const [selectedCircuitId, setSelectedCircuitId] = useState(lineFocus?.id);
  const [focusedPendingId, setFocusedPendingId] = useState<string | null>(null);
  const detailStart = useRef<HTMLDivElement>(null);
  const pickerId = useId();
  const detailId = useId();
  const document = edited ?? topology.executive;
  const matchingFloors = matchSystem ? document.pisos.filter(level =>
    level.areas.some(area => matchSystem(area.categoria, area.meter_code))
    || level.tableros.some(board => matchSystem(null, board.meter_code ?? board.codigo))
    || document.conexiones_identificadas.some(line => line.categoria !== "reserva" && line.pisos_ids.includes(level.id)
      && matchSystem(line.categoria, line.meter_code ?? line.codigo))) : [];
  const audit = document.metricas_auditoria;
  const rack = useMemo(() => buildRackFromCad(document, data), [document, data]);
  const costs = useMemo(() => buildExecutiveSpend(document, data, Number(referenceRate)), [document, data, referenceRate]);
  function money(value: number | null | undefined, unit = "") {
    return value == null ? costs.missingCostLabel : `${formatInfrastructureSpend(value)}${unit}`;
  }
  const floor = document.pisos.find(level => level.id === selectedLevelId)
    ?? matchingFloors.find(level => level.id !== "sin-piso")
    ?? matchingFloors[0]
    ?? document.pisos.find(level => level.id === "nivel:1" && level.areas.length > 0)
    ?? document.pisos.find(level => level.areas.length > 0)
    ?? document.pisos.find(level => level.id === "nivel:1")
    ?? document.pisos[0];
  const quality = data.historical_power_quality;
  const hasRisk = quality && (quality.voltage_intervals_above_reference > 0 || (quality.current_intervals_above_reference ?? 0) > 0);

  useEffect(() => {
    if (!focusFloorLabel) return;
    const frame = requestAnimationFrame(() => detailStart.current?.focus());
    return () => cancelAnimationFrame(frame);
  }, [focusFloorLabel]);

  const twinLevels: TwinLevel[] = document.pisos.map(level => {
    const total = costs.floors.get(level.id);
    return { floor: level, monthly: total?.spend?.monthly ?? null, reserves: total?.reserves ?? 0 };
  });

  function chooseFloor(id: string) {
    openFloor(id);
    if (window.matchMedia("(max-width: 1100px)").matches) {
      requestAnimationFrame(() => {
        detailStart.current?.scrollIntoView({ behavior: "smooth", block: "start" });
        detailStart.current?.focus({ preventScroll: true });
      });
    }
  }

  function openFloor(id: string, board?: string | null, line?: string | null) {
    setView("floor");
    setSelectedLevelId(id);
    setSelectedBoardId(board ?? undefined);
    setSelectedEquipmentId(undefined);
    setSelectedCircuitId(line ?? undefined);
  }

  return <div className="cad-infrastructure">
    {matchSystem && !matchingFloors.length && <p className="status-note" role="status">
      El plano aún no identifica equipos o circuitos para este sistema.
    </p>}
    <section className="evidence-panel cad-audit" aria-labelledby="cad-audit-title">
      <div className="cad-audit-heading">
        <div>
          <span className="cad-audit-label"><ScanLine size={16} aria-hidden="true"/> Plano interactivo</span>
          <h2 id="cad-audit-title">{document.resumen_gerencial.titulo}</h2>
          <p>Explora los niveles del edificio y el gasto de sus equipos.</p>
        </div>
        <div className="cad-audit-actions">
        <button type="button" className="cad-tech-toggle cad-tour-button" onClick={() => {
          setView("floor");
          requestAnimationFrame(() => startInfrastructureTour());
        }}><Route size={17} aria-hidden="true"/> Recorrido guiado</button>
        <button type="button" className="cad-tech-toggle" aria-pressed={technical} onClick={() => {
          setTechnical(!technical);
          if (technical) {
            setZoomOpen(false);
            if (view === "distribution") setView("floor");
          }
        }}><SlidersHorizontal size={17} aria-hidden="true"/> Vista técnica</button>
        </div>
      </div>
      <dl className="cad-audit-metrics" data-tour="cad-metrics">
        <div><dt><Wallet size={16} aria-hidden="true"/> Gasto del período</dt><dd>{money(costs.site?.period)}</dd></div>
        <div><dt><ChartNoAxesCombined size={16} aria-hidden="true"/> Proyección mensual</dt><dd>{money(costs.site?.monthly)}</dd></div>
        <div><dt><Clock3 size={16} aria-hidden="true"/> Costo promedio por hora</dt><dd>{money(costs.site?.hourly, "/h")}</dd></div>
        <div><dt><Cable size={16} aria-hidden="true"/> Líneas disponibles</dt><dd>{audit.circuitos_reserva}</dd>
          {!!audit.reservas_sin_tablero && <small>{audit.reservas_sin_tablero} con ubicación por confirmar</small>}</div>
      </dl>
      {costs.acceptsManualRate && <label className="cad-floor-plan-rate">Tarifa manual para estimar el gasto del período
        <span>S/ <input aria-label="Tarifa manual en soles por kWh" type="number" min="0.0001" step="any"
          value={referenceRate} onChange={event => setReferenceRate(event.currentTarget.value)}/> /kWh</span>
      </label>}
      {technical && <div className="cad-audit-technical"><p>{document.resumen_gerencial.descripcion}</p>
        {document.resumen_gerencial.contexto && <p>{document.resumen_gerencial.contexto}</p>}
        <button type="button" className="simple-link" disabled={downloading} onClick={async () => {
          setDownloading(true);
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
          } finally {
            setDownloading(false);
          }
        }}>Descargar evidencia CAD</button>
        {downloading && <ZeiaLoading layout="inline" title="Preparando la evidencia del plano…"/>}
        {downloadError && <p role="status">{downloadError}</p>}
      </div>}
    </section>
    {quality && (hasRisk || technical) && <aside className="cad-impact cad-quality">
        <AlertTriangle size={20} aria-hidden="true"/>
        <div>
          <h3>{hasRisk ? "Riesgo para los equipos en la acometida" : "Calidad de energía en la acometida"}</h3>
          {hasRisk && <p>En la red normal se detectó distorsión eléctrica elevada que puede sobrecalentar equipos sensibles.</p>}
          {technical && <p>THD máximo en red normal · Tensión {quality.voltage_thd_max_pct ?? "—"}% · Corriente {quality.current_thd_max_pct ?? "—"}%</p>}
        </div>
    </aside>}

    {technical && <NodeLocatorBar
      rack={rack}
      onJumpToLocation={({ levelId, boardId, circuitId, openZoom }) => {
        openFloor(levelId, boardId, circuitId);
        if (openZoom) setZoomOpen(true);
        else requestAnimationFrame(() => detailStart.current?.focus());
      }}
      onJumpToPending={(pendingId) => {
        setFocusedPendingId(pendingId);
        setView("review");
      }}
    />}

    <div className="cad-views" role="group" aria-label="Vista de infraestructura" data-tour="cad-views">
      <button type="button" aria-pressed={view === "floor"} onClick={() => setView("floor")}><Layers3 size={16} aria-hidden="true"/> Por piso</button>
      {technical && <button type="button" aria-pressed={view === "distribution"} onClick={() => setView("distribution")}><Cable size={16} aria-hidden="true"/> Distribución eléctrica</button>}
      <button type="button" aria-pressed={view === "review"} onClick={() => setView("review")}><ScanLine size={16} aria-hidden="true"/> Por revisar <span>{audit.por_revisar}</span></button>
    </div>
    {view === "floor" && <section className="cad-building-overview" aria-labelledby="cad-building-title">
      <h2 id="cad-building-title">Gasto por piso</h2>
      {floor ? <div className="cad-floor-workspace cad-twin-workspace">
        <section className="cad-twin-panel" aria-labelledby={pickerId}>
          <h3 id={pickerId} className="sr-only">Selecciona un piso</h3>
          {!!matchingFloors.length && <p className="status-note" role="status">
            Pisos con coincidencias: {matchingFloors.map(level => level.nombre).join(", ")}.
          </p>}
          <BuildingTwin selected={floor.id} onSelect={chooseFloor} siteMonthly={costs.site?.monthly}
            levels={twinLevels.filter(level => level.floor.id !== "sin-piso")}
            unassigned={twinLevels.find(level => level.floor.id === "sin-piso")}/>
          <TwinFloorRail levels={twinLevels} selected={floor.id} onSelect={chooseFloor} controls={detailId}
            missingLabel={costs.missingCostLabel}/>
        </section>
        <div id={detailId} className="cad-floor-selected" role="region" aria-label={`Detalle de ${floor.nombre}`} data-tour="cad-floor-detail"
          tabIndex={-1} ref={detailStart}>
          <span className="sr-only" role="status">{floor.nombre}</span>
          {!!matchingFloors.length && !matchingFloors.includes(floor) && <p className="status-note" role="status">
            Este piso aún no tiene equipos o circuitos identificados para este sistema.
          </p>}
          <CadFloorPlan key={`${floor.id}/${selectedBoardId ?? ""}/${selectedCircuitId ?? ""}/${selectedEquipmentId ?? ""}`} document={document} floor={floor}
            costs={costs} technical={technical} initialBoardId={selectedBoardId} initialLineId={selectedCircuitId}
            initialEquipmentId={selectedEquipmentId} focusCircuit={areaFocus || boardFocus || lineFocus ? focusCircuit : undefined}
            matchSystem={matchingFloors.includes(floor) ? matchSystem : undefined}
            onOpenZoom={() => setZoomOpen(true)}/>
        </div>
      </div> : <p className="evidence-panel">El plano aún no registra pisos para recorrer.</p>}
    </section>}
    {view === "floor" && technical && floor && <FloorZoomModal
      open={zoomOpen}
      rack={rack}
      selectedLevelId={floor.id}
      initialBoardId={selectedBoardId ?? null}
      initialCircuitId={selectedCircuitId ?? null}
      onSelectLevelId={id => openFloor(id)}
      onOpenReview={() => { setZoomOpen(false); setView("review"); }}
      onClose={() => setZoomOpen(false)}
    />}
    {view === "distribution" && technical && <SingleLineExplorer topology={topology} data={data}/>}
    {view === "review" && <ReviewQueue key={focusedPendingId ?? "review"} document={document} site={data.site_id}
      focusedPendingId={focusedPendingId} onSave={setEdited} technical={technical}/>}
  </div>;
}
