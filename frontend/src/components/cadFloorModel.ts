import type { CadArea, CadBoard, CadCategory, CadConnection, CadExecutive, CadFloor } from "@/lib/types";

export const loadLabels = {
  climatizacion: "Climatización",
  fuerza: "Fuerza",
  iluminacion: "Iluminación",
  tomas: "Tomacorrientes",
  emergencia: "Emergencia",
  seguridad: "Seguridad y comunicaciones",
  general: "Otras cargas",
} satisfies Record<Exclude<CadCategory, "reserva"> | "general", string>;

export type LoadCategory = keyof typeof loadLabels;
export const loadTone = (category: LoadCategory) =>
  category === "climatizacion" || category === "fuerza" ? "dedicated" : "standard";
export const loadCategory = (category?: CadCategory | null): LoadCategory =>
  category && category !== "reserva" ? category : "general";

export function equipmentName(area: CadArea) {
  const room = area.ambiente?.toLocaleLowerCase("es-PE");
  if (room !== area.nombre.toLocaleLowerCase("es-PE")) return area.nombre;
  return area.categoria ? loadLabels[loadCategory(area.categoria)] : "Equipo sin clasificar";
}

const namedBoards: Record<string, string> = {
  tdf: "Fuerza Central", tdst3: "Oficinas", tdfe: "Fuerza de emergencia", tgtr1: "Suministro de tienda",
  tgetr1: "Suministro de emergencia", tgtr2: "Climatización central", ttatr1: "Acometida principal",
  tfbahp: "Bombas primarias", tfbahs: "Bombas secundarias", tfumas1: "Manejadora de aire 1",
  tfumas2: "Manejadora de aire 2", tfvm: "Ventilación mecánica",
};

function boardFunction(board: CadBoard, lines: CadConnection[]) {
  const code = board.codigo.toLowerCase().replace(/[^a-z0-9]/g, "");
  if (namedBoards[code]) return namedBoards[code];
  if (/^tda\d+$/.test(code)) return "Iluminación";
  const name = board.nombre.replace(board.codigo, "").trim().replace(/^[\s:–-]+|[\s:–-]+$/g, "");
  if (name && !/^tablero(?: de distribución)?$/i.test(name)) return name;
  const categories = new Set(lines.flatMap(line => line.categoria ? [loadCategory(line.categoria)] : []));
  return categories.size === 1 ? loadLabels[[...categories][0]] : "Distribución";
}

export interface PlanWire {
  line: CadConnection;
  equipment?: CadArea;
  destination?: string;
  category: LoadCategory;
}

export function floorModel(document: CadExecutive, floor: CadFloor) {
  const byBoard = new Map<string, CadConnection[]>();
  for (const line of document.conexiones_identificadas) {
    if (line.categoria === "reserva") continue;
    const outgoing = byBoard.get(line.tablero_id) ?? [];
    outgoing.push(line);
    byBoard.set(line.tablero_id, outgoing);
  }
  const floorAreas = new Map(floor.areas.map(area => [area.id, area]));
  const floorBoardIds = new Set(floor.tableros.map(board => board.id));
  const locations = new Map(document.tableros.map(board => {
    const resolved = board.pisos_ubicacion_ids;
    const listed = document.pisos.filter(level => level.tableros.some(row => row.id === board.id));
    return [board.id, resolved ?? (listed.length === 1 ? [listed[0].id] : [])];
  }));
  const lines = document.conexiones_identificadas.filter(line => line.categoria !== "reserva" && line.pisos_ids.includes(floor.id));
  const wires: PlanWire[] = [];
  const inPlan = new Set(floor.tableros
    .filter(board => locations.get(board.id)?.includes(floor.id) || !locations.get(board.id)?.length)
    .map(board => board.id));
  for (const line of lines) {
    const target = line.tablero_destino_id;
    const downstream = target ? new Set((byBoard.get(target) ?? []).flatMap(child => child.areas_ids)) : new Set<string>();
    const direct = line.areas_directas_ids ?? line.areas_ids.filter(id => !downstream.has(id));
    for (const id of direct) {
      const area = floorAreas.get(id);
      if (area) wires.push({ line, equipment: area, category: loadCategory(line.categoria ?? area.categoria) });
    }
    if (target && target !== line.tablero_id && inPlan.has(target)) {
      wires.push({ line, destination: target, category: loadCategory(line.categoria) });
    }
  }
  for (const { line } of wires) inPlan.add(line.tablero_id);

  const boards = document.tableros.filter(board => inPlan.has(board.id) || floorBoardIds.has(board.id)
    && lines.some(line => line.tablero_id === board.id && line.areas_ids.some(id => floorAreas.has(id))))
    .map(board => {
      const home = locations.get(board.id)?.filter(id => id !== "sin-piso") ?? [];
      const riser = home.length > 0 && !home.includes(floor.id);
      const name = boardFunction(board, byBoard.get(board.id) ?? []);
      return {
        id: board.id, code: board.codigo, name: riser ? `Desde ${name}` : name, riser,
        unlocated: !home.length && floor.id !== "sin-piso",
      };
    }).sort((left, right) => Number(left.riser) - Number(right.riser)
      || Number(left.unlocated) - Number(right.unlocated) || left.code.localeCompare(right.code, "es", { numeric: true }));

  const rooms = new Map<string, CadArea[]>();
  for (const area of floor.areas) {
    const room = area.ambiente ?? "Ambiente por confirmar";
    const equipment = rooms.get(room) ?? [];
    equipment.push(area);
    rooms.set(room, equipment);
  }
  const orderedRooms = [...rooms.entries()].sort(([left], [right]) =>
    Number(left === "Ambiente por confirmar") - Number(right === "Ambiente por confirmar") || left.localeCompare(right, "es"));
  return { lines, wires, boards, rooms: orderedRooms, byBoard };
}

export function affectedRooms(document: CadExecutive, line: CadConnection, floorId: string) {
  const served = new Set(line.areas_ids);
  return [...new Set(document.pisos.flatMap(floor => floor.areas.flatMap(area => {
    if (!served.has(area.id)) return [];
    const name = area.ambiente ?? `${equipmentName(area)} · ambiente por confirmar`;
    return [floor.id === floorId ? name : `${name} (${floor.nombre})`];
  })))];
}
