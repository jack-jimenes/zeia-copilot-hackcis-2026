import { billedEnergyRate, estimatedSpend, formatDesignPower, formatInfrastructureSpend, liveEnergyRate } from "@/lib/infrastructure";
import type { CadCategory, CadExecutive, CadReview, DashboardPayload } from "@/lib/types";

export type ThermalStatus =
  | "measured_hot"
  | "measured_elevated"
  | "measured_normal"
  | "design_only"
  | "unmetered";

export interface RackLoad {
  id: string;
  name: string;
  room: string;
  category: CadCategory | "general";
  meterCode: string | null;
  spendPen: number | null;
  nightSpendPen: number | null;
  liveKw: number | null;
  thermal: ThermalStatus;
  manual: boolean;
}

export interface RackCircuit {
  id: string;
  boardId: string;
  boardCode: string;
  code: string;
  name: string;
  category: CadCategory | "general";
  levelIds: string[];
  loadIds: string[];
  affectedLabels: string[];
  meterCode: string | null;
  spendPen: number | null;
  nightSpendPen: number | null;
  liveKw: number | null;
  designPowerKw: number | null;
  designHourCostPen: number | null;
  context?: string;
  thermal: ThermalStatus;
}

export interface RackBoard {
  id: string;
  code: string;
  name: string;
  levelId: string;
  circuits: RackCircuit[];
  spendPen: number | null;
  measuredCount: number;
  designCount: number;
  thermal: ThermalStatus;
}

export interface RackLevel {
  id: string;
  floorNumber: number | null;
  name: string;
  shortCode: string;
  detail?: string;
  order: number;
  isUnassignedCompartment: boolean;
  boards: RackBoard[];
  loads: RackLoad[];
  circuits: RackCircuit[];
  spendPen: number | null;
  nightSpendPen: number | null;
  liveKw: number | null;
  measuredCount: number;
  designCount: number;
  thermal: ThermalStatus;
  statusLabel: string;
}

export interface RackPendingItem {
  id: string;
  text: string;
  reason: string;
  code: string | null;
  boardId: string | null;
  boardCode: string | null;
  assignedLevelId: string | null;
  assignedBoardId: string | null;
}

export interface RackModel {
  levels: RackLevel[];
  allBoards: RackBoard[];
  allCircuits: RackCircuit[];
  allLoads: Array<RackLoad & { levelId: string; levelName: string }>;
  pendingItems: RackPendingItem[];
  counts: {
    levels: number;
    boards: number;
    circuits: number;
    loads: number;
    measured: number;
    design: number;
    pending: number;
  };
}

function shortLevelCode(name: string, isUnassigned: boolean): string {
  if (isUnassigned) return "SIN NIVEL";
  const upper = name.toUpperCase();
  if (upper.includes("AZOTEA")) return "AZOTEA";
  const sot = upper.match(/S[ÓO]TANO\s*(\d*)/);
  if (sot) return sot[1] ? `S-${sot[1]}` : "S-1";
  const piso = upper.match(/PISO\s*(\d+)/);
  if (piso) return `P${piso[1]}`;
  return upper.slice(0, 8);
}

function measuredThermal(score: number): ThermalStatus {
  if (score >= 0.68) return "measured_hot";
  if (score >= 0.34) return "measured_elevated";
  return "measured_normal";
}

function worstThermal(statuses: ThermalStatus[]): ThermalStatus {
  if (statuses.includes("measured_hot")) return "measured_hot";
  if (statuses.includes("measured_elevated")) return "measured_elevated";
  if (statuses.includes("measured_normal")) return "measured_normal";
  if (statuses.includes("design_only")) return "design_only";
  return "unmetered";
}

export function thermalLabel(status: ThermalStatus): string {
  switch (status) {
    case "measured_hot":
      return "Foco térmico medido";
    case "measured_elevated":
      return "Carga elevada medida";
    case "measured_normal":
      return "Medido · estable";
    case "design_only":
      return "Potencia de diseño";
    case "unmetered":
      return "Sin submedidor";
  }
}

export function circuitPrimaryReadout(circuit: RackCircuit): string {
  if (circuit.category === "reserva") return "Reserva";
  if (circuit.spendPen !== null) return formatInfrastructureSpend(circuit.spendPen);
  if (circuit.liveKw !== null) return `${circuit.liveKw.toFixed(1)} kW en vivo`;
  if (circuit.designPowerKw !== null) return `Diseño: ${formatDesignPower(circuit.designPowerKw)}`;
  return "Sin submedidor";
}

export function buildRackFromCad(document: CadExecutive, data: DashboardPayload): RackModel {
  const rate = billedEnergyRate(data);
  const liveRate = liveEnergyRate(data);
  const liveMap = new Map(
    data.floors.flatMap((f) => f.live?.readings ?? []).map((r) => [r.normalized_code, r.active_kw]),
  );
  const boardMap = new Map(document.tableros.map((b) => [b.id, b]));
  const areaLookup = new Map<string, { label: string; levelName: string }>();
  for (const level of document.pisos) {
    for (const area of level.areas) {
      areaLookup.set(area.id, { label: area.ambiente || area.nombre, levelName: level.nombre });
    }
  }

  // First pass: measure max real spend/weight across all measured circuits & areas
  const rawCircuitMetrics = document.conexiones_identificadas.map((conn) => {
    const hist = conn.meter_code ? data.historical_circuit_metrics?.[conn.meter_code] : undefined;
    const spendPen = estimatedSpend(rate, hist?.energy_kwh);
    const nightSpendPen = estimatedSpend(rate, hist?.night_kwh);
    const liveKw = conn.meter_code ? liveMap.get(conn.meter_code) ?? null : null;
    const measuredWeight = (nightSpendPen ?? 0) * 1.6 + (spendPen ?? 0) + (liveKw ?? 0) * 90;
    return { id: conn.id, spendPen, nightSpendPen, liveKw, measuredWeight };
  });
  const circuitMetricById = new Map(rawCircuitMetrics.map((m) => [m.id, m]));

  const rawAreaMetrics = document.pisos.flatMap((level) =>
    level.areas.map((area) => {
      const hist = area.meter_code ? data.historical_circuit_metrics?.[area.meter_code] : undefined;
      const spendPen = estimatedSpend(rate, hist?.energy_kwh);
      const nightSpendPen = estimatedSpend(rate, hist?.night_kwh);
      const liveKw = area.meter_code ? liveMap.get(area.meter_code) ?? null : null;
      const measuredWeight = (nightSpendPen ?? 0) * 1.6 + (spendPen ?? 0) + (liveKw ?? 0) * 90;
      return { id: area.id, spendPen, nightSpendPen, liveKw, measuredWeight };
    }),
  );
  const areaMetricById = new Map(rawAreaMetrics.map((m) => [m.id, m]));

  const maxMeasuredWeight = Math.max(
    1,
    ...rawCircuitMetrics.map((m) => m.measuredWeight),
    ...rawAreaMetrics.map((m) => m.measuredWeight),
  );

  // Build normalized circuits
  const allCircuits: RackCircuit[] = document.conexiones_identificadas.map((conn) => {
    const m = circuitMetricById.get(conn.id)!;
    const designPowerKw = conn.capacidad_plano?.potencia_kw ?? null;
    const designHourCostPen = designPowerKw !== null ? estimatedSpend(rate, designPowerKw) : null;
    const isMeasured = m.spendPen !== null || m.liveKw !== null || m.nightSpendPen !== null;
    const thermal: ThermalStatus = isMeasured
      ? measuredThermal(m.measuredWeight / maxMeasuredWeight)
      : designPowerKw !== null
      ? "design_only"
      : "unmetered";
    const board = boardMap.get(conn.tablero_id);
    const affectedLabels = [
      ...new Set(
        conn.areas_ids
          .map((aid) => areaLookup.get(aid))
          .filter(Boolean)
          .map((info) => `${info!.label} (${info!.levelName})`),
      ),
    ];

    return {
      id: conn.id,
      boardId: conn.tablero_id,
      boardCode: board?.codigo ?? "Tablero",
      code: conn.codigo,
      name: conn.nombre,
      category: conn.categoria ?? "general",
      levelIds: conn.pisos_ids,
      loadIds: conn.areas_ids,
      affectedLabels,
      meterCode: conn.meter_code,
      spendPen: m.spendPen,
      nightSpendPen: m.nightSpendPen,
      liveKw: m.liveKw,
      designPowerKw,
      designHourCostPen,
      context: conn.contexto,
      thermal,
    };
  });

  // Sort physical levels ascending by order, keeping `sin-piso` at the very bottom as its own compartment
  const sortedFloors = [...document.pisos].sort((a, b) => {
    const aUn = a.id === "sin-piso" ? -1 : 0;
    const bUn = b.id === "sin-piso" ? -1 : 0;
    if (aUn !== bUn) return aUn - bUn;
    return a.orden - b.orden;
  });

  const allBoards: RackBoard[] = [];
  const allLoads: Array<RackLoad & { levelId: string; levelName: string }> = [];

  const levels: RackLevel[] = sortedFloors.map((floor) => {
    const isUnassigned = floor.id === "sin-piso";
    const numMatch = floor.id.match(/^nivel:(-?\d+)$/);
    const floorNumber = numMatch ? Number(numMatch[1]) : null;
    const dashFloor = data.floors.find((f) => f.label === floor.nombre || (floorNumber !== null && f.floor_number === floorNumber));
    const levelCircuits = allCircuits.filter((c) => c.levelIds.includes(floor.id));

    const loads: RackLoad[] = floor.areas.map((area) => {
      const m = areaMetricById.get(area.id)!;
      const isMeasured = m.spendPen !== null || m.liveKw !== null || m.nightSpendPen !== null;
      const linkedDesign = levelCircuits.some((c) => c.loadIds.includes(area.id) && c.designPowerKw !== null);
      const thermal: ThermalStatus = isMeasured
        ? measuredThermal(m.measuredWeight / maxMeasuredWeight)
        : linkedDesign
        ? "design_only"
        : "unmetered";
      const load: RackLoad = {
        id: area.id,
        name: area.nombre,
        room: area.ambiente || "Ambiente por confirmar",
        category: area.categoria ?? "general",
        meterCode: area.meter_code,
        spendPen: m.spendPen,
        nightSpendPen: m.nightSpendPen,
        liveKw: m.liveKw,
        thermal,
        manual: area.manual,
      };
      allLoads.push({ ...load, levelId: floor.id, levelName: floor.nombre });
      return load;
    });

    const boards: RackBoard[] = floor.tableros.map((b) => {
      const bCircuits = levelCircuits.filter((c) => c.boardId === b.id);
      const measuredCircuits = bCircuits.filter((c) => c.spendPen !== null || c.liveKw !== null);
      const spendSum = measuredCircuits.reduce((acc, c) => acc + (c.spendPen ?? 0), 0);
      const board: RackBoard = {
        id: b.id,
        code: b.codigo,
        name: b.nombre,
        levelId: floor.id,
        circuits: bCircuits,
        spendPen: measuredCircuits.length ? spendSum : null,
        measuredCount: measuredCircuits.length,
        designCount: bCircuits.filter((c) => c.designPowerKw !== null).length,
        thermal: worstThermal(bCircuits.map((c) => c.thermal)),
      };
      allBoards.push(board);
      return board;
    });

    const histFloorSpend = estimatedSpend(rate, dashFloor?.metrics?.energy_kwh);
    const histFloorNight = estimatedSpend(rate, dashFloor?.metrics?.night_kwh);
    const liveKw = dashFloor?.live?.demand_kw ?? null;
    const livePace = estimatedSpend(liveRate, liveKw ?? undefined);
    const measuredSum = boards.reduce((acc, b) => acc + (b.spendPen ?? 0), 0) || loads.reduce((acc, l) => acc + (l.spendPen ?? 0), 0);
    const spendPen = histFloorSpend ?? (measuredSum > 0 ? measuredSum : livePace);

    const measuredCount = levelCircuits.filter((c) => c.spendPen !== null || c.liveKw !== null).length +
      loads.filter((l) => l.spendPen !== null || l.liveKw !== null).length;
    const designCount = levelCircuits.filter((c) => c.designPowerKw !== null).length;

    let thermal = worstThermal([...boards.map((b) => b.thermal), ...loads.map((l) => l.thermal)]);
    if (thermal === "unmetered" && (histFloorSpend !== null || liveKw !== null)) {
      const w = (histFloorNight ?? 0) * 1.6 + (histFloorSpend ?? 0) + (liveKw ?? 0) * 90;
      thermal = measuredThermal(Math.min(1, w / Math.max(1, maxMeasuredWeight)));
    }

    return {
      id: floor.id,
      floorNumber,
      name: floor.nombre,
      shortCode: shortLevelCode(floor.nombre, isUnassigned),
      detail: floor.detalle,
      order: floor.orden,
      isUnassignedCompartment: isUnassigned,
      boards,
      loads,
      circuits: levelCircuits,
      spendPen,
      nightSpendPen: histFloorNight,
      liveKw,
      measuredCount,
      designCount,
      thermal,
      statusLabel: dashFloor?.data_status ?? (measuredCount > 0 ? "AUDITADO · HISTÓRICO" : data.data_status),
    };
  });

  const pendingItems: RackPendingItem[] = document.por_revisar
    .filter((item: CadReview) => !item.asignacion)
    .map((item: CadReview) => ({
      id: item.id,
      text: item.texto,
      reason: item.motivo,
      code: item.codigo,
      boardId: item.tablero_id,
      boardCode: item.tablero_id ? boardMap.get(item.tablero_id)?.codigo ?? null : null,
      assignedLevelId: item.asignacion?.piso_id ?? null,
      assignedBoardId: item.asignacion?.tablero_id ?? null,
    }));

  return {
    levels,
    allBoards,
    allCircuits,
    allLoads,
    pendingItems,
    counts: {
      levels: levels.length,
      boards: document.tableros.length,
      circuits: allCircuits.length,
      loads: allLoads.length,
      measured: allCircuits.filter((c) => c.spendPen !== null || c.liveKw !== null).length,
      design: allCircuits.filter((c) => c.designPowerKw !== null).length,
      pending: pendingItems.length,
    },
  };
}

export function buildRackFromDashboard(data: DashboardPayload): RackModel {
  const rate = billedEnergyRate(data);
  const maxW = Math.max(
    1,
    ...data.floors.map((f) => (f.metrics?.night_kwh ?? 0) * 1.6 + (f.metrics?.energy_kwh ?? 0) + (f.live?.demand_kw ?? 0) * 120),
  );

  const allBoards: RackBoard[] = [];
  const allCircuits: RackCircuit[] = [];
  const allLoads: Array<RackLoad & { levelId: string; levelName: string }> = [];

  const levels: RackLevel[] = data.floors.map((floor) => {
    const levelId = `nivel:${floor.floor_number}`;
    const spendPen = estimatedSpend(rate, floor.metrics?.energy_kwh);
    const nightSpendPen = estimatedSpend(rate, floor.metrics?.night_kwh);
    const liveKw = floor.live?.demand_kw ?? null;
    const isMeasured = spendPen !== null || liveKw !== null;
    const w = (floor.metrics?.night_kwh ?? 0) * 1.6 + (floor.metrics?.energy_kwh ?? 0) + (liveKw ?? 0) * 120;
    const thermal: ThermalStatus = isMeasured ? measuredThermal(w / maxW) : "unmetered";
    const comp = data.floor_comparison.find((c) => c.floor_label === floor.label);

    const circuits: RackCircuit[] = (floor.live?.readings ?? []).map((r, idx) => {
      const cSpend = estimatedSpend(rate, data.historical_circuit_metrics?.[r.normalized_code]?.energy_kwh);
      const cNight = estimatedSpend(rate, data.historical_circuit_metrics?.[r.normalized_code]?.night_kwh);
      const cThermal = measuredThermal(Math.min(1, r.active_kw / Math.max(10, liveKw ?? 40)));
      const circuit: RackCircuit = {
        id: `${levelId}-${r.normalized_code}-${idx}`,
        boardId: `${levelId}-board`,
        boardCode: r.circuit_code,
        code: r.circuit_code,
        name: r.friendly_name,
        category: /chiller|clima|uma|aa/i.test(r.friendly_name) ? "climatizacion" : /ilum|alumbr|tda/i.test(r.friendly_name) ? "iluminacion" : "fuerza",
        levelIds: [levelId],
        loadIds: [`${levelId}-load-${idx}`],
        affectedLabels: [floor.label],
        meterCode: r.normalized_code,
        spendPen: cSpend,
        nightSpendPen: cNight,
        liveKw: r.active_kw,
        designPowerKw: null,
        designHourCostPen: null,
        context: `Lectura en vivo: ${r.active_kw.toFixed(1)} kW`,
        thermal: cThermal,
      };
      allCircuits.push(circuit);
      return circuit;
    });

    const loads: RackLoad[] = circuits.length
      ? circuits.map((c, idx) => {
          const load: RackLoad = {
            id: `${levelId}-load-${idx}`,
            name: c.name,
            room: c.code,
            category: c.category,
            meterCode: c.meterCode,
            spendPen: c.spendPen,
            nightSpendPen: c.nightSpendPen,
            liveKw: c.liveKw,
            thermal: c.thermal,
            manual: false,
          };
          allLoads.push({ ...load, levelId, levelName: floor.label });
          return load;
        })
      : [
          (() => {
            const load: RackLoad = {
              id: `${levelId}-summary`,
              name: comp?.zone_desc || `Cargas principales · ${floor.label}`,
              room: comp?.technical_ref || floor.label,
              category: "iluminacion",
              meterCode: comp?.circuit_id || null,
              spendPen,
              nightSpendPen,
              liveKw,
              thermal,
              manual: false,
            };
            allLoads.push({ ...load, levelId, levelName: floor.label });
            return load;
          })(),
        ];

    const board: RackBoard = {
      id: `${levelId}-board`,
      code: comp?.technical_ref || `TD-${floor.floor_number}`,
      name: `Tablero ${floor.label}`,
      levelId,
      circuits,
      spendPen,
      measuredCount: circuits.length || (isMeasured ? 1 : 0),
      designCount: 0,
      thermal,
    };
    allBoards.push(board);

    return {
      id: levelId,
      floorNumber: floor.floor_number,
      name: floor.label,
      shortCode: shortLevelCode(floor.label, false),
      order: floor.floor_number,
      isUnassignedCompartment: false,
      boards: [board],
      loads,
      circuits,
      spendPen,
      nightSpendPen,
      liveKw,
      measuredCount: board.measuredCount,
      designCount: 0,
      thermal,
      statusLabel: floor.data_status,
    };
  });

  return {
    levels,
    allBoards,
    allCircuits,
    allLoads,
    pendingItems: [],
    counts: {
      levels: levels.length,
      boards: allBoards.length,
      circuits: allCircuits.length,
      loads: allLoads.length,
      measured: allCircuits.length,
      design: 0,
      pending: 0,
    },
  };
}

export const DEMO_PITCH_RACK: RackModel = (() => {
  const levels: RackLevel[] = [
    {
      id: "nivel:-1",
      floorNumber: -1,
      name: "Sótano · Subestación",
      shortCode: "S-1",
      detail: "Acometida Kallpa 686 kW",
      order: -1,
      isUnassignedCompartment: false,
      spendPen: 14200,
      nightSpendPen: 2100,
      liveKw: 38.2,
      measuredCount: 2,
      designCount: 1,
      thermal: "measured_normal",
      statusLabel: "AUDITADO · HISTÓRICO",
      boards: [],
      loads: [
        { id: "p-1-tge", name: "Tablero Estabilizado TGE-TR1", room: "Cuarto eléctrico", category: "seguridad", meterCode: "tgetr1", spendPen: 14200, nightSpendPen: 2100, liveKw: 38.2, thermal: "measured_normal", manual: false },
      ],
      circuits: [
        { id: "c-s1-1", boardId: "b-tgetr1", boardCode: "TGE-TR1", code: "C-01", name: "Servidores, UPS y cajas", category: "seguridad", levelIds: ["nivel:-1"], loadIds: ["p-1-tge"], affectedLabels: ["Cuarto eléctrico (Sótano)"], meterCode: "tgetr1", spendPen: 14200, nightSpendPen: 2100, liveKw: 38.2, designPowerKw: 45, designHourCostPen: 43, thermal: "measured_normal" },
      ],
    },
    {
      id: "nivel:1",
      floorNumber: 1,
      name: "Piso 1 · Ingreso",
      shortCode: "P1",
      detail: "Sala de ventas y escaleras",
      order: 1,
      isUnassignedCompartment: false,
      spendPen: 36200,
      nightSpendPen: 8400,
      liveKw: 74.0,
      measuredCount: 2,
      designCount: 2,
      thermal: "measured_elevated",
      statusLabel: "AUDITADO · HISTÓRICO",
      boards: [],
      loads: [
        { id: "p1-lum", name: "Alumbrado fachada e ingreso", room: "Ingreso principal", category: "iluminacion", meterCode: "tda1", spendPen: 21100, nightSpendPen: 6200, liveKw: 44.5, thermal: "measured_elevated", manual: false },
        { id: "p1-elev", name: "Escaleras eléctricas TD-FE", room: "Circulación vertical", category: "fuerza", meterCode: "tdfe", spendPen: 15100, nightSpendPen: 2200, liveKw: 29.5, thermal: "measured_elevated", manual: false },
      ],
      circuits: [
        { id: "c-p1-1", boardId: "b-tda1", boardCode: "TD-A1", code: "C-04", name: "Alumbrado ingreso y letrero", category: "iluminacion", levelIds: ["nivel:1"], loadIds: ["p1-lum"], affectedLabels: ["Ingreso principal (Piso 1)"], meterCode: "tda1", spendPen: 21100, nightSpendPen: 6200, liveKw: 44.5, designPowerKw: 32, designHourCostPen: 31, context: "Repunte nocturno en fachada tras cierre.", thermal: "measured_elevated" },
        { id: "c-p1-2", boardId: "b-tdfe", boardCode: "TD-FE", code: "C-08", name: "Escaleras mecánicas (PF 0.45)", category: "fuerza", levelIds: ["nivel:1"], loadIds: ["p1-elev"], affectedLabels: ["Circulación vertical (Piso 1)"], meterCode: "tdfe", spendPen: 15100, nightSpendPen: 2200, liveKw: 29.5, designPowerKw: 40, designHourCostPen: 38, context: "Aporta recargo por reactiva inductiva.", thermal: "measured_elevated" },
      ],
    },
    {
      id: "nivel:2",
      floorNumber: 2,
      name: "Piso 2 · Moda",
      shortCode: "P2",
      detail: "Principal foco de madrugada",
      order: 2,
      isUnassignedCompartment: false,
      spendPen: 43800,
      nightSpendPen: 14900,
      liveKw: 92.4,
      measuredCount: 2,
      designCount: 2,
      thermal: "measured_hot",
      statusLabel: "AUDITADO · HISTÓRICO",
      boards: [],
      loads: [
        { id: "p2-lum", name: "Alumbrado general y vitrinas", room: "Sala de ventas Piso 2", category: "iluminacion", meterCode: "tda2", spendPen: 28400, nightSpendPen: 11200, liveKw: 58.1, thermal: "measured_hot", manual: false },
        { id: "p2-tomas", name: "Tomacorrientes y probadores", room: "Zona probadores", category: "tomas", meterCode: null, spendPen: null, nightSpendPen: null, liveKw: null, thermal: "design_only", manual: false },
      ],
      circuits: [
        { id: "c-p2-1", boardId: "b-tda2", boardCode: "TD-A2", code: "C-12", name: "Alumbrado general Piso 2", category: "iluminacion", levelIds: ["nivel:2"], loadIds: ["p2-lum"], affectedLabels: ["Sala de ventas Piso 2 (Piso 2)"], meterCode: "tda2", spendPen: 28400, nightSpendPen: 11200, liveKw: 58.1, designPowerKw: 54, designHourCostPen: 52, context: "Mayor gasto fantasma entre 00:00 y 06:59.", thermal: "measured_hot" },
        { id: "c-p2-2", boardId: "b-tda2", boardCode: "TD-A2", code: "C-15", name: "Circuitos auxiliares probadores", category: "tomas", levelIds: ["nivel:2"], loadIds: ["p2-tomas"], affectedLabels: ["Zona probadores (Piso 2)"], meterCode: null, spendPen: null, nightSpendPen: null, liveKw: null, designPowerKw: 12.5, designHourCostPen: 12, context: "Referencia de capacidad nominal en plano.", thermal: "design_only" },
      ],
    },
    {
      id: "nivel:100",
      floorNumber: 7,
      name: "Azotea · Chillers",
      shortCode: "AZOTEA",
      detail: "Piso 7 · Climatización central",
      order: 100,
      isUnassignedCompartment: false,
      spendPen: 74200,
      nightSpendPen: 11800,
      liveKw: 184.5,
      measuredCount: 2,
      designCount: 2,
      thermal: "measured_hot",
      statusLabel: "AUDITADO · HISTÓRICO",
      boards: [],
      loads: [
        { id: "az-ch1", name: "Chiller 1 + Chiller 2", room: "Cuarto de máquinas", category: "climatizacion", meterCode: "chiller1", spendPen: 55300, nightSpendPen: 5700, liveKw: 143.5, thermal: "measured_hot", manual: false },
        { id: "az-vm", name: "Ventilación mecánica TF-VM", room: "Extractores azotea", category: "climatizacion", meterCode: "tfvm", spendPen: 18900, nightSpendPen: 6100, liveKw: 41.0, thermal: "measured_elevated", manual: false },
      ],
      circuits: [
        { id: "c-az-1", boardId: "b-tgtr2", boardCode: "TG-TR2", code: "C-01", name: "Chiller 1 + Chiller 2 (Hora Punta)", category: "climatizacion", levelIds: ["nivel:100"], loadIds: ["az-ch1"], affectedLabels: ["Cuarto de máquinas (Azotea)"], meterCode: "chiller1", spendPen: 55300, nightSpendPen: 5700, liveKw: 143.5, designPowerKw: 220, designHourCostPen: 212, context: "Arranque simultáneo eleva demanda coincidente a 601 kW.", thermal: "measured_hot" },
        { id: "c-az-2", boardId: "b-tgtr2", boardCode: "TG-TR2", code: "C-03", name: "Ventilación TF-VM (PF 0.14 24/7)", category: "climatizacion", levelIds: ["nivel:100"], loadIds: ["az-vm"], affectedLabels: ["Extractores azotea (Azotea)"], meterCode: "tfvm", spendPen: 18900, nightSpendPen: 6100, liveKw: 41.0, designPowerKw: 48, designHourCostPen: 46, context: "Multa crónica por energía reactiva inductiva.", thermal: "measured_elevated" },
      ],
    },
  ];

  // Attach boards per level cleanly
  for (const level of levels) {
    const byBoard = new Map<string, RackCircuit[]>();
    for (const c of level.circuits) {
      byBoard.set(c.boardId, [...(byBoard.get(c.boardId) ?? []), c]);
    }
    level.boards = [...byBoard].map(([boardId, circuits]) => ({
      id: boardId,
      code: circuits[0].boardCode,
      name: `Tablero ${circuits[0].boardCode}`,
      levelId: level.id,
      circuits,
      spendPen: circuits.reduce((a, c) => a + (c.spendPen ?? 0), 0),
      measuredCount: circuits.filter((c) => c.spendPen !== null).length,
      designCount: circuits.filter((c) => c.designPowerKw !== null).length,
      thermal: worstThermal(circuits.map((c) => c.thermal)),
    }));
  }

  const allBoards = levels.flatMap((l) => l.boards);
  const allCircuits = levels.flatMap((l) => l.circuits);
  const allLoads = levels.flatMap((l) => l.loads.map((load) => ({ ...load, levelId: l.id, levelName: l.name })));

  return {
    levels,
    allBoards,
    allCircuits,
    allLoads,
    pendingItems: [],
    counts: {
      levels: levels.length,
      boards: allBoards.length,
      circuits: allCircuits.length,
      loads: allLoads.length,
      measured: allCircuits.filter((c) => c.spendPen !== null).length,
      design: allCircuits.filter((c) => c.designPowerKw !== null).length,
      pending: 0,
    },
  };
})();
