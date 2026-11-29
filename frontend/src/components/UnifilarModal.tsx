"use client";

import { useEffect, useRef, useState } from "react";
import { Image as ImageIcon, Network, X } from "lucide-react";
import { formatPEN } from "@/lib/api";
import type { BusinessAreaCard } from "@/lib/types";

interface UnifilarModalProps {
  open: boolean;
  siteName: string;
  areas: BusinessAreaCard[];
  coveredPct: number;
  unmeteredPct: number;
  onClose: () => void;
}

export function UnifilarModal({
  open,
  siteName,
  areas,
  coveredPct,
  unmeteredPct,
  onClose,
}: UnifilarModalProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [view, setView] = useState<"schema" | "dwg">("schema");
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

  const primaryAreas = areas.filter((a) => a.area_id !== "no_medido");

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
              Mapa de Infraestructura y Respaldo Unifilar — {siteName}
            </h1>
            <p className="text-xs text-zinc-500">
              {coveredPct}% medido en áreas operativas + {unmeteredPct}% cargas generales sin medidor individual
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <div className="flex rounded-md border border-zinc-200 bg-zinc-50 p-0.5 text-xs">
            <button
              type="button"
              onClick={() => setView("schema")}
              className={`rounded px-2.5 py-1 font-medium ${
                view === "schema" ? "bg-white text-zinc-950 shadow-2xs" : "text-zinc-500"
              }`}
            >
              Esquema Topológico
            </button>
            <button
              type="button"
              onClick={() => setView("dwg")}
              className={`inline-flex items-center gap-1 rounded px-2.5 py-1 font-medium ${
                view === "dwg" ? "bg-white text-zinc-950 shadow-2xs" : "text-zinc-500"
              }`}
            >
              <ImageIcon className="h-3 w-3" />
              <span>Plano AutoCAD (.dwg)</span>
            </button>
          </div>

          <form method="dialog">
            <button
              type="submit"
              aria-label="Cerrar plano"
              className="rounded-md p-1 text-zinc-400 hover:bg-zinc-100 hover:text-zinc-950"
            >
              <X className="h-4 w-4" />
            </button>
          </form>
        </div>
      </div>

      <div className="p-5">
        {view === "schema" ? (
          <div className="space-y-4">
            <div className="mx-auto max-w-md rounded-lg border border-zinc-300 bg-zinc-50 px-4 py-2.5 text-center">
              <div className="text-[11px] font-medium uppercase tracking-wide text-[#0052CC]">
                Acometida Principal · Suministro 0000000
              </div>
              <div className="text-sm font-semibold text-zinc-950">
                Medidor Principal de Facturación ({coveredPct}% + {unmeteredPct}%)
              </div>
            </div>

            <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
              {primaryAreas.map((area) => (
                <div
                  key={area.area_id}
                  className="rounded-lg border border-zinc-200 bg-zinc-50/70 p-3.5"
                >
                  <div className="flex items-center justify-between border-b border-zinc-200 pb-2">
                    <div>
                      <span className="text-xs font-semibold text-zinc-950">{area.name}</span>
                      <span className="ml-2 font-mono text-[10px] text-zinc-400">
                        {area.technical_ref}
                      </span>
                    </div>
                    <span className="text-xs font-semibold text-zinc-950 tabular-nums">
                      {formatPEN(area.cost_pen)}/mes
                    </span>
                  </div>

                  <div className="mt-2.5 grid grid-cols-1 gap-1.5 sm:grid-cols-2">
                    {area.equipment_list.map((eq) => (
                      <div
                        key={eq.id}
                        className="rounded border border-zinc-200 bg-white px-2.5 py-1.5 text-[11px]"
                      >
                        <div className="font-medium text-zinc-900">{eq.name}</div>
                        <div className="flex justify-between text-[10px] text-zinc-500 tabular-nums">
                          <span className="font-mono">{eq.technical_ref}</span>
                          <span>{formatPEN(eq.cost_pen)}/m</span>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          </div>
        ) : (
          <div className="rounded-xl border border-zinc-200 bg-zinc-50 p-4 text-center">
            {!imgError ? (
              <img
                src="/unifilar_salaverry.png"
                alt="Diagrama unifilar Salaverry"
                onError={() => setImgError(true)}
                className="mx-auto max-h-[60vh] rounded-lg border border-zinc-200 object-contain"
              />
            ) : (
              <div className="space-y-3 py-4 text-xs text-zinc-600">
                <p className="font-semibold text-zinc-900">
                  Esquema Vectorial Topológico (respaldo de{" "}
                  <code className="font-mono text-[#0052CC]">docs/topology_map.json</code>)
                </p>
                <svg
                  viewBox="0 0 820 260"
                  className="mx-auto w-full max-w-[760px] rounded-lg border border-zinc-200 bg-white p-2"
                  role="img"
                  aria-label="Esquema topológico derivado del plano unifilar Salaverry"
                >
                  <rect x="275" y="14" width="270" height="44" rx="6" fill="#09090b" />
                  <text x="410" y="34" textAnchor="middle" fill="#ffffff" fontSize="12" fontWeight="600">
                    Medidor Principal 0000000 (686 kW)
                  </text>
                  <text x="410" y="49" textAnchor="middle" fill="#a1a1aa" fontSize="10">
                    {coveredPct}% sub-medido · {unmeteredPct}% cargas generales
                  </text>
                  <line x1="410" y1="58" x2="410" y2="88" stroke="#0052cc" strokeWidth="2" />
                  <line x1="120" y1="88" x2="700" y2="88" stroke="#0052cc" strokeWidth="2" />
                  <line x1="120" y1="88" x2="120" y2="112" stroke="#0052cc" strokeWidth="2" />
                  <line x1="410" y1="88" x2="410" y2="112" stroke="#0052cc" strokeWidth="2" />
                  <line x1="700" y1="88" x2="700" y2="112" stroke="#0052cc" strokeWidth="2" />

                  <rect x="20" y="112" width="200" height="120" rx="6" fill="#fafafa" stroke="#e4e4e7" />
                  <text x="120" y="133" textAnchor="middle" fill="#09090b" fontSize="11" fontWeight="600">
                    Aire Acond. y Ventilación
                  </text>
                  <text x="120" y="150" textAnchor="middle" fill="#71717a" fontSize="10">
                    TG-TR2 · Enfriadores 1/2 + TF-VM
                  </text>
                  <text x="120" y="185" textAnchor="middle" fill="#0052cc" fontSize="10" fontWeight="600">
                    Picos 6–11 p.m. + Multa 24/7
                  </text>

                  <rect x="310" y="112" width="200" height="120" rx="6" fill="#fafafa" stroke="#e4e4e7" />
                  <text x="410" y="133" textAnchor="middle" fill="#09090b" fontSize="11" fontWeight="600">
                    Iluminación Pisos 1–4
                  </text>
                  <text x="410" y="150" textAnchor="middle" fill="#71717a" fontSize="10">
                    TG-TR1 · TD-A1 / A2 / A3 / A4
                  </text>
                  <text x="410" y="185" textAnchor="middle" fill="#e11d48" fontSize="10" fontWeight="600">
                    Piso 2 líder de gasto nocturno
                  </text>

                  <rect x="600" y="112" width="200" height="120" rx="6" fill="#fafafa" stroke="#e4e4e7" />
                  <text x="700" y="133" textAnchor="middle" fill="#09090b" fontSize="11" fontWeight="600">
                    Cajas, Escaleras y Servicios
                  </text>
                  <text x="700" y="150" textAnchor="middle" fill="#71717a" fontSize="10">
                    TGE-TR1 · Ascensores / TDF-FZ
                  </text>
                  <text x="700" y="185" textAnchor="middle" fill="#52525b" fontSize="10">
                    Cargas base cierre nocturno
                  </text>
                </svg>
                <p className="text-[11px] text-zinc-500">
                  Nota: el conversor local LibreDWG no pudo renderizar el formato propietario AC1027 de{" "}
                  <code>Diagrama unifilar.dwg</code>; cuando se coloque el export PNG oficial de AutoCAD en{" "}
                  <code className="rounded bg-zinc-200 px-1 py-0.5 font-mono">
                    frontend/public/unifilar_salaverry.png
                  </code>
                  , aparecerá automáticamente aquí.
                </p>
              </div>
            )}
          </div>
        )}
      </div>
    </dialog>
  );
}
