"use client";

import { useEffect, useId, useMemo, useRef, useState } from "react";
import { AlertTriangle, Box, CircuitBoard, Droplets, Flame, Lightbulb, Plug, Radio, Search, Snowflake, X, Zap } from "lucide-react";
import { formatDesignPower, formatInfrastructureSpend } from "@/lib/infrastructure";
import { circuitPrimaryReadout, thermalLabel, type RackLevel, type RackModel, type ThermalStatus } from "./iso/rackModel";

const CATEGORY_META = {
  climatizacion: { icon: Snowflake, color: "#215a75" },
  iluminacion: { icon: Lightbulb, color: "#79551c" },
  emergencia: { icon: Lightbulb, color: "#9c542c" },
  tomas: { icon: Plug, color: "#2d6350" },
  fuerza: { icon: Droplets, color: "#344e7e" },
  seguridad: { icon: Radio, color: "#674e7a" },
  reserva: { icon: Box, color: "#52635a" },
  general: { icon: Zap, color: "#185640" },
} as const;

function ledColor(status: ThermalStatus): string {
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

function surfaceStyle(status: ThermalStatus, heatmapMode: boolean) {
  if (!heatmapMode) {
    return { fill: "#ffffff", stroke: "#8aa395", glow: "none" };
  }
  switch (status) {
    case "measured_hot":
      return { fill: "#fef2f2", stroke: "#dc2626", glow: "url(#zeia-zoom-red)" };
    case "measured_elevated":
      return { fill: "#fffbeb", stroke: "#d97706", glow: "url(#zeia-zoom-amber)" };
    case "measured_normal":
      return { fill: "#eff7f2", stroke: "#185640", glow: "url(#zeia-zoom-green)" };
    case "design_only":
      return { fill: "#f2f6fa", stroke: "#3b6e8c", glow: "none" };
    case "unmetered":
      return { fill: "#f7f8f6", stroke: "#b7c4bc", glow: "none" };
  }
}

export function FloorZoomModal({
  open,
  rack,
  selectedLevelId,
  initialBoardId,
  initialCircuitId,
  onSelectLevelId,
  onOpenReview,
  onClose,
}: {
  open: boolean;
  rack: RackModel;
  selectedLevelId: string | null;
  initialBoardId?: string | null;
  initialCircuitId?: string | null;
  onSelectLevelId: (id: string) => void;
  onOpenReview?: () => void;
  onClose: () => void;
}) {
  const titleId = useId();
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [mode, setMode] = useState<"heatmap" | "trace">("heatmap");
  const [boardChoice, setBoardChoice] = useState<string | null>(null);
  const [circuitChoice, setCircuitChoice] = useState<string | null>(null);
  const [circuitSearch, setCircuitSearch] = useState("");

  const level: RackLevel | undefined = rack.levels.find((l) => l.id === selectedLevelId) ?? rack.levels[0];
  const boards = useMemo(() => level?.boards ?? [], [level]);
  const activeBoard =
    boards.find((b) => b.id === (boardChoice ?? initialBoardId)) ??
    [...boards].sort((a, b) => b.circuits.length - a.circuits.length)[0];

  const boardCircuits = useMemo(() => {
    if (!level) return [];
    const base = activeBoard ? activeBoard.circuits : level.circuits;
    const q = circuitSearch.trim().toLowerCase();
    if (!q) return base;
    return base.filter(
      (c) => c.code.toLowerCase().includes(q) || c.name.toLowerCase().includes(q) || c.boardCode.toLowerCase().includes(q),
    );
  }, [level, activeBoard, circuitSearch]);

  const activeCircuit =
    boardCircuits.find((c) => c.id === (circuitChoice ?? initialCircuitId)) ?? boardCircuits[0] ?? null;

  // Loads linked to the active board (or all loads on the level if none explicitly linked)
  const displayedLoads = useMemo(() => {
    if (!level) return [];
    if (!activeBoard) return level.loads;
    const ids = new Set(activeBoard.circuits.flatMap((c) => c.loadIds));
    const linked = level.loads.filter((l) => ids.has(l.id));
    return linked.length ? linked : level.loads;
  }, [level, activeBoard]);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (open && !dialog.open) {
      dialog.showModal();
    } else if (!open && dialog.open) {
      dialog.close();
    }
  }, [open]);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    const handleClose = () => {
      dialog.returnValue = "";
      onClose();
    };
    dialog.addEventListener("close", handleClose);

    let cleanupFallback: (() => void) | undefined;
    if (!("closedBy" in HTMLDialogElement.prototype)) {
      const outside = (e: PointerEvent) => {
        const r = dialog.getBoundingClientRect();
        return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
      };
      let pressedOutside = false;
      const onDown = (e: PointerEvent) => {
        pressedOutside = outside(e);
      };
      const onUp = (e: PointerEvent) => {
        if (pressedOutside && outside(e)) dialog.close();
      };
      dialog.addEventListener("pointerdown", onDown);
      dialog.addEventListener("pointerup", onUp);
      cleanupFallback = () => {
        dialog.removeEventListener("pointerdown", onDown);
        dialog.removeEventListener("pointerup", onUp);
      };
    }

    return () => {
      dialog.removeEventListener("close", handleClose);
      cleanupFallback?.();
    };
  }, [onClose]);

  const dialogProps = { closedby: "any" } as Record<string, string>;

  // SVG blueprint geometry for loads connected to active board
  const cols = displayedLoads.length <= 1 ? 1 : 2;
  const cardW = cols === 1 ? 516 : 254;
  const cardH = 88;
  const gap = 14;
  const topY = 92;
  const rows = Math.max(1, Math.ceil(displayedLoads.length / cols));
  const svgW = 550;
  const svgH = topY + rows * (cardH + gap) + 22;
  const activeLoadIds = new Set(activeCircuit?.loadIds ?? []);

  return (
    <dialog ref={dialogRef} aria-labelledby={titleId} className="zeia-zoom-dialog" {...dialogProps}>
      {level && (
        <div className="zeia-zoom-shell">
          <header className="zeia-zoom-header">
            <div>
              <p className="zeia-zoom-eyebrow">
                Instrumento de Nivel · {level.shortCode}
                {level.detail ? ` · ${level.detail}` : ""}
              </p>
              <h1 id={titleId}>{level.name}</h1>
            </div>
            <div className="zeia-zoom-actions">
              <div className="unifilar-filter" role="group" aria-label="Modo de visualización">
                <button type="button" aria-pressed={mode === "heatmap"} onClick={() => setMode("heatmap")}>
                  Mapa de Calor
                </button>
                <button type="button" aria-pressed={mode === "trace"} onClick={() => setMode("trace")}>
                  Trazado de Circuitos
                </button>
              </div>
              <button
                type="button"
                className="zeia-zoom-close"
                aria-label="Cerrar vista de zoom"
                onClick={() => dialogRef.current?.close()}
              >
                <X size={18} aria-hidden="true" />
              </button>
            </div>
          </header>

          {/* All levels switcher (zero truncation) */}
          <nav className="zeia-zoom-tabs" aria-label="Cambiar de nivel">
            {[...rack.levels].reverse().map((item) => (
              <button
                key={item.id}
                type="button"
                aria-pressed={item.id === level.id}
                onClick={() => {
                  onSelectLevelId(item.id);
                  setBoardChoice(null);
                  setCircuitChoice(null);
                  setCircuitSearch("");
                }}
              >
                <span className="zeia-led" style={{ background: ledColor(item.thermal) }} aria-hidden="true" />
                {item.name}
              </button>
            ))}
          </nav>

          <div className="zeia-zoom-body">
            {/* LEFT PANEL: DIN Rail of Boards + Clean Loads SVG */}
            <div className="zeia-zoom-left">
              {boards.length > 0 && (
                <div className="zeia-din-rail" role="group" aria-label="Tableros del nivel">
                  <span className="zeia-din-label">Tableros en este nivel ({boards.length})</span>
                  <div className="zeia-din-modules">
                    {boards.map((board) => (
                      <button
                        key={board.id}
                        type="button"
                        aria-pressed={activeBoard?.id === board.id}
                        onClick={() => {
                          setBoardChoice(board.id);
                          setCircuitChoice(null);
                        }}
                      >
                        <span className="zeia-led" style={{ background: ledColor(board.thermal) }} aria-hidden="true" />
                        <CircuitBoard size={14} aria-hidden="true" />
                        <strong>{board.code}</strong>
                        <small>{board.circuits.length}</small>
                      </button>
                    ))}
                  </div>
                </div>
              )}

              <div className="zeia-zoom-canvas">
                {displayedLoads.length > 0 ? (
                  <svg viewBox={`0 0 ${svgW} ${svgH}`} role="img" aria-label={`Cargas de ${level.name}`}>
                    <defs>
                      <radialGradient id="zeia-zoom-red" cx="50%" cy="50%" r="55%">
                        <stop offset="0%" stopColor="#dc2626" stopOpacity="0.22" />
                        <stop offset="100%" stopColor="#dc2626" stopOpacity="0" />
                      </radialGradient>
                      <radialGradient id="zeia-zoom-amber" cx="50%" cy="50%" r="55%">
                        <stop offset="0%" stopColor="#d97706" stopOpacity="0.20" />
                        <stop offset="100%" stopColor="#d97706" stopOpacity="0" />
                      </radialGradient>
                      <radialGradient id="zeia-zoom-green" cx="50%" cy="50%" r="55%">
                        <stop offset="0%" stopColor="#185640" stopOpacity="0.12" />
                        <stop offset="100%" stopColor="#185640" stopOpacity="0" />
                      </radialGradient>
                    </defs>

                    {/* Active board busbar header */}
                    <g>
                      <rect x={svgW / 2 - 125} y={16} width={250} height={44} rx={9} fill="#185640" />
                      <CircuitBoard x={svgW / 2 - 110} y={27} width={20} height={20} color="#eef5eb" aria-hidden="true" />
                      <text x={svgW / 2 - 80} y={36} fill="#fff" fontSize="13" fontWeight="700">
                        {activeBoard?.code ?? level.shortCode}
                      </text>
                      <text x={svgW / 2 - 80} y={51} fill="#cde3cf" fontSize="10.5">
                        {activeBoard?.spendPen != null
                          ? `Medido: ${formatInfrastructureSpend(activeBoard.spendPen)}`
                          : `${boardCircuits.length} circuitos · ${displayedLoads.length} cargas`}
                      </text>
                    </g>

                    {displayedLoads.map((load, idx) => {
                      const col = idx % cols;
                      const row = Math.floor(idx / cols);
                      const x = gap + col * (cardW + gap);
                      const y = topY + row * (cardH + gap);
                      const highlighted = activeLoadIds.has(load.id);
                      const style = surfaceStyle(load.thermal, mode === "heatmap");
                      const cat = CATEGORY_META[load.category] ?? CATEGORY_META.general;
                      const Icon = cat.icon;
                      const wire = `M${svgW / 2} 60 V${y - 7} H${x + cardW / 2} V${y}`;

                      return (
                        <g
                          key={load.id}
                          className="zeia-zoom-node"
                          onClick={() => {
                            const matchingCircuit = boardCircuits.find((c) => c.loadIds.includes(load.id));
                            if (matchingCircuit) setCircuitChoice(matchingCircuit.id);
                          }}
                        >
                          <path
                            d={wire}
                            fill="none"
                            stroke={highlighted ? "#a05a2b" : mode === "trace" ? "#3b6e57" : "#a4b8ac"}
                            strokeWidth={highlighted ? 2.4 : mode === "trace" ? 1.8 : 1.1}
                            strokeDasharray={mode === "trace" ? "4 3" : undefined}
                          />
                          <rect
                            x={x}
                            y={y}
                            width={cardW}
                            height={cardH}
                            rx={10}
                            fill={style.fill}
                            stroke={highlighted ? "#1c342c" : style.stroke}
                            strokeWidth={highlighted ? 2.2 : 1.2}
                          />
                          {style.glow !== "none" && (
                            <ellipse cx={x + cardW * 0.52} cy={y + cardH * 0.54} rx={cardW * 0.42} ry={34} fill={style.glow} />
                          )}
                          <Icon x={x + 12} y={y + 13} width={17} height={17} color={cat.color} aria-hidden="true" />
                          <text x={x + 35} y={y + 25} fill="#1c342c" fontSize="12" fontWeight="700">
                            {load.name.length > 29 ? `${load.name.slice(0, 28)}…` : load.name}
                          </text>
                          <text x={x + 12} y={y + 45} fill="#52675d" fontSize="10.5">
                            {load.room.length > 34 ? `${load.room.slice(0, 33)}…` : load.room}
                          </text>
                          <text x={x + 12} y={y + 70} fill="#1c342c" fontSize="12" fontWeight="650">
                            {load.spendPen !== null
                              ? formatInfrastructureSpend(load.spendPen)
                              : load.liveKw !== null
                              ? `${load.liveKw.toFixed(1)} kW`
                              : thermalLabel(load.thermal)}
                          </text>
                          <circle cx={x + cardW - 14} cy={y + 18} r={4} fill={ledColor(load.thermal)} />
                        </g>
                      );
                    })}
                  </svg>
                ) : (
                  <div className="p-6 text-sm text-[#52675d]">
                    Este nivel tiene <strong>{boards.length} tableros</strong> y <strong>{boardCircuits.length} circuitos</strong> identificados en el unifilar. Selecciona cualquier circuito a la derecha para ver su detalle.
                  </div>
                )}
              </div>
            </div>

            {/* RIGHT PANEL: Full Untruncated Circuits List + Eli's Impact Card */}
            <aside className="zeia-zoom-inspector" aria-live="polite">
              {activeCircuit && (
                <div className="zeia-zoom-active-card">
                  <div className="flex items-center justify-between gap-2">
                    <span className="zeia-thermal-pill">
                      <span className="zeia-led" style={{ background: ledColor(activeCircuit.thermal) }} aria-hidden="true" />
                      {thermalLabel(activeCircuit.thermal)}
                    </span>
                    <span className="font-mono text-xs text-[#52675d]">
                      {activeCircuit.boardCode} · {activeCircuit.code}
                    </span>
                  </div>
                  <h2>{activeCircuit.name}</h2>

                  <dl className="zeia-zoom-metrics">
                    <div>
                      <dt>Gasto medido del período</dt>
                      <dd>{activeCircuit.spendPen !== null ? formatInfrastructureSpend(activeCircuit.spendPen) : "Sin submedidor"}</dd>
                    </div>
                    <div>
                      <dt>Potencia de diseño (plano)</dt>
                      <dd>
                        {activeCircuit.designPowerKw !== null
                          ? `${formatDesignPower(activeCircuit.designPowerKw)}${
                              activeCircuit.designHourCostPen !== null
                                ? ` · ≈ ${formatInfrastructureSpend(activeCircuit.designHourCostPen)}/h`
                                : ""
                            }`
                          : "No indicada"}
                      </dd>
                    </div>
                  </dl>

                  <div className="cad-impact mt-3 mb-0">
                    <AlertTriangle size={17} aria-hidden="true" />
                    <div>
                      <h3>¿Qué pasa si apago {activeCircuit.code}?</h3>
                      {activeCircuit.category === "reserva" ? (
                        <p>Salida en reserva según el plano.</p>
                      ) : activeCircuit.affectedLabels.length > 0 ? (
                        <ul>
                          {activeCircuit.affectedLabels.map((lbl) => (
                            <li key={lbl}>{lbl}</li>
                          ))}
                        </ul>
                      ) : (
                        <p>{activeCircuit.context || `Alimenta a ${activeCircuit.name}.`}</p>
                      )}
                    </div>
                  </div>
                </div>
              )}

              <div className="zeia-zoom-circuits-box">
                <div className="flex items-center justify-between gap-2">
                  <strong className="text-xs uppercase tracking-wide text-[#315846]">
                    Circuitos de {activeBoard?.code ?? level.shortCode} ({boardCircuits.length})
                  </strong>
                  {rack.counts.pending > 0 && onOpenReview && (
                    <button
                      type="button"
                      className="simple-link text-xs"
                      onClick={() => {
                        dialogRef.current?.close();
                        onOpenReview();
                      }}
                    >
                      Por revisar ({rack.counts.pending})
                    </button>
                  )}
                </div>

                {boardCircuits.length > 5 && (
                  <label className="zeia-zoom-filter">
                    <Search size={13} aria-hidden="true" />
                    <input
                      type="search"
                      value={circuitSearch}
                      onChange={(e) => setCircuitSearch(e.target.value)}
                      placeholder="Filtrar circuitos de este tablero…"
                    />
                  </label>
                )}

                <ul className="zeia-zoom-circuit-list">
                  {boardCircuits.map((circuit) => (
                    <li key={circuit.id}>
                      <button
                        type="button"
                        aria-pressed={activeCircuit?.id === circuit.id}
                        onClick={() => setCircuitChoice(circuit.id)}
                      >
                        <span className="zeia-led" style={{ background: ledColor(circuit.thermal) }} aria-hidden="true" />
                        <span className="min-w-0 flex-1 text-left">
                          <small className="font-mono">{circuit.code}</small>
                          <strong className="block truncate">{circuit.name}</strong>
                        </span>
                        <span className="text-right font-mono text-[11px] text-[#315846]">
                          {circuitPrimaryReadout(circuit)}
                          {circuit.thermal === "measured_hot" && <Flame size={11} className="ml-1 inline text-rose-600" />}
                        </span>
                      </button>
                    </li>
                  ))}
                  {boardCircuits.length === 0 && (
                    <li className="py-2 text-xs text-[#52675d]">Sin circuitos vinculados en este tablero.</li>
                  )}
                </ul>
              </div>
            </aside>
          </div>
        </div>
      )}
    </dialog>
  );
}
