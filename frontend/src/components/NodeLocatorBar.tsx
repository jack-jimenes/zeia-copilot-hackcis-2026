"use client";

import { useMemo, useState } from "react";
import { AlertCircle, CircuitBoard, Layers3, Maximize2, Search, Zap } from "lucide-react";
import { formatDesignPower, formatInfrastructureSpend } from "@/lib/infrastructure";
import { circuitPrimaryReadout, type RackModel } from "./iso/rackModel";

type FilterKind = "all" | "boards" | "measured" | "design" | "pending";

interface SearchHit {
  key: string;
  kind: "board" | "circuit" | "load" | "pending";
  title: string;
  subtitle: string;
  badge: string;
  levelId: string | null;
  boardId: string | null;
  circuitId: string | null;
  pendingId: string | null;
}

export function NodeLocatorBar({
  rack,
  onJumpToLocation,
  onJumpToPending,
}: {
  rack: RackModel;
  onJumpToLocation: (target: { levelId: string; boardId?: string; circuitId?: string; openZoom?: boolean }) => void;
  onJumpToPending: (pendingId: string) => void;
}) {
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<FilterKind>("all");
  const [expanded, setExpanded] = useState(false);

  const levelNameById = useMemo(
    () => new Map(rack.levels.map((l) => [l.id, l.name])),
    [rack.levels],
  );

  const allHits = useMemo<SearchHit[]>(() => {
    const out: SearchHit[] = [];

    for (const b of rack.allBoards) {
      out.push({
        key: `b:${b.levelId}:${b.id}`,
        kind: "board",
        title: b.code,
        subtitle: `${levelNameById.get(b.levelId) ?? "Nivel"} · ${b.circuits.length} circuitos`,
        badge: b.spendPen !== null ? formatInfrastructureSpend(b.spendPen) : "Tablero",
        levelId: b.levelId,
        boardId: b.id,
        circuitId: null,
        pendingId: null,
      });
    }

    for (const c of rack.allCircuits) {
      const levelId = c.levelIds[0] ?? null;
      out.push({
        key: `c:${c.id}`,
        kind: "circuit",
        title: `${c.code} · ${c.name}`,
        subtitle: `${c.boardCode} · ${levelId ? levelNameById.get(levelId) ?? "Nivel" : "Nivel por confirmar"}`,
        badge: circuitPrimaryReadout(c),
        levelId,
        boardId: c.boardId,
        circuitId: c.id,
        pendingId: null,
      });
    }

    for (const l of rack.allLoads) {
      out.push({
        key: `l:${l.levelId}:${l.id}`,
        kind: "load",
        title: l.name,
        subtitle: `${l.levelName} · ${l.room}`,
        badge: l.spendPen !== null ? formatInfrastructureSpend(l.spendPen) : "Carga",
        levelId: l.levelId,
        boardId: null,
        circuitId: null,
        pendingId: null,
      });
    }

    for (const p of rack.pendingItems) {
      out.push({
        key: `p:${p.id}`,
        kind: "pending",
        title: p.text,
        subtitle: `${p.boardCode ? `Tablero ${p.boardCode} · ` : ""}${p.reason}`,
        badge: "Por revisar",
        levelId: null,
        boardId: p.boardId,
        circuitId: null,
        pendingId: p.id,
      });
    }

    return out;
  }, [rack, levelNameById]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return allHits.filter((hit) => {
      if (filter === "boards" && hit.kind !== "board") return false;
      if (filter === "pending" && hit.kind !== "pending") return false;
      if (filter === "measured") {
        if (hit.kind === "circuit") {
          const c = rack.allCircuits.find((x) => x.id === hit.circuitId);
          if (!c || (c.spendPen === null && c.liveKw === null)) return false;
        } else if (hit.kind === "board") {
          const b = rack.allBoards.find((x) => x.id === hit.boardId && x.levelId === hit.levelId);
          if (!b || b.spendPen === null) return false;
        } else {
          return false;
        }
      }
      if (filter === "design") {
        if (hit.kind !== "circuit") return false;
        const c = rack.allCircuits.find((x) => x.id === hit.circuitId);
        if (!c || c.designPowerKw === null) return false;
      }
      if (!q) return true;
      return hit.title.toLowerCase().includes(q) || hit.subtitle.toLowerCase().includes(q) || hit.badge.toLowerCase().includes(q);
    });
  }, [allHits, filter, query, rack.allBoards, rack.allCircuits]);

  const showResults = expanded || query.trim().length > 0 || filter !== "all";
  const visible = filtered.slice(0, 14);

  return (
    <section className="zeia-locator" aria-label="Ubicador global de infraestructura">
      <div className="zeia-locator-top">
        <label className="zeia-locator-search">
          <Search size={16} aria-hidden="true" />
          <span className="sr-only">Buscar tablero, circuito, carga o rótulo por revisar</span>
          <input
            type="search"
            value={query}
            onFocus={() => setExpanded(true)}
            onChange={(e) => {
              setQuery(e.target.value);
              setExpanded(true);
            }}
            placeholder={`Ubicar entre ${rack.counts.boards} tableros, ${rack.counts.circuits} circuitos, ${rack.counts.loads} cargas o ${rack.counts.pending} por revisar…`}
          />
        </label>

        <div className="zeia-locator-chips" role="group" aria-label="Filtrar elementos">
          {(
            [
              ["all", `Todos (${allHits.length})`],
              ["boards", `Tableros (${rack.counts.boards})`],
              ["measured", `Medidos (${rack.counts.measured})`],
              ["design", `Diseño kW (${rack.counts.design})`],
              ["pending", `Por revisar (${rack.counts.pending})`],
            ] as const
          ).map(([id, label]) => (
            <button
              key={id}
              type="button"
              aria-pressed={filter === id}
              onClick={() => {
                setFilter(id);
                setExpanded(id !== "all" || query.trim().length > 0);
              }}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      {showResults && (
        <div className="zeia-locator-results" role="region" aria-live="polite" aria-label="Resultados del ubicador">
          <div className="zeia-locator-meta">
            <span>
              Mostrando {visible.length} de {filtered.length} coincidencias
            </span>
            <button
              type="button"
              className="simple-link text-xs"
              onClick={() => {
                setQuery("");
                setFilter("all");
                setExpanded(false);
              }}
            >
              Ocultar lista
            </button>
          </div>
          {visible.length === 0 ? (
            <p className="py-3 text-xs text-[#52675d]">No encontramos coincidencias para ese criterio.</p>
          ) : (
            <ul>
              {visible.map((hit) => {
                const circuitObj = hit.circuitId ? rack.allCircuits.find((c) => c.id === hit.circuitId) : undefined;
                return (
                  <li key={hit.key}>
                    <button
                      type="button"
                      className="zeia-locator-row"
                      onClick={() => {
                        if (hit.pendingId) {
                          onJumpToPending(hit.pendingId);
                        } else if (hit.levelId) {
                          onJumpToLocation({
                            levelId: hit.levelId,
                            boardId: hit.boardId ?? undefined,
                            circuitId: hit.circuitId ?? undefined,
                            openZoom: false,
                          });
                        }
                        setExpanded(false);
                      }}
                    >
                      <span className="zeia-locator-icon" aria-hidden="true">
                        {hit.kind === "board" ? (
                          <CircuitBoard size={15} />
                        ) : hit.kind === "pending" ? (
                          <AlertCircle size={15} />
                        ) : hit.kind === "load" ? (
                          <Layers3 size={15} />
                        ) : (
                          <Zap size={15} />
                        )}
                      </span>
                      <span className="min-w-0 flex-1 text-left">
                        <strong className="block truncate text-sm">{hit.title}</strong>
                        <small className="block truncate text-xs text-[#52675d]">
                          {hit.subtitle}
                          {circuitObj?.designPowerKw != null ? ` · Diseño ${formatDesignPower(circuitObj.designPowerKw)}` : ""}
                        </small>
                      </span>
                      <span className="zeia-locator-badge">{hit.badge}</span>
                    </button>
                    {hit.levelId && !hit.pendingId && (
                      <button
                        type="button"
                        className="zeia-locator-zoom"
                        title="Abrir zoom del nivel"
                        onClick={() => {
                          onJumpToLocation({
                            levelId: hit.levelId!,
                            boardId: hit.boardId ?? undefined,
                            circuitId: hit.circuitId ?? undefined,
                            openZoom: true,
                          });
                          setExpanded(false);
                        }}
                      >
                        <Maximize2 size={14} aria-hidden="true" />
                        Zoom
                      </button>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      )}
    </section>
  );
}
