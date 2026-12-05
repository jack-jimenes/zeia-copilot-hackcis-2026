import type { BusinessAreaCard, CadBoard, CadConnection, CadExecutive, DashboardPayload, HistoryMetrics } from "./types";

export type InfrastructureTarget = { areaId: string; circuitId?: string; floorLabel?: string };
export type InfrastructureMatcher = (category?: string | null, meterCode?: string | null) => boolean;

export function matchInfrastructureSystem(areaId: string, areas: BusinessAreaCard[]): InfrastructureMatcher {
  const meterAreas = new Map<string, Set<string>>();
  for (const area of areas) {
    for (const item of area.equipment_list ?? []) {
      const code = codeKey(item.id);
      if (!code) continue;
      const mapped = meterAreas.get(code) ?? new Set<string>();
      mapped.add(area.area_id);
      meterAreas.set(code, mapped);
    }
  }
  return (category, meterCode) => {
    const mapped = meterCode ? meterAreas.get(codeKey(meterCode)) : undefined;
    return mapped ? mapped.has(areaId) : category === areaId;
  };
}

export function isInfrastructureCircuit(target?: string, code?: string | null) {
  const key = target ? codeKey(target) : "";
  return Boolean(key && code && key === codeKey(code));
}

export function isInfrastructureFloor(label: string | undefined, name: string, number?: number) {
  if (!label) return false;
  const key = codeKey(label);
  return key === codeKey(name) || (number != null && (key === `piso${number}` || key === `nivel${number}`));
}

const soles = new Intl.NumberFormat("es-PE", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const kilowatts = new Intl.NumberFormat("es-PE", { maximumFractionDigits: 2 });

export function formatInfrastructureSpend(amount: number): string {
  return `S/ ${soles.format(amount)}`;
}

export function formatDesignPower(kw: number): string {
  return `${kilowatts.format(kw)} kW`;
}

export function billedEnergyRate(data: DashboardPayload): number | null {
  const { ym, medidor_kwh, total_bill_pen, estimated } = data.current_kpis;
  // Sin recibo del mes, vale el recibo proyectado si su tarifa viene de un recibo real.
  const priced = data.has_invoice === true || (Boolean(estimated) && Boolean(data.month_outlook?.tariff.source_ym));
  return priced && Boolean(ym) && ym === data.selected_month &&
    Number.isFinite(medidor_kwh) && medidor_kwh > 0 && Number.isFinite(total_bill_pen) && total_bill_pen >= 0
    ? total_bill_pen / medidor_kwh : null;
}

export function estimatedSpend(rate: number | null, energy?: number): number | null {
  return rate !== null && energy !== undefined && Number.isFinite(energy) && energy >= 0 ? rate * energy : null;
}

export function unavailableSpend(rate: number | null, energy?: number): string {
  if (energy === undefined) return "Sin medición del período";
  return rate === null ? "Sin tarifa del período" : "Costo por calcular";
}

export function liveEnergyRate(data: DashboardPayload): number | null {
  return data.iot_status?.last_virtual_ts?.slice(0, 7) === data.selected_month ? billedEnergyRate(data) : null;
}

export interface InfrastructureSpend {
  period: number | null;
  monthly: number | null;
  hourly: number | null;
  offHoursMonthly: number | null;
  source: "history" | "live" | "design";
  coverage?: string;
}

export function infrastructureSpendLabel(source: InfrastructureSpend["source"]) {
  return {
    history: "Medido en el histórico",
    live: "Medido en tiempo real",
    design: "Estimado por diseño",
  }[source];
}

function codeKey(value: string) {
  return value.normalize("NFKD").toLowerCase().replace(/[^a-z0-9]/g, "");
}

export function buildExecutiveSpend(document: CadExecutive, data: DashboardPayload, referenceRate: number | null = null) {
  const month = data.selected_month;
  const [year, monthNumber] = month.split("-").map(Number);
  const days = new Date(Date.UTC(year, monthNumber, 0)).getUTCDate();
  const invoiceRate = billedEnergyRate(data);
  const rate = invoiceRate ?? (referenceRate !== null && Number.isFinite(referenceRate) && referenceRate > 0 ? referenceRate : null);
  const offPeakRate = data.current_kpis.kwh_hfp_pen;
  const savingsRate = invoiceRate !== null && Number.isFinite(offPeakRate) && offPeakRate > 0 ? offPeakRate : rate;
  const histories = data.historical_circuit_metrics ?? {};
  const live = new Map(data.iot_status?.is_live && data.iot_status.last_virtual_ts?.slice(0, 7) === month
    ? data.iot_status.latest_readings.flatMap(floor => floor.readings).map(reading => [reading.normalized_code, reading.active_kw])
    : []);

  function fromHistory(stats?: HistoryMetrics | null): InfrastructureSpend | null {
    if (!stats || !Number.isFinite(stats.energy_kwh) || stats.energy_kwh < 0) return null;
    const period = estimatedSpend(rate, stats.energy_kwh);
    const hours = stats.covered_hours ?? days * 24;
    const nightHours = stats.night_hours ?? days * 7;
    const hourly = period !== null && hours > 0 ? period / hours : null;
    const night = estimatedSpend(savingsRate, stats.night_kwh);
    const coverage = stats.interval_minutes && stats.measured_minutes != null
      ? `${stats.measured_minutes.toLocaleString("es-PE")} de ${stats.interval_minutes.toLocaleString("es-PE")} min con lectura` : undefined;
    return {
      period, hourly,
      monthly: hourly !== null ? hourly * days * 24 : null,
      offHoursMonthly: night !== null && nightHours > 0 ? night / nightHours * days * 7 : null,
      source: "history",
      coverage: coverage && (stats.counter_intervals
        ? `Medición acumulada en ${stats.counter_intervals.toLocaleString("es-PE")} cortes · ${coverage}`
        : `Estimado por potencia · ${coverage}`),
    };
  }

  function fromMeter(code?: string | null): InfrastructureSpend | null {
    if (!code) return null;
    const historical = fromHistory(histories[code]);
    if (historical) return historical;
    const hourly = estimatedSpend(rate, live.get(code));
    return hourly === null ? null : { period: null, monthly: null, hourly, offHoursMonthly: null, source: "live" };
  }

  const boards = new Map(document.tableros.map(board => [board.id, board]));
  const linesByBoard = new Map<string, CadConnection[]>();
  const incoming = new Map<string, CadConnection[]>();
  for (const line of document.conexiones_identificadas) {
    if (line.categoria === "reserva") continue;
    linesByBoard.set(line.tablero_id, [...(linesByBoard.get(line.tablero_id) ?? []), line]);
    if (line.tablero_destino_id && line.tablero_destino_id !== line.tablero_id) {
      incoming.set(line.tablero_destino_id, [...(incoming.get(line.tablero_destino_id) ?? []), line]);
    }
  }
  const boardCode = (board: CadBoard) => board.meter_code ?? codeKey(board.codigo);
  const lineCode = (line: CadConnection) => {
    const target = line.tablero_destino_id ? boards.get(line.tablero_destino_id) : undefined;
    const source = boards.get(line.tablero_id);
    // Un circuito no puede medirse con el medidor de su propio tablero: ese medidor suma todas sus salidas.
    const own = line.meter_code && (!source || line.meter_code !== boardCode(source)) ? line.meter_code : null;
    return own ?? (target && incoming.get(target.id)?.length === 1 ? boardCode(target) : null);
  };

  const fields = ["period", "monthly", "hourly", "offHoursMonthly"] as const;
  function sum(entries: Iterable<InfrastructureSpend | null>): InfrastructureSpend | null {
    const values = [...entries].filter(value => value !== null);
    if (!values.length) return null;
    const historical = values.filter(value => value.source !== "live");
    const comparable = historical.length ? historical : values;
    const result: InfrastructureSpend = {
      period: null, monthly: null, hourly: null, offHoursMonthly: null,
      source: comparable.some(value => value.source === "design") ? "design" : comparable[0].source,
    };
    for (const field of fields) {
      const amounts = comparable.flatMap(value => value[field] === null ? [] : [value[field]]);
      if (amounts.length) result[field] = amounts.reduce((total, value) => total + value, 0);
    }
    return result;
  }

  function measuredLines(lines: CadConnection[]) {
    const unique = new Map<string, InfrastructureSpend>();
    for (const line of lines) {
      const code = lineCode(line);
      if (!code || unique.has(code)) continue;
      const value = fromMeter(code);
      if (value) unique.set(code, value);
    }
    return sum(unique.values());
  }

  const boardBudgets = new Map<string, InfrastructureSpend | null>();
  function boardBudget(id: string, visited: Set<string>): InfrastructureSpend | null {
    if (visited.has(id)) return null;
    if (boardBudgets.has(id)) return boardBudgets.get(id) ?? null;
    const board = boards.get(id);
    if (!board) return null;
    const code = boardCode(board);
    let budget = fromMeter(code);
    if (!budget && code === "ttatr1") budget = sum([fromMeter("ttatr1normal"), fromMeter("ttatr1emergencia")]);
    if (!budget) {
      const feeders = incoming.get(id) ?? [];
      const upstream = new Set([...visited, id]);
      budget = measuredLines(feeders) ?? (feeders.length === 1 ? forLine(feeders[0], upstream) : null);
    }
    if (budget || !visited.size) boardBudgets.set(id, budget);
    return budget;
  }

  function forLine(line: CadConnection, visited = new Set<string>()): InfrastructureSpend | null {
    if (line.categoria === "reserva") return null;
    const direct = fromMeter(lineCode(line));
    if (direct) return direct;
    const kw = line.capacidad_plano?.potencia_kw ?? 0;
    if (!(kw > 0)) return null;
    const budget = boardBudget(line.tablero_id, visited);
    if (!budget) return null;
    const siblings = linesByBoard.get(line.tablero_id) ?? [];
    const measured = measuredLines(siblings);
    const remainingDesignPower = siblings.reduce((total, sibling) =>
      total + (fromMeter(lineCode(sibling)) ? 0 : Math.max(0, sibling.capacidad_plano?.potencia_kw ?? 0)), 0);
    if (!(remainingDesignPower > 0)) return null;
    const fraction = kw / remainingDesignPower;
    const result: InfrastructureSpend = { period: null, monthly: null, hourly: null, offHoursMonthly: null, source: "design" };
    for (const field of fields) {
      const available = budget[field];
      const remaining = available === null ? 0 : available - (measured?.[field] ?? 0);
      // Si lo medido ya iguala o supera al tablero, no queda saldo que repartir: es "sin estimar", no S/ 0.
      if (remaining > 0) result[field] = remaining * fraction;
    }
    return fields.some(field => result[field] !== null) ? result : null;
  }

  const categoryNames: Record<string, string> = {
    climatizacion: "Climatización", iluminacion: "Iluminación", servicios: "Servicios generales",
    ventilacion: "Ventilación", refrigeracion: "Refrigeración", bombeo: "Bombeo",
  };
  const floorHistory = new Map(data.floors.map(floor => [codeKey(floor.label), floor.metrics]));
  const site = fromHistory(data.historical_metrics);
  const siteMonthly = site?.monthly ?? (invoiceRate !== null ? data.current_kpis.total_bill_pen : null);
  const floors = new Map(document.pisos.map(floor => {
    const lightingLevel = floor.id.match(/^nivel:([1-4])$/)?.[1];
    const stats = floorHistory.get(codeKey(floor.nombre)) ?? (lightingLevel ? histories[`tda${lightingLevel}`] : undefined);
    const spend = fromHistory(stats);
    const categories = Object.entries(stats?.category_energy_kwh ?? {}).sort((a, b) => b[1] - a[1]);
    const dominant = categories[0];
    const lines = document.conexiones_identificadas.filter(line => line.pisos_ids.includes(floor.id));
    return [floor.id, {
      spend,
      share: spend?.monthly != null && siteMonthly != null && siteMonthly > 0 ? 100 * spend.monthly / siteMonthly : null,
      dominant: dominant && stats && stats.energy_kwh > 0 && categoryNames[dominant[0]]
        ? `${Math.round(100 * dominant[1] / stats.energy_kwh)}% ${categoryNames[dominant[0]]}` : null,
      reserves: lines.filter(line => line.categoria === "reserva" && line.pisos_ids.length === 1).length,
    }] as const;
  }));
  return {
    rate,
    acceptsManualRate: invoiceRate === null,
    missingCostLabel: rate === null ? "Sin tarifa del período" : "Pendiente de lecturas",
    site,
    floors,
    forLine,
    forMeter: fromMeter,
    forBoard: (board: CadBoard) => boardBudget(board.id, new Set()) ?? measuredLines(linesByBoard.get(board.id) ?? []),
  };
}
