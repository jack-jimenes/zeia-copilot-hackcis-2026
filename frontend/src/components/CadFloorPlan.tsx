import { useEffect, useMemo, useRef, useState } from "react";
import { ArrowUpFromLine, CircuitBoard, Droplets, Lightbulb, Maximize2, Plug, Radio, Snowflake, Zap } from "lucide-react";
import { formatDesignPower, formatInfrastructureSpend, infrastructureSpendLabel, type buildExecutiveSpend, type InfrastructureMatcher } from "@/lib/infrastructure";
import type { CadConnection, CadExecutive, CadFloor } from "@/lib/types";
import { affectedRooms, equipmentName, floorModel, loadCategory, loadLabels, loadTone, type LoadCategory } from "./cadFloorModel";

type Costs = ReturnType<typeof buildExecutiveSpend>;
type FloorModel = ReturnType<typeof floorModel>;
type Selection = { kind: "board" | "category" | "line" | "equipment"; id: string };
type Point = { x: number; y: number };
type BoardPort = { point: Point; rail: number };
const roomMargin = 17;
const aisleWidth = 26;

const loadIcons = {
  climatizacion: Snowflake, fuerza: Droplets, iluminacion: Lightbulb, tomas: Plug,
  emergencia: Lightbulb, seguridad: Radio, general: Zap,
} satisfies Record<LoadCategory, typeof Zap>;

const monthlyMoney = (amount: number) => `${formatInfrastructureSpend(amount)}/mes`;
const percent = new Intl.NumberFormat("es-PE", { maximumFractionDigits: 1 });
const sameSelection = (left: Selection | null, right: Selection) => left?.kind === right.kind && left.id === right.id;

function traceSelection(model: FloorModel, selection: Selection | null) {
  if (!selection) return null;
  const lineIds = new Set<string>();
  const boardIds = new Set<string>();
  const areaIds = new Set<string>();
  const queue: CadConnection[] = [];
  switch (selection.kind) {
    case "line":
      queue.push(...model.lines.filter(line => line.id === selection.id));
      break;
    case "board":
      boardIds.add(selection.id);
      queue.push(...model.lines.filter(line => line.tablero_id === selection.id || line.tablero_destino_id === selection.id));
      break;
    case "equipment":
      areaIds.add(selection.id);
      queue.push(...model.wires.filter(wire => wire.equipment?.id === selection.id).map(wire => wire.line));
      break;
    case "category":
      break;
  }
  // Traverse downstream for a feeder, keeping the drawing and the impact tied to the same circuit tree.
  const floorLines = new Set(model.lines.map(line => line.id));
  for (const line of queue) {
    if (lineIds.has(line.id)) continue;
    lineIds.add(line.id);
    boardIds.add(line.tablero_id);
    if (selection.kind !== "equipment") {
      for (const id of line.areas_ids) areaIds.add(id);
    }
    if (line.tablero_destino_id) {
      boardIds.add(line.tablero_destino_id);
      queue.push(...(model.byBoard.get(line.tablero_destino_id) ?? []).filter(child => floorLines.has(child.id)));
    }
  }
  if (selection.kind === "category") {
    for (const wire of model.wires) {
      if (wire.category !== selection.id) continue;
      lineIds.add(wire.line.id);
      boardIds.add(wire.line.tablero_id);
      if (wire.destination) boardIds.add(wire.destination);
      if (wire.equipment) areaIds.add(wire.equipment.id);
    }
    for (const [, equipment] of model.rooms) {
      for (const area of equipment) {
        if (loadCategory(area.categoria) === selection.id) areaIds.add(area.id);
      }
    }
  }
  return { lineIds, boardIds, areaIds };
}

function traceSystem(model: FloorModel, floor: CadFloor, match: InfrastructureMatcher) {
  const areaIds = new Set(floor.areas.filter(area => match(area.categoria, area.meter_code)).map(area => area.id));
  const boardIds = new Set(floor.tableros.filter(board => match(null, board.meter_code ?? board.codigo)).map(board => board.id));
  const lineIds = new Set<string>();
  const wires = new Set(model.wires.filter(wire => match(wire.category, wire.equipment?.meter_code ?? wire.line.meter_code ?? wire.line.codigo)
    || Boolean(wire.equipment && areaIds.has(wire.equipment.id))));
  for (const line of model.lines) {
    if (match(line.categoria, line.meter_code ?? line.codigo)) boardIds.add(line.tablero_id);
  }
  for (const wire of wires) {
    lineIds.add(wire.line.id);
    boardIds.add(wire.line.tablero_id);
    if (wire.destination) boardIds.add(wire.destination);
    if (wire.equipment) areaIds.add(wire.equipment.id);
  }
  return { areaIds, boardIds, lineIds, wires };
}

function clipped(name: string, available: number, pixelsPerCharacter = 6) {
  const limit = Math.max(5, Math.floor(available / pixelsPerCharacter));
  return name.length <= limit ? name : `${name.slice(0, limit - 1).trimEnd()}…`;
}

function roomTitle(name: string, available: number) {
  const limit = Math.floor(available / 6.5);
  const split = name.lastIndexOf(" ", limit);
  if (name.length <= limit || split < 1) return [clipped(name, available, 6.5)];
  return [name.slice(0, split), clipped(name.slice(split + 1), available, 6.5)];
}

function roundedPath(points: Point[]) {
  const first = points[0];
  const last = points[points.length - 1];
  const toward = (from: Point, to: Point) => {
    const ratio = Math.min(.5, 8 / (Math.hypot(to.x - from.x, to.y - from.y) || 1));
    return `${from.x + (to.x - from.x) * ratio} ${from.y + (to.y - from.y) * ratio}`;
  };
  const bends = points.slice(1, -1).map((point, index) =>
    `L ${toward(point, points[index])} Q ${point.x} ${point.y} ${toward(point, points[index + 2])}`);
  return `M ${first.x} ${first.y} ${bends.join(" ")} L ${last.x} ${last.y}`;
}

function roomCable(source: BoardPort, port: Point, aisle: number, junction: number) {
  return roundedPath([
    source.point, { x: source.rail, y: source.point.y }, { x: source.rail, y: junction },
    { x: aisle, y: junction }, { x: aisle, y: port.y }, port,
  ]);
}

function boardCable(source: BoardPort, target: BoardPort, junction: number) {
  const turns = source.rail === target.rail ? [] : [{ x: source.rail, y: junction }, { x: target.rail, y: junction }];
  return roundedPath([
    source.point, { x: source.rail, y: source.point.y }, ...turns, { x: target.rail, y: target.point.y }, target.point,
  ]);
}

function Diagram({ model, costs, focused, selected, onPreview, onChoose, name, agentTarget, systemTrace }: {
  model: FloorModel;
  costs: Costs;
  focused: Selection | null;
  selected: Selection | null;
  onPreview: (value: Selection | null) => void;
  onChoose: (value: Selection) => void;
  name: string;
  agentTarget?: { kind: "board" | "equipment" | "line"; id: string; code: string };
  systemTrace?: ReturnType<typeof traceSystem>;
}) {
  const viewport = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(360);
  useEffect(() => {
    const element = viewport.current;
    if (!element) return;
    const observer = new ResizeObserver(([entry]) => {
      const measured = Math.floor(entry.contentRect.width);
      if (measured > 0) setWidth(Math.max(216, measured - 2));
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  const active = traceSelection(model, focused) ?? systemTrace;
  const columns = width >= 340 ? 2 : 1;
  const boardColumns = width >= 300 ? 2 : 1;
  const boardWidth = (width - 38 - (boardColumns - 1) * 10) / boardColumns;
  const roomWidth = (width - 2 * roomMargin - (columns - 1) * aisleWidth) / columns;
  const boards = model.boards.map((board, index) => ({
    ...board, x: 19 + index % boardColumns * (boardWidth + 10), y: 36 + Math.floor(index / boardColumns) * 55,
    onLeft: index % boardColumns === 0,
  }));
  const roomStart = boards.length ? 49 + Math.ceil(boards.length / boardColumns) * 55 : 16;
  const roomBottoms = Array<number>(columns).fill(roomStart);
  const roomPorts = new Map<string, Point>();
  const connections = new Map<string, typeof model.wires>();
  const prices = useMemo(() => new Map(model.lines.map(line => [line.id, costs.forLine(line)?.monthly ?? null])), [model, costs]);
  for (const wire of model.wires) {
    if (!wire.equipment) continue;
    const local = connections.get(wire.equipment.id) ?? [];
    local.push(wire);
    connections.set(wire.equipment.id, local);
  }
  const firstPricedWire = new Set<string>();
  const rooms = model.rooms.map(([room, equipment]) => {
    const column = roomBottoms.indexOf(Math.min(...roomBottoms));
    const x = roomMargin + column * (roomWidth + aisleWidth);
    const y = roomBottoms[column];
    const rows = equipment.map((area, index) => {
      const point = { x: x + 19, y: y + 47 + index * 36 };
      roomPorts.set(area.id, { x: columns === 2 && column === 0 ? x + roomWidth : x, y: point.y });
      const priced = connections.get(area.id)?.find(wire => prices.get(wire.line.id) != null && !firstPricedWire.has(wire.line.id));
      if (priced) firstPricedWire.add(priced.line.id);
      return { area, point, priced: priced ? prices.get(priced.line.id) : null };
    });
    const height = 42 + equipment.length * 36;
    roomBottoms[column] += height + 14;
    return { room, x, y, height, rows };
  });
  const boardPorts = new Map<string, BoardPort>(boards.map(board => [board.id, {
    point: { x: board.onLeft ? board.x : board.x + boardWidth, y: board.y + 22 },
    rail: board.onLeft ? 9 : width - 9,
  }]));
  const height = Math.max(...roomBottoms, roomStart + 10);
  const visibleWires = active ? model.wires.flatMap((wire, index) =>
    active.lineIds.has(wire.line.id) && (focused?.kind !== "category" || wire.category === focused.id)
      && (focused?.kind !== "equipment" || wire.equipment?.id === focused.id)
      && (focused || !systemTrace || systemTrace.wires.has(wire))
      ? [{ ...wire, lane: (index % 3 - 1) * 3 }] : []) : [];

  function interactive(value: Selection) {
    return {
      role: "button",
      tabIndex: 0,
      "aria-pressed": sameSelection(selected, value),
      onPointerEnter: (event: React.PointerEvent<SVGGElement>) => { if (event.pointerType !== "touch") onPreview(value); },
      onPointerLeave: () => onPreview(null),
      onFocus: () => onPreview(value),
      onBlur: () => onPreview(null),
      onClick: () => onChoose(value),
      onKeyDown: (event: React.KeyboardEvent<SVGGElement>) => {
        if (event.key !== "Enter" && event.key !== " ") return;
        event.preventDefault();
        onChoose(value);
      },
    };
  }

  return <div ref={viewport} className="cad-blueprint-viewport" tabIndex={0} aria-label={`Recorrer plano de ${name}`}>
    <svg className="cad-blueprint" viewBox={`0 0 ${width} ${height}`} role="group" aria-label={`Plano esquemático de ${name}`}>
      {boards.length > 0 && <g aria-hidden="true">
        <rect className="cad-blueprint-corridor" x="8" y="8" width={width - 16} height={roomStart - 26} rx="6"/>
        <text className="cad-blueprint-corridor-label" x="18" y="26">Pasillo técnico y montantes</text>
      </g>}
      {rooms.map(({ room, x, y, height, rows }) => {
        const lit = active && rows.some(({ area }) => active.areaIds.has(area.id));
        const title = roomTitle(room, roomWidth - 22);
        return <g key={room} aria-hidden="true" className="cad-blueprint-room"
          data-muted={Boolean(active && !lit)} data-highlighted={Boolean(lit)}>
          <rect x={x} y={y} width={roomWidth} height={height} rx="3"/>
          <path d={`M ${x + 5} ${y + 29} V ${y + 5} H ${x + roomWidth - 5}`}/>
          <text x={x + 12} y={y + (title.length === 1 ? 22 : 16)}>
            {title.map((part, index) => <tspan key={index} x={x + 12} dy={index === 0 ? 0 : 13}>{part}</tspan>)}
          </text>
        </g>;
      })}
      {visibleWires.map(({ line, destination, equipment, category, lane }) => {
        const source = boardPorts.get(line.tablero_id);
        const port = equipment ? roomPorts.get(equipment.id) : undefined;
        const target = destination ? boardPorts.get(destination) : undefined;
        if (!source || (!port && !target)) return null;
        const cost = prices.get(line.id);
        const junction = roomStart - 12 + lane;
        const d = target ? boardCable(source, target, junction) : port
          ? roomCable(source, port, (columns === 2 ? width / 2 : 8) + lane, junction) : "";
        const label = [line.nombre, equipment ? equipmentName(equipment) : model.boards.find(board => board.id === destination)?.code,
          cost == null ? "Pendiente de lecturas" : monthlyMoney(cost)].filter(Boolean).join(" · ");
        return <g key={`${line.id}/${equipment?.id ?? destination}`} className="cad-blueprint-wire" {...interactive({ kind: "line", id: line.id })}
          aria-label={label} data-tone={loadTone(category)}
          data-agent-equipment={agentTarget?.kind === "line" && line.id === agentTarget.id ? agentTarget.code : undefined}>
          <title>{label}</title>
          <path className="cad-blueprint-hit" d={d}/>
          <path className="cad-blueprint-cable" d={d}/>
          {port && <circle className="cad-blueprint-port" cx={port.x} cy={port.y} r="2.6"/>}
        </g>;
      })}
      {boards.map(board => {
        const Icon = board.riser ? ArrowUpFromLine : CircuitBoard;
        const label = `${board.name} (${board.code})`;
        return <g key={board.id} {...interactive({ kind: "board", id: board.id })} aria-label={label}
          className="cad-blueprint-board" data-riser={board.riser} data-unlocated={board.unlocated}
          data-agent-equipment={agentTarget?.kind === "board" && board.id === agentTarget.id ? agentTarget.code : undefined}
          data-muted={Boolean(active && !active.boardIds.has(board.id))}>
          <title>{label}{board.unlocated ? " · Ubicación por confirmar" : ""}</title>
          <rect x={board.x} y={board.y} width={boardWidth} height="41" rx="5"/>
          <Icon x={board.x + 8} y={board.y + 12} width={16} height={16} aria-hidden="true"/>
          <text className="cad-blueprint-board-name" x={board.x + 29} y={board.y + 16}>{clipped(board.name, boardWidth - 35)}</text>
          <text className="cad-blueprint-board-code" x={board.x + 29} y={board.y + 31}>({board.code})</text>
        </g>;
      })}
      {rooms.flatMap(({ rows }) => rows.map(({ area, point, priced }) => {
        const category = loadCategory(area.categoria);
        const Icon = loadIcons[category];
        const label = equipmentName(area);
        return <g key={area.id} {...interactive({ kind: "equipment", id: area.id })}
          aria-label={`${label}${area.ambiente ? ` en ${area.ambiente}` : ""}`}
          className="cad-blueprint-equipment" data-tone={loadTone(category)}
          data-agent-equipment={agentTarget?.kind === "equipment" && area.id === agentTarget.id ? agentTarget.code : undefined}
          data-muted={Boolean(active && !active.areaIds.has(area.id))}>
          <title>{label}{priced != null ? ` · ${monthlyMoney(priced)}` : ""}</title>
          <rect className="cad-blueprint-equipment-hit" x={point.x - 11} y={point.y - 15} width={roomWidth - 16} height="31" rx="4"/>
          <circle cx={point.x} cy={point.y} r="11"/>
          <Icon x={point.x - 7} y={point.y - 7} width={14} height={14} aria-hidden="true"/>
          <text x={point.x + 16} y={point.y + (priced != null ? -2 : 4)}>{clipped(label, roomWidth - 45, 5.6)}</text>
          {priced != null && <text className="cad-blueprint-cost" x={point.x + 16} y={point.y + 11}>{monthlyMoney(priced)}</text>}
        </g>;
      }))}
    </svg>
  </div>;
}

export function CadFloorPlan({ document, floor, costs, technical, initialBoardId, initialLineId, initialEquipmentId, focusCircuit, matchSystem, onOpenZoom, referenceRate, onReferenceRate }: {
  document: CadExecutive;
  floor: CadFloor;
  costs: Costs;
  technical: boolean;
  initialBoardId?: string;
  initialLineId?: string;
  initialEquipmentId?: string;
  focusCircuit?: string;
  matchSystem?: InfrastructureMatcher;
  onOpenZoom: () => void;
  referenceRate: number;
  onReferenceRate: (rate: number) => void;
}) {
  const model = useMemo(() => floorModel(document, floor), [document, floor]);
  const systemTrace = matchSystem ? traceSystem(model, floor, matchSystem) : undefined;
  const [selected, setSelected] = useState<Selection | null>(() => initialLineId ? { kind: "line", id: initialLineId }
    : initialBoardId ? { kind: "board", id: initialBoardId }
    : initialEquipmentId ? { kind: "equipment", id: initialEquipmentId } : null);
  const [preview, setPreview] = useState<Selection | null>(null);
  const [simulatedLine, setSimulatedLine] = useState<string | null>(null);
  const impactRef = useRef<HTMLElement>(null);
  const floorAmount = costs.floors.get(floor.id);
  const monthly = floorAmount?.spend?.monthly;
  const kinds = new Set<LoadCategory>([...model.wires.map(wire => wire.category), ...floor.areas.map(area => loadCategory(area.categoria))]);
  const selectedBoard = selected?.kind === "board" ? model.boards.find(board => board.id === selected.id) : null;
  const selectedEquipment = selected?.kind === "equipment" ? floor.areas.find(area => area.id === selected.id) : null;
  const related = model.lines.filter(line => selectedBoard ? line.tablero_id === selectedBoard.id : selectedEquipment
    ? model.wires.some(wire => wire.equipment?.id === selectedEquipment.id && wire.line.id === line.id) : false);
  const line = selected?.kind === "line" ? model.lines.find(line => line.id === selected.id) : selectedEquipment && related.length === 1 ? related[0] : undefined;
  const spend = line ? costs.forLine(line) : selectedEquipment ? costs.forMeter(selectedEquipment.meter_code) : null;
  const monthlySavings = line && spend?.offHoursMonthly != null ? spend.offHoursMonthly : null;
  const rooms = line ? affectedRooms(document, line, floor.id) : [];

  function select(value: Selection, reveal = false) {
    setSelected(value);
    setPreview(null);
    setSimulatedLine(null);
    if (reveal) requestAnimationFrame(() => impactRef.current?.scrollIntoView({ block: "nearest" }));
  }

  function legendButton(value: Selection) {
    return {
      type: "button" as const,
      "aria-pressed": sameSelection(selected, value),
      onPointerEnter: (event: React.PointerEvent<HTMLButtonElement>) => { if (event.pointerType !== "touch") setPreview(value); },
      onPointerLeave: () => setPreview(null),
      onFocus: () => setPreview(value),
      onBlur: () => setPreview(null),
      onClick: () => select(value),
    };
  }

  return <article className="evidence-panel cad-floor-plan">
    <header className="cad-floor-plan-header">
      <div>
        <h3>{floor.nombre}</h3>
        {floor.detalle && floor.detalle !== floor.nombre && <p>{floor.detalle}</p>}
      </div>
      {technical && <button type="button" className="simple-link" onClick={onOpenZoom}><Maximize2 size={14}/> Ampliar vista técnica</button>}
      <div className="cad-floor-plan-amount">
        <span>Gasto mensual estimado</span>
        <strong>{monthly == null ? "Pendiente de lecturas" : monthlyMoney(monthly)}</strong>
      </div>
      {floorAmount?.share != null && <p className="cad-floor-plan-share">{percent.format(floorAmount.share)}% del gasto total del edificio</p>}
      {costs.usesReferenceRate && <label className="cad-floor-plan-rate">Tarifa de referencia
        <span>S/ <input aria-label="Tarifa de referencia en soles por kWh" type="number" min="0.0001" step="any" defaultValue={referenceRate}
          onChange={event => { if (event.currentTarget.valueAsNumber > 0) onReferenceRate(event.currentTarget.valueAsNumber); }}
          onBlur={event => { event.currentTarget.value = String(referenceRate); }}/> /kWh</span>
      </label>}
    </header>
    {model.boards.length || model.rooms.length ? <div className="cad-floor-plan-grid">
      <figure>
        <figcaption>Plano esquemático del piso <small>Explora un tablero o equipo para ver sus conexiones.</small></figcaption>
        <Diagram model={model} costs={costs} focused={preview ?? selected} selected={selected} onPreview={setPreview} systemTrace={systemTrace}
          agentTarget={focusCircuit && initialEquipmentId ? { kind: "equipment", id: initialEquipmentId, code: focusCircuit }
            : focusCircuit && initialBoardId ? { kind: "board", id: initialBoardId, code: focusCircuit }
              : focusCircuit && initialLineId ? { kind: "line", id: initialLineId, code: focusCircuit } : undefined}
          onChoose={value => select(value, value.kind === "line" || value.kind === "equipment")} name={floor.nombre}/>
      </figure>
      <aside className="cad-blueprint-legend" aria-label="Leyenda interactiva">
        <h4>Leyenda</h4>
        <button type="button" className="cad-legend-clear" disabled={!selected}
          onClick={() => { setSelected(null); setPreview(null); setSimulatedLine(null); }}>Ver todo</button>
        {kinds.size > 0 && <ul aria-label="Tipos de carga">
          {(Object.keys(loadLabels) as LoadCategory[]).filter(category => kinds.has(category)).map(category => <li key={category}>
            <button {...legendButton({ kind: "category", id: category })} data-tone={loadTone(category)}>
              <span className="cad-legend-line" aria-hidden="true"/>{loadLabels[category]}
            </button>
          </li>)}
        </ul>}
        {model.boards.length > 0 && <>
          <h5>Tableros</h5>
          <ul aria-label="Tableros del plano">{model.boards.map(board => <li key={board.id}>
            <button {...legendButton({ kind: "board", id: board.id })}>
              {board.riser ? <ArrowUpFromLine size={13} aria-hidden="true"/> : <CircuitBoard size={13} aria-hidden="true"/>}
              <span>{board.name} <small>({board.code})</small></span>
            </button>
          </li>)}</ul>
        </>}
      </aside>
    </div> : <p className="cad-blueprint-empty">El plano cargado aún no identifica ambientes ni tableros en este piso.</p>}
    {(selectedBoard || selectedEquipment || line) && <section ref={impactRef} className="cad-blueprint-impact" aria-label="Impacto ejecutivo">
      <h4>{line?.nombre ?? (selectedBoard ? `${selectedBoard.name} (${selectedBoard.code})` : selectedEquipment ? equipmentName(selectedEquipment) : "")}</h4>
      {spend?.monthly != null && <p>Gasto mensual <strong>{monthlyMoney(spend.monthly)}</strong> · {infrastructureSpendLabel(spend.source)}</p>}
      {spend?.coverage && <p>{spend.coverage}</p>}
      {line && technical && line.capacidad_plano?.potencia_kw != null &&
        <p>Potencia de diseño {formatDesignPower(line.capacidad_plano.potencia_kw)}</p>}
      {!line && related.length > 0 && <ul className="cad-impact-lines" aria-label="Circuitos para simular">
        {related.map(choice => {
          const amount = costs.forLine(choice)?.monthly;
          return <li key={choice.id}><button type="button" onClick={() => select({ kind: "line", id: choice.id })}>
            {choice.nombre}{amount != null && <strong>{monthlyMoney(amount)}</strong>}
          </button></li>;
        })}
      </ul>}
      {!line && !related.length && <p>El plano aún no confirma un circuito para simular.</p>}
      {line && <>
        {rooms.length > 0 && <p><strong>Ambientes que perderían esta alimentación</strong> · {rooms.join(", ")}</p>}
        {rooms.length === 0 && <p>Ambientes afectados por confirmar en el plano.</p>}
        <button type="button" className="primary-action" onClick={() => setSimulatedLine(line.id)}>Simular apagado fuera de horario</button>
        {simulatedLine === line.id && <p className="cad-impact-result" role="status">{monthlySavings != null
          ? <>Apagar este circuito de 00:00 a 07:00 ahorraría <strong>{monthlyMoney(monthlySavings)}</strong>.</>
          : "Faltan lecturas de madrugada para estimar el ahorro de este circuito."}</p>}
      </>}
    </section>}
  </article>;
}
