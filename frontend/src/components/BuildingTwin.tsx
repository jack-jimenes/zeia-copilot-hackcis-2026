"use client";

import { useEffect, useMemo, useRef, useState, type CSSProperties, type KeyboardEvent } from "react";
import { formatInfrastructureSpend } from "@/lib/infrastructure";
import type { CadCategory, CadFloor } from "@/lib/types";
import { Dots, Line, Plate, Solid } from "./iso/draw";
import {
  boxCorners, cylinder, fitProjection, iso, lineOnTop, pathOf, planOutline, ring, rise, segment, slabOf,
  translateAlong, type Plan, type Point3, type Projection,
} from "./iso/iso-kit";
import { spring, useInView, useLoop, useStillness, type Spring } from "./iso/live";

export type TwinLevel = {
  floor: CadFloor;
  /** Gasto mensual estimado; null cuando el piso no tiene lecturas. */
  monthly: number | null;
  reserves: number;
};

type Kind = "basement" | "storey" | "roof";

const W = 92;          // Ancho de la planta (eje x, mundo).
const D = 60;           // Profundidad de la planta (eje y).
const STOREY = 19;      // Altura entre losas.
const SLAB = 2.4;
const WALL = 11;
const GAP = 13;         // Separación al abrir un piso.
const RISER: [number, number] = [7, 7];
const VIEW_W = 600;

const CATEGORY_DOT: Record<CadCategory, string> = {
  climatizacion: "var(--twin-hvac)", iluminacion: "var(--twin-light)", emergencia: "var(--twin-emergency)",
  tomas: "var(--twin-outlets)", fuerza: "var(--twin-power)", seguridad: "var(--twin-security)", reserva: "var(--twin-reserve)",
};

const CATEGORY_LABEL: Record<CadCategory, string> = {
  climatizacion: "Climatización", iluminacion: "Iluminación", emergencia: "Emergencia",
  tomas: "Tomacorrientes", fuerza: "Fuerza y bombas", seguridad: "Seguridad", reserva: "Reserva",
};

function kindOf(floor: CadFloor): Kind {
  if (floor.orden < 0 || /^s[óo]tano\b/i.test(floor.nombre)) return "basement";
  if (/^azotea\b/i.test(floor.nombre)) return "roof";
  return "storey";
}

function shortName(floor: CadFloor) {
  if (/^s[óo]tano$/i.test(floor.nombre)) return "Sótano 1";
  return floor.nombre;
}

/** Mezcla del verde menta al coral según la parte del gasto del edificio. */
function heatColor(share: number) {
  const from = [188, 230, 170];
  const to = [236, 132, 92];
  const mix = from.map((value, index) => Math.round(value + (to[index] - value) * Math.min(1, Math.max(0, share))));
  return `rgb(${mix.join(" ")})`;
}

type Unit = { key: string; category: CadCategory; at: [number, number]; size: number; label: string };

/** Ubica hasta 12 equipos del piso en una grilla delante de los tableros, variando las categorías. */
function unitsOf(floor: CadFloor, kind: Kind): Unit[] {
  const byCategory = new Map<CadCategory, typeof floor.areas>();
  for (const area of floor.areas) {
    const category = area.categoria ?? "tomas";
    if (category === "reserva") continue;
    byCategory.set(category, [...(byCategory.get(category) ?? []), area]);
  }
  const picked: Array<{ id: string; category: CadCategory; name: string }> = [];
  const limit = kind === "roof" ? 8 : 12;
  for (let round = 0; picked.length < limit && round < 12; round++) {
    let added = false;
    for (const [category, areas] of byCategory) {
      const area = areas[round];
      if (area && picked.length < limit) {
        picked.push({ id: area.id, category, name: area.nombre });
        added = true;
      }
    }
    if (!added) break;
  }
  const columns = kind === "roof" ? 4 : 6;
  const x0 = 20;
  const y0 = 22;
  const stepX = (W - x0 - 8) / columns;
  const stepY = kind === "roof" ? 22 : 15;
  return picked.map((item, index) => ({
    key: item.id,
    category: item.category,
    label: item.name,
    at: [x0 + stepX * (index % columns) + stepX / 2, y0 + stepY * Math.floor(index / columns) + stepY / 2],
    size: kind === "roof" && item.category === "climatizacion" ? 7.2 : 3.6,
  }));
}

function bladePath(center: Point3, radius: number, angle: number, projection: Projection) {
  const parts: string[] = [];
  for (let blade = 0; blade < 3; blade++) {
    const a = angle + (blade * Math.PI * 2) / 3;
    parts.push(pathOf([
      iso(center, projection),
      iso([center[0] + Math.cos(a) * radius, center[1] + Math.sin(a) * radius, center[2]], projection),
    ]));
  }
  return parts.join("");
}

export function BuildingTwin({ levels, selected, onSelect, unassigned, siteMonthly }: {
  levels: TwinLevel[];
  selected: string;
  onSelect: (id: string) => void;
  unassigned?: TwinLevel;
  /** Gasto mensual de toda la sede: base del porcentaje, igual que en el detalle del piso. */
  siteMonthly?: number | null;
}) {
  const ordered = useMemo(() => [...levels].sort((a, b) => a.floor.orden - b.floor.orden), [levels]);
  const basements = ordered.filter(level => kindOf(level.floor) === "basement").length;
  const highest = Math.max(0, ...ordered.map(level => level.monthly ?? 0), unassigned?.monthly ?? 0);
  const total = siteMonthly ?? ordered.reduce((sum, level) => sum + (level.monthly ?? 0), 0) + (unassigned?.monthly ?? 0);
  const [hovered, setHovered] = useState<string | null>(null);
  const [idleSpot, setSpot] = useState<string | null>(null);
  const quietTicks = useRef(0);
  const wrapper = useRef<HTMLDivElement>(null);
  const inView = useInView(wrapper);
  const still = useStillness();
  const live = inView && !still;
  const spot = live ? idleSpot : null;

  const viewHeight = Math.round(Math.min(860, 330 + ordered.length * 52));
  const P: Projection = useMemo(() => {
    const bottom = -basements * STOREY - 6;
    const top = (ordered.length - basements) * STOREY + GAP + 12;
    const bounds: Point3[] = [
      ...boxCorners({ x: -32, y: -6, w: W + 38, d: D + 12, r: 0 }, bottom, top),
      [0, D + 46, 0], [0, D + 46, top - STOREY],
    ];
    return fitProjection(bounds, VIEW_W, viewHeight, { pad: 10, azimuth: 45, elevation: 26 });
  }, [ordered.length, basements, viewHeight]);

  const focusId = hovered ?? spot ?? selected;
  const focusIndex = ordered.findIndex(level => level.floor.id === focusId);
  const focused = ordered[focusIndex] ?? (unassigned?.floor.id === focusId ? unassigned : undefined);

  const storeys = useMemo(() => ordered.map((level, index) => {
    const kind = kindOf(level.floor);
    const z = (index - basements) * STOREY;
    const top = z + SLAB;
    const plan: Plan = { x: 0, y: 0, w: W, d: D, r: 2 };
    const boards = level.floor.tableros.slice(0, kind === "roof" ? 3 : 7);
    const cabinetW = 7.5;
    const cabinets = boards.map((board, slot) => {
      const x = 16 + slot * (cabinetW + 3.2);
      return {
        key: board.id,
        solid: slabOf({ x, y: 2.2, w: cabinetW, d: 4.6, r: 0.6 }, top, 7, P, 4, 0.2),
        led: iso([x + cabinetW / 2, 6.9, top + 5.2], P),
        door: segment([x + cabinetW / 2, 6.85, top + 0.8], [x + cabinetW / 2, 6.85, top + 6.4], P),
      };
    });
    const units = unitsOf(level.floor, kind).map(unit => {
      const [x, y] = unit.at;
      const round = unit.category === "climatizacion" || unit.category === "fuerza";
      const height = unit.category === "iluminacion" ? 1.2 : unit.category === "seguridad" ? 7 : round ? unit.size * 0.85 : 3.4;
      const solid = round
        ? cylinder(x, y, unit.size, top, height, P, 24)
        : slabOf({ x: x - unit.size, y: y - unit.size * 0.8, w: unit.size * 2, d: unit.size * 1.6, r: 0.7 }, top, height, P, 4, 0.2);
      const crown: Point3 = [x, y, top + height];
      return {
        ...unit,
        solid,
        dot: iso(crown, P),
        fan: unit.category === "climatizacion" ? { center: crown, radius: unit.size * 0.72, ring: ring(x, y, unit.size * 0.78, top + height, P, 28) } : null,
      };
    }).sort((a, b) => (a.at[0] + a.at[1]) - (b.at[0] + b.at[1]));
    const tagAnchor = iso([0, D, z + SLAB / 2], P);
    return {
      level, kind, z, top, index,
      slab: slabOf(plan, z, SLAB, P, 6, 0.4),
      deck: planOutline(plan, top, P, 6),
      backWall: kind === "roof" ? slabOf({ x: 0, y: 0, w: W, d: 1.4, r: 0 }, top, 2.6, P, 2)
        : slabOf({ x: 0, y: 0, w: W, d: 1.6, r: 0 }, top, WALL, P, 2),
      sideWall: kind === "roof" ? slabOf({ x: 0, y: 0, w: 1.4, d: D, r: 0 }, top, 2.6, P, 2)
        : slabOf({ x: 0, y: 0, w: 1.6, d: D, r: 0 }, top, WALL, P, 2),
      frontParapet: kind === "roof" ? slabOf({ x: 0, y: D - 1.4, w: W, d: 1.4, r: 0 }, top, 2.6, P, 2) : null,
      sideParapet: kind === "roof" ? slabOf({ x: W - 1.4, y: 0, w: 1.4, d: D - 1.4, r: 0 }, top, 2.6, P, 2) : null,
      mullions: kind === "roof" ? [] : Array.from({ length: 9 }, (_, step) => {
        const x = 10 + step * ((W - 20) / 8);
        return segment([x, 1.6, top + 1.4], [x, 1.6, top + WALL - 1.2], P);
      }),
      sideMullions: kind === "roof" ? [] : Array.from({ length: 6 }, (_, step) => {
        const y = 9 + step * ((D - 18) / 5);
        return segment([1.6, y, top + 1.4], [1.6, y, top + WALL - 1.2], P);
      }),
      hatch: kind === "basement" ? Array.from({ length: 12 }, (_, step) => {
        const x = 4 + step * 8.4;
        return segment([x, D, z + 0.2], [x + 2.4, D, z + SLAB - 0.2], P);
      }) : [],
      riser: kind === "roof" ? cylinder(RISER[0], RISER[1], 1.6, top, 3, P, 16)
        : cylinder(RISER[0], RISER[1], 1.6, top, STOREY - SLAB, P, 16),
      riserFlow: rise(RISER, top, kind === "roof" ? top + 3 : z + STOREY, P),
      tap: cabinets.length ? pathOf([iso([RISER[0], RISER[1], top + 5], P), iso([RISER[0], 4.5, top + 5], P), iso([16, 4.5, top + 5], P)]) : "",
      cabinets,
      units,
      tag: { x: tagAnchor[0], y: tagAnchor[1] },
    };
  }), [ordered, basements, P]);

  const ground = useMemo(() => {
    const bottom = -basements * STOREY - 5;
    return {
      pad: slabOf({ x: -8, y: -8, w: W + 16, d: D + 16, r: 4 }, bottom, 3, P, 8, 0.6),
      plane: pathOf([[-22, -22], [W + 22, -22], [W + 22, D + 22], [-22, D + 22]].map(([x, y]) => iso([x, y, 0], P)), true),
      rim: planOutline({ x: -22, y: -22, w: W + 44, d: D + 44, r: 0 }, 0, P, 2),
      ticks: Array.from({ length: 19 }, (_, step) => lineOnTop([-22 + step * ((W + 44) / 18), D + 22], [-22 + step * ((W + 44) / 18), D + 22 - (step % 3 === 0 ? 4 : 2)], 0, P)),
      spine: rise(RISER, bottom + 3, (ordered.length - basements) * STOREY, P),
      transformer: slabOf({ x: -30, y: D - 30, w: 16, d: 14, r: 1.2 }, 0, 11, P, 4, 0.4),
      fins: Array.from({ length: 5 }, (_, step) => segment([-30 + 2.5 + step * 2.8, D - 16, 1.5], [-30 + 2.5 + step * 2.8, D - 16, 9.5], P)),
      feed: pathOf([iso([-14, D - 23, 6], P), iso([-4, D - 23, 6], P), iso([-4, RISER[1], 6], P), iso([RISER[0], RISER[1], 6], P)]),
      crate: unassigned ? slabOf({ x: W + 10, y: D - 26, w: 14, d: 12, r: 1 }, 0, 8, P, 4, 0.4) : null,
      crateTag: iso([W + 24, D - 20, 4], P),
    };
  }, [basements, ordered.length, P, unassigned]);

  // Resortes por piso: los pisos sobre el enfocado suben para abrir una ventana al interior.
  const springs = useRef(new Map<string, Spring>());
  const groups = useRef(new Map<string, SVGGElement>());
  const fans = useRef(new Map<string, { node: SVGPathElement; center: Point3; radius: number; speed: number; angle: number }>());
  const liveRef = useRef(live);
  useEffect(() => { liveRef.current = live; }, [live]);
  const focusRef = useRef(focusIndex);
  useEffect(() => { focusRef.current = focusIndex; }, [focusIndex]);

  const kick = useLoop((dt, calm) => {
    let moving = false;
    ordered.forEach((level, index) => {
      let state = springs.current.get(level.floor.id);
      if (!state) springs.current.set(level.floor.id, state = { at: 0, rate: 0 });
      const target = focusRef.current >= 0 && index > focusRef.current ? GAP : 0;
      if (!spring(state, target, dt, 190, 21, calm)) moving = true;
      groups.current.get(level.floor.id)?.setAttribute("transform", state.at > 0.02 ? translateAlong(P, [0, 0, state.at]) : "");
    });
    if (liveRef.current) {
      for (const fan of fans.current.values()) {
        fan.angle += dt * fan.speed;
        fan.node.setAttribute("d", bladePath(fan.center, fan.radius, fan.angle, P));
      }
    }
    return moving || liveRef.current;
  }, live);

  useEffect(() => { kick(); }, [focusIndex, kick, P]);

  // Recorrido en reposo: cuando nadie toca el edificio, se ilumina un piso tras otro.
  useEffect(() => {
    if (!live) return;
    quietTicks.current = 0;
    const timer = window.setInterval(() => {
      quietTicks.current += 1;
      if (quietTicks.current < 3) return;
      setSpot(current => {
        const withSpend = ordered.filter(level => level.monthly != null);
        const pool = withSpend.length ? withSpend : ordered;
        const at = pool.findIndex(level => level.floor.id === current);
        return pool[(at + 1) % pool.length]?.floor.id ?? null;
      });
    }, 2600);
    return () => window.clearInterval(timer);
  }, [live, ordered]);

  function touch() {
    quietTicks.current = 0;
    setSpot(null);
  }

  function choose(id: string) {
    touch();
    onSelect(id);
  }

  function onKey(event: KeyboardEvent, id: string, index: number) {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      choose(id);
    } else if (event.key === "ArrowUp" || event.key === "ArrowDown") {
      event.preventDefault();
      const next = ordered[index + (event.key === "ArrowUp" ? 1 : -1)];
      if (next) {
        choose(next.floor.id);
        requestAnimationFrame(() => groups.current.get(next.floor.id)?.focus());
      }
    }
  }

  const share = (level?: TwinLevel) => level?.monthly != null && total > 0 ? level.monthly / total : null;
  const focusedShare = share(focused);
  const readout = focused
    ? `${shortName(focused.floor)} · ${focused.monthly != null ? `${formatInfrastructureSpend(focused.monthly)}/mes` : "sin lecturas"}${focusedShare != null ? ` · ${(focusedShare * 100).toFixed(1)}%` : ""}`
    : "";

  return <div ref={wrapper} className="iso cad-twin" data-theme="zeia" data-tour="cad-twin"
    onPointerMove={() => { quietTicks.current = 0; }}>
    <Plate fig="FIG. 01" title="Gemelo eléctrico" hint="Toca un piso para abrir su plano" readout={readout}>
      <svg className="iso-svg cad-twin-svg" viewBox={`0 0 ${VIEW_W} ${viewHeight}`} role="group"
        aria-label="Edificio por pisos. Cada losa brilla según su gasto mensual.">
        <defs>
          <radialGradient id="twin-glow" cx="50%" cy="50%" r="50%">
            <stop offset="0%" stopColor="var(--twin-glow)" stopOpacity=".55"/>
            <stop offset="100%" stopColor="var(--twin-glow)" stopOpacity="0"/>
          </radialGradient>
        </defs>
        <ellipse className="cad-twin-aura" cx={VIEW_W / 2} cy={viewHeight * 0.6} rx={VIEW_W * 0.46} ry={viewHeight * 0.28} fill="url(#twin-glow)"/>
        <Solid paths={ground.pad} tone="mid" crease="faint" halo/>
        <g data-tour="cad-riser" className="cad-twin-spine"><Line d={ground.spine} tone="faint" dashed/></g>
        <Solid paths={ground.transformer} tone="mid" crease="faint"/>
        {ground.fins.map((d, index) => <Line key={index} d={d} tone="lo"/>)}
        <Line d={ground.feed} tone="green" flow className="cad-twin-feed"/>

        {storeys.map(storey => {
          const { level, kind } = storey;
          const id = level.floor.id;
          const isSelected = id === selected;
          const isFocus = id === focusId;
          const levelShare = share(level);
          const heat = level.monthly != null && highest > 0 ? level.monthly / highest : null;
          const unitsVisible = isFocus || isSelected || kind === "roof" || storey.index === ordered.length - 1;
          return <g key={id} className="cad-twin-storey" data-kind={kind} data-selected={isSelected || undefined}
            data-focus={isFocus || undefined} data-pending={level.monthly == null || undefined}
            ref={node => { if (node) groups.current.set(id, node); else groups.current.delete(id); }}
            role="button" tabIndex={0} aria-pressed={isSelected}
            aria-label={`${shortName(level.floor)}: ${level.monthly != null ? `${formatInfrastructureSpend(level.monthly)} al mes` : "pendiente de lecturas"}`}
            onPointerEnter={() => { touch(); setHovered(id); }} onPointerLeave={() => setHovered(null)}
            onFocus={() => { touch(); setHovered(id); }} onBlur={() => setHovered(null)}
            onClick={() => choose(id)} onKeyDown={event => onKey(event, id, storey.index)}
            style={{ "--heat": heat != null ? heatColor(heat) : "transparent", "--heat-alpha": heat != null ? 0.18 + heat * 0.6 : 0 } as CSSProperties}>
            <Solid paths={storey.slab} tone={isSelected ? "hi" : "mid"} crease="faint" lit={isSelected || isFocus}/>
            <path className="cad-twin-heat" d={storey.deck}/>
            {level.monthly == null && <path className="cad-twin-pending" d={storey.deck}/>}
            {storey.hatch.map((d, index) => <Line key={index} d={d} tone="lo"/>)}
            <Solid paths={storey.backWall} tone="lo" crease="none"/>
            <Solid paths={storey.sideWall} tone="lo" crease="none"/>
            {storey.mullions.map((d, index) => <Line key={`m${index}`} d={d} tone="faint"/>)}
            {storey.sideMullions.map((d, index) => <Line key={`s${index}`} d={d} tone="faint"/>)}
            <Solid paths={storey.riser} tone="mid" crease="none"/>
            <Line d={storey.riserFlow} tone="green" flow className="cad-twin-flow"/>
            {storey.tap && <Line d={storey.tap} tone={isFocus || isSelected ? "green" : "faint"} flow={isFocus || isSelected}/>}
            {storey.cabinets.map(cabinet => <g key={cabinet.key}>
              <Solid paths={cabinet.solid} tone={isFocus ? "hi" : "mid"} crease="none" lit={isSelected}/>
              <Line d={cabinet.door} tone="faint"/>
              <circle className="cad-twin-led" cx={cabinet.led[0]} cy={cabinet.led[1]} r={1.5}/>
            </g>)}
            {unitsVisible && storey.units.map(unit => <g key={unit.key} className="cad-twin-unit">
              <title>{`${unit.label} · ${CATEGORY_LABEL[unit.category]}`}</title>
              <Solid paths={unit.solid} tone={isFocus ? "hi" : "mid"} crease="none"/>
              {unit.fan && <>
                <path className="iso-line" data-tone="faint" d={unit.fan.ring}/>
                <path className="iso-line cad-twin-fan" data-tone="mid"
                  ref={node => {
                    const key = `${id}/${unit.key}`;
                    if (node) fans.current.set(key, { node, center: unit.fan!.center, radius: unit.fan!.radius,
                      speed: 2 + (heat ?? 0.3) * 7, angle: fans.current.get(key)?.angle ?? Math.random() * 6 });
                    else fans.current.delete(key);
                  }}
                  d={bladePath(unit.fan.center, unit.fan.radius, 0, P)}/>
              </>}
              <circle className="cad-twin-dot" cx={unit.dot[0]} cy={unit.dot[1]} r={kind === "roof" ? 2.2 : 1.6}
                style={{ fill: CATEGORY_DOT[unit.category] }}/>
            </g>)}
            {storey.frontParapet && <Solid paths={storey.sideParapet!} tone="mid" crease="none"/>}
            {storey.frontParapet && <Solid paths={storey.frontParapet} tone="mid" crease="none"/>}
            <g className="cad-twin-tag" transform={`translate(${storey.tag.x} ${storey.tag.y})`}>
              <path className="cad-twin-tag-lead" d={`M0 0h-16`}/>
              <text x={-20} y={-2} textAnchor="end" className="cad-twin-tag-name">{shortName(level.floor)}</text>
              <text x={-20} y={11} textAnchor="end" className="cad-twin-tag-value">
                {level.monthly != null ? `${formatInfrastructureSpend(level.monthly)}${levelShare != null ? ` · ${(levelShare * 100).toFixed(0)}%` : ""}` : "sin lecturas"}
              </text>
            </g>
          </g>;
        })}

        {unassigned && ground.crate && <g className="cad-twin-storey cad-twin-crate" role="button" tabIndex={0}
          data-selected={unassigned.floor.id === selected || undefined}
          aria-label={`${unassigned.floor.nombre}: equipos sin piso en el plano`}
          onPointerEnter={() => { touch(); setHovered(unassigned.floor.id); }} onPointerLeave={() => setHovered(null)}
          onClick={() => choose(unassigned.floor.id)}
          onKeyDown={event => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); choose(unassigned.floor.id); } }}>
          <title>{unassigned.floor.nombre}</title>
          <Solid paths={ground.crate} tone="mid" crease="faint" lit={unassigned.floor.id === selected}/>
          <Dots points={[ground.crateTag]} size={1.6} tone="hi" pulse/>
        </g>}
        <path className="cad-twin-grade" d={ground.plane}/>
        {live && <g className="cad-twin-pulses" aria-hidden="true">
          {[0, 1.4, 2.8].map(delay => <circle key={delay} r={2.6} className="cad-twin-pulse">
            <animateMotion dur="4.2s" begin={`${delay}s`} repeatCount="indefinite" path={`${ground.feed}${ground.spine.replace(/^M/, "L")}`}/>
          </circle>)}
        </g>}
        <path className="iso-line" data-tone="lo" d={ground.rim}/>
        {ground.ticks.map((d, index) => <Line key={index} d={d} tone="faint"/>)}
      </svg>
    </Plate>
    <ul className="cad-twin-legend" aria-label="Leyenda">
      <li><span className="cad-twin-swatch" data-heat/>Más gasto del edificio</li>
      <li><span className="cad-twin-swatch" data-flow/>Energía por el montante</li>
      {(["climatizacion", "iluminacion", "tomas", "fuerza"] as CadCategory[]).map(category =>
        <li key={category}><span className="cad-twin-chip-dot" style={{ background: CATEGORY_DOT[category] }}/>{CATEGORY_LABEL[category]}</li>)}
    </ul>
  </div>;
}

/** Lista compacta de pisos: la misma selección que el edificio, legible en celular y con teclado. */
export function TwinFloorRail({ levels, selected, onSelect, controls, missingLabel = "Sin lecturas" }: {
  levels: TwinLevel[]; selected: string; onSelect: (id: string) => void; controls: string;
  /** Texto cuando un piso no tiene gasto: sin lecturas, o sin tarifa para valorizarlas. */
  missingLabel?: string;
}) {
  const ordered = [...levels].sort((a, b) =>
    Number(a.floor.id === "sin-piso") - Number(b.floor.id === "sin-piso") || b.floor.orden - a.floor.orden);
  const highest = Math.max(0, ...ordered.map(level => level.monthly ?? 0));
  return <ul className="cad-twin-rail" data-tour="cad-floors" aria-label="Pisos del edificio">
    {ordered.map(level => {
      const heat = level.monthly != null && highest > 0 ? level.monthly / highest : null;
      return <li key={level.floor.id}>
        <button type="button" aria-pressed={level.floor.id === selected} aria-controls={controls}
          onClick={() => onSelect(level.floor.id)}
          style={{ "--heat": heat != null ? heatColor(heat) : "#c5d3c9", "--fill": `${Math.round((heat ?? 0) * 100)}%` } as CSSProperties}>
          <strong>{shortName(level.floor)}</strong>
          <span data-missing={level.monthly == null || undefined}>
            {level.monthly != null ? `${formatInfrastructureSpend(level.monthly)}/mes` : missingLabel}
          </span>
          <small>{level.reserves} en reserva</small>
          <i aria-hidden="true"/>
        </button>
      </li>;
    })}
  </ul>;
}
