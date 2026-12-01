import { useEffect, useRef, useState } from "react";
import { ArrowDownRight, ArrowRight, CircleHelp, CircuitBoard, Download, Droplets, Fan, Lightbulb, Plug, Snowflake, Zap } from "lucide-react";
import { fetchProtectedAsset } from "@/lib/api";
import { billedEnergyRate, estimatedSpend, formatDesignPower, formatInfrastructureSpend, liveEnergyRate, unavailableSpend } from "@/lib/infrastructure";
import type { DashboardPayload, SiteUnifilar } from "@/lib/types";

const sortCodes = new Intl.Collator("es-PE", { numeric: true, sensitivity: "base" });

function meterKey(code: string) {
  return code.toLowerCase().normalize("NFKD").replace(/[^a-z0-9]/g, "");
}

function destinationIcon(title: string, isBoard: boolean, pending: boolean) {
  if (pending) return { Icon: CircleHelp, tone: "pending" };
  if (/climatiza|acondicionado|chiller|refriger/i.test(title)) return { Icon: Snowflake, tone: "climate" };
  if (/ilumina|alumbra|luces/i.test(title)) return { Icon: Lightbulb, tone: "light" };
  if (/bomb/i.test(title)) return { Icon: Droplets, tone: "water" };
  if (/ventila|extractor/i.test(title)) return { Icon: Fan, tone: "climate" };
  if (isBoard) return { Icon: CircuitBoard, tone: "board" };
  return { Icon: Plug, tone: "power" };
}

export function SingleLineExplorer({ topology, data }: { topology: SiteUnifilar; data: DashboardPayload }) {
  const [boardId, setBoardId] = useState<string>();
  const [outletId, setOutletId] = useState<string>();
  const [review, setReview] = useState(false);
  const [download, setDownload] = useState<{ url?: string; error?: string }>();
  const detailRef = useRef<HTMLElement>(null);
  const boardRef = useRef<HTMLSelectElement>(null);
  const { boards, outlets, format } = topology;
  const byId = new Map(boards.map(board => [board.id, board]));
  const byDestinationCode = new Map<string, number>();
  for (const outlet of outlets) {
    const target = byId.get(outlet.downstream_board_id ?? "");
    if (target) {
      const code = meterKey(target.code);
      byDestinationCode.set(code, (byDestinationCode.get(code) ?? 0) + 1);
    }
  }
  function meterFor(outlet: SiteUnifilar["outlets"][number]) {
    if (outlet.meter_code) return outlet.meter_code;
    const target = byId.get(outlet.downstream_board_id ?? "");
    const code = target ? meterKey(target.code) : "";
    return byDestinationCode.get(code) === 1 ? code : undefined;
  }
  const sources = new Set(outlets.flatMap(outlet => outlet.board_id ?? []));
  const incoming = new Set(outlets.flatMap(outlet => outlet.downstream_board_id ?? []));
  const boardOptions = boards.filter(board => sources.has(board.id)).sort((a, b) => sortCodes.compare(a.code, b.code));
  const board = byId.get(boardId ?? "") ?? boardOptions.find(option => !incoming.has(option.id)) ?? boardOptions[0];
  const attached = outlets.filter(outlet => outlet.board_id === board?.id);
  const confirmed = attached.filter(outlet => outlet.status !== "pending");
  const pending = outlets.filter(outlet => !outlet.board_id || (outlet.board_id === board?.id && outlet.status === "pending"));
  const showingReview = pending.length > 0 && (review || !confirmed.length);
  const visible = (showingReview ? pending : confirmed).sort((a, b) => sortCodes.compare(a.code, b.code));
  const selected = visible.find(outlet => outlet.id === outletId) ?? visible[0];
  const destination = byId.get(selected?.downstream_board_id ?? "");
  const destinationOnly = destination && !selected?.load && !destination.use;
  const path = data.plan_asset_url;
  const meter = selected ? meterFor(selected) : undefined;
  const historical = meter ? data.historical_circuit_metrics?.[meter] : undefined;
  const live = meter ? data.floors.flatMap(floor => floor.live?.readings ?? [])
    .find(reading => reading.normalized_code === meter) : undefined;
  const rate = billedEnergyRate(data);
  const cost = estimatedSpend(rate, historical?.energy_kwh);
  const designPower = selected?.capacidad_plano?.potencia_kw;
  const designCost = estimatedSpend(rate, designPower);
  const pace = estimatedSpend(liveEnergyRate(data), live?.active_kw);

  useEffect(() => {
    if (!path) return;
    const controller = new AbortController();
    let url: string | undefined;
    fetchProtectedAsset(path, controller.signal).then(blob => {
      if (controller.signal.aborted) return;
      url = URL.createObjectURL(blob);
      setDownload({ url });
    }).catch(() => {
      if (!controller.signal.aborted) setDownload({ error: "El archivo original no está disponible." });
    });
    return () => {
      controller.abort();
      if (url) URL.revokeObjectURL(url);
    };
  }, [path]);

  function changeBoard(id: string) {
    setBoardId(id);
    setOutletId(undefined);
    setReview(false);
  }

  function selectOutlet(id: string) {
    setOutletId(id);
    if (window.matchMedia("(max-width: 760px)").matches) {
      detailRef.current?.scrollIntoView({ block: "start" });
    }
  }

  function nodeTitle(outlet: SiteUnifilar["outlets"][number]) {
    const target = byId.get(outlet.downstream_board_id ?? "");
    return (outlet.load?.split(" · ")[0] ?? target?.use ?? (target ? "Tablero" : "Destino por confirmar"))
      .replace(/^chiller\s*(\d+)$/i, "Chiller $1").replace(/^reserva$/i, "Reserva")
      .replace(/^cargador$/i, "Cargador").replace(/^resistencia$/i, "Resistencia");
  }

  return <section className="evidence-panel unifilar-explorer" aria-labelledby="unifilar-heading">
    <header className="unifilar-header">
      <div>
        <h2 id="unifilar-heading">Mapa de distribución eléctrica</h2>
        <p>Selecciona una rama para ver qué alimenta.</p>
      </div>
      {download?.url && <a href={download.url} download={`unifilar.${format}`} className="simple-link">
        <Download size={16} aria-hidden="true"/>Descargar plano original
      </a>}
      {download?.error && <p role="status">{download.error}</p>}
    </header>
    {topology.partial && <p className="unifilar-notice" role="status">
      El dibujo supera el alcance del trazado automático. Se muestran las ramas que se pudieron identificar.
    </p>}
    <div className="unifilar-toolbar">
      {board && <label>
        <span>Tablero</span>
        <select ref={boardRef} value={board.id} onChange={event => changeBoard(event.target.value)}>
          {boardOptions.map(option => <option key={option.id} value={option.id}>
            {option.code}{option.use ? ` · ${option.use}` : ""}
          </option>)}
        </select>
      </label>}
      {confirmed.length > 0 && pending.length > 0 && <div className="unifilar-filter" role="group" aria-label="Ramas mostradas">
        <button type="button" aria-pressed={!showingReview} onClick={() => setReview(false)}>
          Identificadas <span>{confirmed.length}</span>
        </button>
        <button type="button" aria-pressed={showingReview} onClick={() => setReview(true)}>
          Por revisar <span>{pending.length}</span>
        </button>
      </div>}
    </div>
    {visible.length > 0 ? <div className="unifilar-workspace">
      <div className="unifilar-canvas">
        <div className="unifilar-hub">
          <span className="unifilar-hub-icon">{showingReview ? <CircleHelp size={22}/> : <Zap size={22}/>}</span>
          <div>
            <small>{showingReview ? "Revisión" : "Tablero seleccionado"}</small>
            <strong>{showingReview ? "Ramas por confirmar" : board?.code}</strong>
          </div>
        </div>
        <ul className="unifilar-branches" aria-label={showingReview ? "Ramas por confirmar" : `Salidas de ${board?.code}`}>
          {visible.map(outlet => {
            const target = byId.get(outlet.downstream_board_id ?? "");
            const title = nodeTitle(outlet);
            const { Icon, tone } = destinationIcon(title, Boolean(target), outlet.status === "pending");
            const key = meterFor(outlet);
            const energy = key ? data.historical_circuit_metrics?.[key]?.energy_kwh : undefined;
            const spend = estimatedSpend(rate, energy);
            return <li key={outlet.id}>
              <button type="button" className={`unifilar-node tone-${tone}`} aria-pressed={selected?.id === outlet.id}
                onClick={() => selectOutlet(outlet.id)}>
                <span className="unifilar-node-top"><span className="unifilar-node-icon"><Icon size={19} aria-hidden="true"/></span>
                  <span className="unifilar-code">{outlet.code}</span></span>
                <strong>{title}</strong>
                {target && <small>{target.code}</small>}
                {!target && outlet.load?.includes(" · ") && <small>{outlet.load.split(" · ")[1]}</small>}
                {outlet.status !== "pending" && <span className="unifilar-node-cost">
                  {spend === null ? unavailableSpend(rate, energy) : formatInfrastructureSpend(spend)}
                </span>}
              </button>
            </li>;
          })}
        </ul>
      </div>
      {selected && <aside className="unifilar-detail" ref={detailRef} aria-labelledby="branch-heading">
        <div aria-live="polite">
          <div className="unifilar-route">
            <span>{byId.get(selected.board_id ?? "")?.code ?? "Tablero por confirmar"}</span>
            <ArrowRight size={14} aria-hidden="true"/><span>{selected.code}</span>
          </div>
          <h3 id="branch-heading">{destinationOnly ? `Alimenta el tablero ${destination.code}` : nodeTitle(selected)}</h3>
          {destinationOnly && <p>El uso de ese tablero está por confirmar.</p>}
          {selected.status === "pending" && !destinationOnly && <p className="unifilar-pending">
            Consulta a mantenimiento para confirmar qué alimenta esta línea.
          </p>}
        </div>
        {destination && !destinationOnly && <div className="unifilar-target">
          <CircuitBoard size={18} aria-hidden="true"/>
          <div><small>Tablero de destino</small><strong>{destination.code}</strong></div>
        </div>}
        {destination && sources.has(destination.id) && <button type="button" className="simple-link unifilar-drill"
          onClick={() => {
            changeBoard(destination.id);
            boardRef.current?.focus();
          }}>
          Abrir subtablero <ArrowDownRight size={16} aria-hidden="true"/>
        </button>}
        {selected.load?.includes(" · ") && <p>Equipo <strong>{selected.load.split(" · ")[1]}</strong></p>}
        {selected.status !== "pending" && <dl className="unifilar-readings">
          <div><dt>Gasto estimado del período</dt><dd>{cost === null ? unavailableSpend(rate, historical?.energy_kwh) : formatInfrastructureSpend(cost)}</dd></div>
          {designPower !== undefined && <div><dt>Potencia de diseño</dt><dd>{formatDesignPower(designPower)}</dd></div>}
          {designCost !== null && <div><dt>1 h a plena carga</dt><dd>≈ {formatInfrastructureSpend(designCost)}</dd></div>}
          {pace !== null && <div><dt>Al ritmo de la última lectura</dt><dd>{formatInfrastructureSpend(pace)} por hora</dd></div>}
        </dl>}
      </aside>}
    </div> : <p className="unifilar-notice" role="status">
      {boards.length ? "Se detectaron tableros. Sus salidas aún requieren revisión." :
        "No se reconocieron salidas. Revisa si el dibujo incluye rótulos legibles del unifilar."}
    </p>}
  </section>;
}
