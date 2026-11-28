"use client";

import { useEffect, useRef, useState } from "react";
import { Image as ImageIcon, Network, Send, X } from "lucide-react";
import { formatPEN } from "@/lib/api";
import type { CircuitPareto } from "@/lib/types";

interface UnifilarModalProps {
  open: boolean;
  circuits: CircuitPareto[];
  coveredPct: number;
  unmeteredPct: number;
  onClose: () => void;
  onGenerateWorkOrder: (circuitId: string) => void;
}

export function UnifilarModal({
  open,
  circuits,
  coveredPct,
  unmeteredPct,
  onClose,
  onGenerateWorkOrder,
}: UnifilarModalProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [view, setView] = useState<"tree" | "dwg">("tree");
  const [imgError, setImgError] = useState(false);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (open && !dialog.open) {
      setImgError(false);
      dialog.showModal();
    } else if (!open && dialog.open) {
      dialog.close();
    }
  }, [open]);

  const feeders = circuits.filter((c) => c.level === "feeder");
  const byParent = (parentId: string) =>
    circuits.filter((c) => c.level === "subcircuit" && c.parent_id === parentId);

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby="unifilar-modal-title"
      closedby="any"
      onClose={() => onClose()}
      className="fixed inset-0 m-auto max-h-[85vh] w-[min(94vw,920px)] overflow-y-auto rounded-xl border border-zinc-200 bg-white p-0 text-zinc-950 shadow-2xl"
    >
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-zinc-200 bg-white px-5 py-4 text-zinc-950">
        <div className="flex items-center gap-2.5">
          <Network className="h-5 w-5 text-[#0052CC]" />
          <div>
            <h1 id="unifilar-modal-title" className="text-sm font-semibold">
              Diagrama Unifilar Interactivo — Cliente de prueba S.A. Salaverry
            </h1>
            <p className="text-xs text-zinc-500">
              Suministro Kallpa 0000000 · {coveredPct}% sub-medido en 3 alimentadores + {unmeteredPct}% cargas generales
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <div className="flex rounded-md border border-zinc-200 bg-zinc-50 p-0.5 text-xs">
            <button
              type="button"
              onClick={() => setView("tree")}
              className={`rounded px-2.5 py-1 font-medium ${
                view === "tree" ? "bg-white text-zinc-950 shadow-2xs" : "text-zinc-500"
              }`}
            >
              Árbol Eléctrico En Vivo
            </button>
            <button
              type="button"
              onClick={() => setView("dwg")}
              className={`inline-flex items-center gap-1 rounded px-2.5 py-1 font-medium ${
                view === "dwg" ? "bg-white text-zinc-950 shadow-2xs" : "text-zinc-500"
              }`}
            >
              <ImageIcon className="h-3 w-3" />
              <span>Plano AutoCAD</span>
            </button>
          </div>

          <form method="dialog">
            <button
              type="submit"
              aria-label="Cerrar plano unifilar"
              className="rounded-md p-1 text-zinc-400 hover:bg-zinc-100 hover:text-zinc-950"
            >
              <X className="h-4 w-4" />
            </button>
          </form>
        </div>
      </div>

      <div className="p-5">
        {view === "tree" ? (
          <div className="space-y-4">
            {/* Nodo Raíz Medidor */}
            <div className="mx-auto max-w-md rounded-lg border border-zinc-300 bg-zinc-50 px-4 py-2.5 text-center">
              <div className="text-[11px] font-medium uppercase tracking-wide text-[#0052CC]">
                Acometida Principal · BRG Chavarría 220 kV
              </div>
              <div className="text-sm font-semibold text-zinc-950">
                Medidor Kallpa Suministro 0000000 (686 kW contratados)
              </div>
            </div>

            {/* 3 Alimentadores + Subcircuitos */}
            <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
              {feeders.map((feeder) => {
                const kids = byParent(feeder.circuit_id);
                return (
                  <div
                    key={feeder.circuit_id}
                    className="rounded-xl border border-slate-200 bg-slate-50/70 p-3"
                  >
                    <div className="border-b border-slate-200 pb-2">
                      <div className="flex items-center justify-between gap-2">
                        <code className="rounded bg-blue-100 px-1.5 py-0.5 font-mono text-[10px] font-bold text-blue-900">
                          {feeder.dwg_code}
                        </code>
                        <span className="text-xs font-bold text-slate-900 tabular-nums">
                          {formatPEN(feeder.est_cost_pen)}/mes
                        </span>
                      </div>
                      <div className="mt-1 text-xs font-semibold text-slate-900">
                        {feeder.friendly_name}
                      </div>
                    </div>

                    <div className="mt-2.5 space-y-2">
                      {kids.map((k) => {
                        const alert = (k.avg_pf > 0 && k.avg_pf < 0.85) || k.night_avg_kw >= 3;
                        return (
                          <div
                            key={k.circuit_id}
                            className={`rounded-lg border p-2 text-[11px] ${
                              alert
                                ? "border-rose-200 bg-rose-50/70"
                                : "border-slate-200 bg-white"
                            }`}
                          >
                            <div className="flex items-center justify-between gap-1">
                              <span className="font-semibold text-slate-900">
                                {k.dwg_code}
                              </span>
                              <button
                                type="button"
                                onClick={() => {
                                  onClose();
                                  onGenerateWorkOrder(k.circuit_id);
                                }}
                                className="inline-flex items-center gap-0.5 text-[10px] font-semibold text-emerald-700 hover:underline"
                              >
                                <Send className="h-2.5 w-2.5" />
                                <span>Orden</span>
                              </button>
                            </div>
                            <div className="text-slate-600">{k.friendly_name}</div>
                            <div className="mt-0.5 flex justify-between text-[10px] text-slate-500 tabular-nums">
                              <span>Noche: {k.night_avg_kw} kW</span>
                              <span>PF: {k.avg_pf}</span>
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        ) : (
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 text-center">
            {!imgError ? (
              <img
                src="/unifilar_salaverry.png"
                alt="Diagrama unifilar Salaverry"
                onError={() => setImgError(true)}
                className="mx-auto max-h-[60vh] rounded-lg border border-slate-200 object-contain"
              />
            ) : (
              <div className="py-10 text-xs text-slate-600">
                <p className="font-semibold text-slate-900">
                  Pendiente captura PNG del plano AutoCAD (`Diagrama unifilar.dwg`)
                </p>
                <p className="mt-1">
                  Cuando Juan Pablo y Matías exporten el plano desde Autodesk Viewer, guárdalo en{" "}
                  <code className="rounded bg-slate-200 px-1.5 py-0.5 font-mono">
                    frontend/public/unifilar_salaverry.png
                  </code>{" "}
                  y aparecerá aquí automáticamente.
                </p>
              </div>
            )}
          </div>
        )}
      </div>
    </dialog>
  );
}
