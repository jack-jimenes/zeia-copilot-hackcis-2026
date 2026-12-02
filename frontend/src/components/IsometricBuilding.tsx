"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { Maximize2 } from "lucide-react";
import { formatInfrastructureSpend, type InfrastructureSpend } from "@/lib/infrastructure";
import { Dots, FaceText, IsoFigure, Line, Plate, Solid } from "./iso/draw";
import {
  boxCorners,
  cylinder,
  dotGrid,
  fitProjection,
  insetPlan,
  iso,
  lineOnTop,
  rise,
  sideMatrix,
  slabOf,
  translateAlong,
  type LegendKey,
  type LineTone,
  type Plan,
  type Projection,
} from "./iso/iso-kit";
import { spring, useLoop, type Spring } from "./iso/live";
import { thermalLabel, type RackLevel, type RackModel, type ThermalStatus } from "./iso/rackModel";

const LEGEND_KEYS: LegendKey[] = [
  { mark: "red", label: "Foco térmico medido" },
  { mark: "green", label: "Medido · estable" },
  { mark: "blue", label: "Potencia de diseño (kW)" },
  { mark: "dim", label: "Sin submedidor" },
];

function accentLineTone(status: ThermalStatus): LineTone {
  if (status === "measured_hot") return "red";
  if (status === "measured_elevated") return "red";
  if (status === "measured_normal") return "green";
  if (status === "design_only") return "blue";
  return "lo";
}

function ledFill(status: ThermalStatus): string {
  switch (status) {
    case "measured_hot":
      return "#dc2626";
    case "measured_elevated":
      return "#d97706";
    case "measured_normal":
      return "#185640";
    case "design_only":
      return "#3b6e8c";
    case "unmetered":
      return "#94a39c";
  }
}

export function IsometricBuilding({
  rack,
  activeLevelId,
  onSelectLevel,
  onOpenZoom,
  technical = false,
  spendByLevel,
  showLevelList = true,
  fig = "FIG. 01",
  title = "BASTIDOR ELÉCTRICO · NIVELES",
}: {
  rack: RackModel;
  activeLevelId?: string;
  onSelectLevel: (level: RackLevel) => void;
  onOpenZoom?: (level: RackLevel) => void;
  technical?: boolean;
  spendByLevel?: ReadonlyMap<string, { spend: InfrastructureSpend | null }>;
  showLevelList?: boolean;
  fig?: string;
  title?: string;
}) {
  const levels = rack.levels;
  const [hoveredId, setHoveredId] = useState<string | null>(null);
  const spendingFocus = useMemo(() => spendByLevel ? [...levels]
    .filter(level => spendByLevel.get(level.id)?.spend?.period != null)
    .sort((a, b) => (spendByLevel.get(b.id)?.spend?.period ?? 0) - (spendByLevel.get(a.id)?.spend?.period ?? 0))[0] : undefined,
  [levels, spendByLevel]);
  const focused =
    levels.find((l) => l.id === hoveredId) ??
    levels.find((l) => l.id === activeLevelId) ??
    spendingFocus ??
    levels.find((l) => l.thermal === "measured_hot") ??
    levels[levels.length - 1] ??
    levels[0];

  // Real Anatomy spring physics for smooth physical tray slide-out
  const springsRef = useRef<Map<string, Spring>>(new Map());
  const trayRefs = useRef<Map<string, SVGGElement>>(new Map());

  // World dimensions for the precision rack
  const count = Math.max(1, levels.length);
  const trayPitch = count > 8 ? 11.5 : 13.5;
  const trayHeight = count > 8 ? 5.2 : 6.2;
  const rackW = 92;
  const rackD = 68;
  const baseZ = 8;
  const firstTrayZ = baseZ + 6;
  const topZ = firstTrayZ + count * trayPitch + 10;
  const slideDistance = 24;

  const svgWidth = 680;
  const svgHeight = Math.max(410, Math.min(620, 260 + count * 34));

  const P: Projection = useMemo(() => {
    const bounds = [
      ...boxCorners({ x: -10, y: -12, w: rackW + 22, d: rackD + slideDistance + 18, r: 0 }, 0, topZ + 8),
    ];
    return fitProjection(bounds, svgWidth, svgHeight, { pad: 26, headroom: 10, azimuth: 38, elevation: 27 });
  }, [rackW, rackD, slideDistance, topZ, svgWidth, svgHeight]);

  const kick = useLoop((dt, calm) => {
    let anyMoving = false;
    for (const level of levels) {
      let state = springsRef.current.get(level.id);
      if (!state) {
        state = { at: 0, rate: 0 };
        springsRef.current.set(level.id, state);
      }
      const isActive = level.id === activeLevelId;
      const isHover = level.id === hoveredId;
      const target = isActive ? slideDistance : isHover ? slideDistance * 0.58 : 0;
      const settled = spring(state, target, dt, 240, 24, calm);
      if (!settled) anyMoving = true;

      const el = trayRefs.current.get(level.id);
      if (el) {
        el.setAttribute("transform", state.at > 0.05 ? translateAlong(P, [0, state.at, 0]) : "");
      }
    }
    return anyMoving;
  }, false);

  // Kick animation loop whenever hover or selection changes
  useEffect(() => {
    kick();
  }, [hoveredId, activeLevelId, levels.length, kick]);

  // Static rack chassis geometry (computed once per layout)
  const chassis = useMemo(() => {
    const basePlan: Plan = { x: -4, y: -6, w: rackW + 8, d: rackD + 12, r: 4 };
    const topCapPlan: Plan = { x: -2, y: -4, w: rackW + 4, d: rackD + 8, r: 3 };
    const backWallPlan: Plan = { x: 0, y: -4, w: rackW, d: 6, r: 1.5 };
    const leftRailPlan: Plan = { x: 0, y: 2, w: 4.5, d: rackD - 4, r: 1 };

    const feet = [
      cylinder(2, 0, 3.6, 0, baseZ, P, 20),
      cylinder(rackW - 2, 0, 3.6, 0, baseZ, P, 20),
      cylinder(2, rackD, 3.6, 0, baseZ, P, 20),
      cylinder(rackW - 2, rackD, 3.6, 0, baseZ, P, 20),
    ];

    const pillars = [
      cylinder(2.2, 0.5, 2.2, baseZ + 4, topZ - baseZ - 4, P, 18),
      cylinder(rackW - 2.2, 0.5, 2.2, baseZ + 4, topZ - baseZ - 4, P, 18),
      cylinder(2.2, rackD - 2, 1.9, baseZ + 4, topZ - baseZ - 4, P, 18),
    ];

    const backBusbars = [18, 25, 32].map((bx) => ({
      x: bx,
      rod: cylinder(bx, 2.5, 1.15, baseZ + 4, topZ - baseZ - 6, P, 12),
      flow: rise([bx, 2.5], baseZ + 6, topZ - 4, P),
    }));

    const screwDots = [
      ...dotGrid(8, -2.5, 5, 1, 18, topZ + 3.2, P),
      ...dotGrid(6, rackD + 2.5, 5, 1, 19, baseZ + 4.1, P),
    ];

    return {
      base: slabOf(basePlan, baseZ, 4.2, P, 8, 0.7),
      backWall: slabOf(backWallPlan, baseZ + 4.2, topZ - baseZ - 4.2, P, 4, 0.4),
      leftRail: slabOf(leftRailPlan, baseZ + 4.2, 2.5, P, 4, 0.3),
      topCap: slabOf(topCapPlan, topZ, 3.2, P, 8, 0.6),
      feet,
      pillars,
      backBusbars,
      screwDots,
      baseTopGrid: Array.from({ length: 4 }, (_, i) =>
        lineOnTop([6 + i * 24, 4], [6 + i * 24, rackD - 4], baseZ + 4.2, P),
      ),
    };
  }, [P, rackW, rackD, baseZ, topZ]);

  // Precompute tray solids in true painter's order (bottom to top)
  const trays = useMemo(() => {
    return levels.map((level, index) => {
      const z = firstTrayZ + index * trayPitch;
      const trayPlan: Plan = {
        x: 6,
        y: 4,
        w: rackW - 12,
        d: rackD - 10,
        r: 2.2,
      };
      const wellPlan = insetPlan(trayPlan, 3.2);
      const handlePlan: Plan = {
        x: rackW / 2 - 11,
        y: trayPlan.y + trayPlan.d - 0.5,
        w: 22,
        d: 3.4,
        r: 1.1,
      };

      // Physical miniature board modules seated inside the tray well (proportional to real boards)
      const moduleCount = Math.min(6, Math.max(1, level.boards.length || level.loads.length || 1));
      const modGap = 2.4;
      const modW = Math.min(11.5, (wellPlan.w - (moduleCount - 1) * modGap - 6) / moduleCount);
      const modules = Array.from({ length: moduleCount }, (_, mIdx) => {
        const board = level.boards[mIdx];
        const mx = wellPlan.x + 3 + mIdx * (modW + modGap);
        const modThermal: ThermalStatus = board?.thermal ?? level.thermal;
        return {
          key: board?.id ?? `${level.id}-m-${mIdx}`,
          solid: slabOf({ x: mx, y: wellPlan.y + 4, w: modW, d: 18, r: 0.9 }, z + trayHeight, 2.2, P, 4, 0.25),
          thermal: modThermal,
          ledPos: iso([mx + modW / 2, wellPlan.y + 20.5, z + trayHeight + 2.3], P),
        };
      });

      const ledCenter = iso([trayPlan.x + trayPlan.w - 6, trayPlan.y + trayPlan.d + 0.1, z + trayHeight / 2], P);
      const faceMatrix = sideMatrix([trayPlan.x + 5, trayPlan.y + trayPlan.d + 0.2], z + trayHeight - 1.1, P, "left");
      const busTap = lineOnTop([25, 2.5], [25, trayPlan.y + 4], z + trayHeight * 0.6, P);

      return {
        level,
        z,
        tray: slabOf(trayPlan, z, trayHeight, P, 6, 0.45),
        wellLine: lineOnTop([wellPlan.x, wellPlan.y + wellPlan.d], [wellPlan.x + wellPlan.w, wellPlan.y + wellPlan.d], z + trayHeight, P),
        handle: slabOf(handlePlan, z + 1.4, trayHeight - 2.4, P, 4, 0.2),
        modules,
        ledCenter,
        faceMatrix,
        busTap,
      };
    });
  }, [levels, firstTrayZ, trayPitch, rackW, rackD, trayHeight, P]);

  if (!levels.length) return null;

  const levelSpend = (level: RackLevel) => spendByLevel ? spendByLevel.get(level.id)?.spend?.period ?? null : level.spendPen;
  const focusedSpend = focused ? spendByLevel?.get(focused.id)?.spend : null;
  const period = focused ? levelSpend(focused) : null;
  const readoutText = focused ? `${focused.name} · ${period !== null ? formatInfrastructureSpend(period) : "Sin costo disponible"}` : undefined;
  const openLevel = (level: RackLevel) => {
    onSelectLevel(level);
    onOpenZoom?.(level);
  };

  return (
    <div className="iso zeia-anatomy-wrap" data-theme="light">
      <Plate
        fig={fig}
        title={title}
        hint={onOpenZoom ? "Selecciona un piso para ampliar" : "Selecciona un piso para ver su gasto"}
        readout={readoutText}
        keys={technical ? LEGEND_KEYS : []}
        caption={
          focused && technical
            ? `${focused.name}${focused.detail ? ` (${focused.detail})` : ""} — ${thermalLabel(focused.thermal)}. ${focused.boards.length} tableros, ${focused.circuits.length} circuitos y ${focused.loads.length} cargas.`
            : undefined
        }
      >
        <div className="zeia-anatomy-grid">
          <div className="zeia-anatomy-figure">
            <IsoFigure width={svgWidth} height={svgHeight} label="Bastidor eléctrico isométrico por niveles">
              {/* 1. Leveling feet */}
              <g key="feet">
                {chassis.feet.map((foot, idx) => (
                  <Solid key={idx} paths={foot} tone="mid" crease="faint" />
                ))}
              </g>

              {/* 2. Heavy baseplate with ambient ground halo */}
              <Solid key="base" paths={chassis.base} tone="hi" crease="lo" halo />
              <g key="base-lines">
                {chassis.baseTopGrid.map((d, idx) => (
                  <Line key={idx} d={d} tone="faint" />
                ))}
              </g>

              {/* 3. Back structural wall + 3-phase vertical busbars */}
              <Solid key="backwall" paths={chassis.backWall} tone="mid" crease="faint" />
              <g key="busbars">
                {chassis.backBusbars.map((bus, idx) => (
                  <g key={bus.x}>
                    <Solid paths={bus.rod} tone="lo" crease="none" />
                    <Line
                      d={bus.flow}
                      tone={idx === 1 && levels.some((l) => l.thermal === "measured_hot") ? "red" : "green"}
                      flow
                    />
                  </g>
                ))}
              </g>
              <Solid key="left-rail" paths={chassis.leftRail} tone="lo" crease="faint" />

              {/* 4. Rear vertical guide pillars */}
              <g key="rear-pillars">
                <Solid paths={chassis.pillars[0]} tone="mid" crease="none" />
                <Solid paths={chassis.pillars[1]} tone="mid" crease="none" />
              </g>

              {/* 5. Physical pull-out drawer trays (bottom-to-top painter's order) */}
              <g key="trays">
                {trays.map(({ level, tray, wellLine, handle, modules, ledCenter, faceMatrix, busTap }) => {
                  const isFocused = focused?.id === level.id;
                  const isSelected = activeLevelId === level.id;
                  const isThermal = level.thermal === "measured_hot" || level.thermal === "measured_elevated";
                  const statusTone = accentLineTone(level.thermal);

                  return (
                    <g
                      key={level.id}
                      ref={(node) => {
                        if (node) trayRefs.current.set(level.id, node);
                        else trayRefs.current.delete(level.id);
                      }}
                      className={`zeia-tray ${isSelected ? "is-selected" : ""} ${level.isUnassignedCompartment ? "is-unassigned" : ""}`}
                      tabIndex={0}
                      role="button"
                      aria-pressed={isSelected}
                      aria-label={level.name}
                      onPointerEnter={() => setHoveredId(level.id)}
                      onPointerLeave={() => setHoveredId(null)}
                      onFocus={() => setHoveredId(level.id)}
                      onBlur={() => setHoveredId(null)}
                      onClick={() => openLevel(level)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" || e.key === " ") {
                          e.preventDefault();
                          openLevel(level);
                        }
                      }}
                    >
                      <Line d={busTap} tone={isFocused ? statusTone : "faint"} />
                      <Solid
                        paths={tray}
                        tone={isSelected || isFocused ? "hi" : "mid"}
                        crease="faint"
                        lit={isSelected || isFocused}
                      />
                      <Line d={wellLine} tone="faint" />

                      {/* Miniature physical board modules inside each tray */}
                      {modules.map((mod) => (
                        <g key={mod.key}>
                          <Solid
                            paths={mod.solid}
                            tone={mod.thermal === "measured_hot" ? "hi" : "lo"}
                            crease="none"
                            lit={isSelected}
                          />
                          <circle
                            cx={mod.ledPos[0]}
                            cy={mod.ledPos[1]}
                            r={mod.thermal === "measured_hot" ? 1.85 : 1.3}
                            fill={ledFill(mod.thermal)}
                            opacity={mod.thermal === "unmetered" ? 0.45 : 0.95}
                          />
                        </g>
                      ))}

                      {/* Front drawer handle + engraved mono plate + calibrated thermal LED */}
                      <Solid paths={handle} tone={isSelected ? "hi" : "lo"} crease="none" />
                      <FaceText transform={faceMatrix} size={3.8} tone={isSelected || isFocused ? "hi" : "mid"}>
                        {technical ? `${level.shortCode} · ${level.boards.length}T` : level.name}
                      </FaceText>
                      <circle
                        cx={ledCenter[0]}
                        cy={ledCenter[1]}
                        r={isThermal ? 3.2 : 2.3}
                        fill={ledFill(level.thermal)}
                        stroke="#ffffff"
                        strokeWidth={0.8}
                      />
                    </g>
                  );
                })}
              </g>

              {/* 6. Front left guide pillar + top machined cap + fastener dots */}
              <Solid key="front-pillar" paths={chassis.pillars[2]} tone="mid" crease="none" />
              <Solid key="top-cap" paths={chassis.topCap} tone="hi" crease="lo" />
              <Dots key="screws" points={chassis.screwDots} size={0.85} tone="mid" />
            </IsoFigure>
          </div>

          {/* Clean side instrument selector + live readout card (zero overlap with SVG) */}
          <aside className="zeia-rack-console" aria-label="Gasto del piso seleccionado">
            {focused && (
              <div className="zeia-rack-readout">
                {technical && <div className="flex items-center justify-between gap-2">
                  <span className={`zeia-thermal-pill ${focused.thermal}`}>
                    <span className="zeia-led" style={{ background: ledFill(focused.thermal) }} aria-hidden="true" />
                    {thermalLabel(focused.thermal)}
                  </span>
                  <span className="font-mono text-[11px] text-[#52675d]">{focused.shortCode}</span>
                </div>}
                <h3>{focused.name}</h3>
                {focused.detail && <p className="text-xs text-[#52675d]">{focused.detail}</p>}

                <dl className="zeia-rack-kpis">
                  <div>
                    <dt>Gasto del período</dt>
                    <dd>{period !== null ? formatInfrastructureSpend(period) : "Sin costo disponible"}</dd>
                  </div>
                  <div>
                    <dt>{spendByLevel ? "Proyección mensual" : "Gasto de madrugada"}</dt>
                    <dd>{spendByLevel
                      ? focusedSpend?.monthly != null ? `${formatInfrastructureSpend(focusedSpend.monthly)}/mes` : "—"
                      : focused.nightSpendPen !== null ? formatInfrastructureSpend(focused.nightSpendPen) : "—"}</dd>
                  </div>
                  <div>
                    <dt>Costo promedio por hora</dt>
                    <dd>{focusedSpend?.hourly != null ? `${formatInfrastructureSpend(focusedSpend.hourly)}/h` : "—"}</dd>
                  </div>
                  {technical && focused.liveKw !== null && <div><dt>Potencia en vivo</dt><dd>{focused.liveKw.toFixed(1)} kW</dd></div>}
                </dl>

                <button
                  type="button"
                  className="primary-action mt-3 w-full justify-center gap-2"
                  onClick={() => openLevel(focused)}
                >
                  <Maximize2 size={15} aria-hidden="true" />
                  Ver {focused.name}
                </button>
              </div>
            )}

            {showLevelList && <div className="zeia-rack-list" role="group" aria-label="Todos los pisos">
              <div className="zeia-rack-list-head">
                <span>Todos los niveles ({levels.length})</span>
                <small>Clic para deslizar</small>
              </div>
              <div className="zeia-rack-list-scroll">
                {[...levels].reverse().map((level) => {
                  const selected = level.id === activeLevelId;
                  return (
                    <button
                      key={level.id}
                      type="button"
                      aria-pressed={selected}
                      onPointerEnter={() => setHoveredId(level.id)}
                      onPointerLeave={() => setHoveredId(null)}
                      onClick={() => onSelectLevel(level)}
                      onDoubleClick={() => onOpenZoom?.(level)}
                    >
                      <span className="zeia-led" style={{ background: ledFill(level.thermal) }} aria-hidden="true" />
                      <span className="min-w-0 flex-1 truncate text-left">
                        <strong>{level.name}</strong>
                        <small>
                          {level.boards.length} tab · {level.circuits.length} circ
                        </small>
                      </span>
                      <span className="font-mono text-xs text-[#315846]">
                        {level.spendPen !== null ? formatInfrastructureSpend(level.spendPen) : "—"}
                      </span>
                    </button>
                  );
                })}
              </div>
            </div>}
          </aside>
        </div>
      </Plate>
    </div>
  );
}
