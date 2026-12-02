"use client";

import { ZeiaLoading } from "./ZeiaLoading";

import { useEffect, useRef, useState } from "react";
import { Image as ImageIcon, Network, X } from "lucide-react";
import { fetchProtectedAsset, formatPEN, previewImageBlobUrl } from "@/lib/api";
import type { BusinessAreaCard } from "@/lib/types";

interface UnifilarModalProps {
  open: boolean;
  siteName: string;
  supplyId: string;
  planAssetUrl: string | null;
  areas: BusinessAreaCard[];
  coveredPct: number;
  unmeteredPct: number;
  onClose: () => void;
}

export function UnifilarModal({
  open,
  siteName,
  supplyId,
  planAssetUrl,
  areas,
  coveredPct,
  unmeteredPct,
  onClose,
}: UnifilarModalProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [view, setView] = useState<"schema" | "plan">(planAssetUrl ? "plan" : "schema");
  const [showTech, setShowTech] = useState(false);
  const [plan, setPlan] = useState<{ src?: string; type?: string; error?: string } | null>(null);
  const [loadedPdf, setLoadedPdf] = useState<string>();

  useEffect(() => {
    if (!open || !planAssetUrl) return;
    const controller = new AbortController();
    let objectUrl: string | undefined;
    fetchProtectedAsset(planAssetUrl, controller.signal).then(async blob => {
      if (controller.signal.aborted) return;
      objectUrl = blob.type.startsWith("image/")
        ? await previewImageBlobUrl(blob, controller.signal)
        : URL.createObjectURL(blob);
      if (controller.signal.aborted) {
        URL.revokeObjectURL(objectUrl);
        return;
      }
      setPlan({ src: objectUrl, type: blob.type });
    }).catch(cause => {
      if (!controller.signal.aborted) setPlan({ error: cause instanceof Error ? cause.message : "No se pudo abrir el plano." });
    });
    return () => {
      controller.abort();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [open, planAssetUrl]);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (open && !dialog.open) {
      dialog.showModal();
    } else if (!open && dialog.open) {
      dialog.close();
    }
  }, [open, planAssetUrl]);

  const primaryAreas = areas.filter((a) => a.area_id !== "no_medido");

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby="unifilar-modal-title"
      closedby="any"
      onClose={() => { setPlan(null); onClose(); }}
      className="fixed inset-0 m-auto max-h-[85vh] w-[min(94vw,920px)] overflow-y-auto rounded-xl border border-zinc-200 bg-white p-0 text-zinc-950 shadow-2xl"
    >
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-zinc-200 bg-white px-5 py-4 text-zinc-950">
        <div className="flex items-center gap-2.5">
          <Network className="h-5 w-5 text-[#0052CC]" />
          <div>
            <h1 id="unifilar-modal-title" className="text-sm font-semibold">
              Mapa de Infraestructura de Tienda — {siteName}
            </h1>
            <p className="text-xs text-zinc-500">
              {coveredPct}% medido en áreas operativas + {unmeteredPct}% resto de tienda
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setShowTech((v) => !v)}
            className="rounded-md border border-zinc-200 bg-zinc-50 px-2.5 py-1 text-[11px] font-medium text-zinc-600 hover:text-zinc-950"
          >
            {showTech ? "Ocultar ficha técnica" : "Ficha técnica"}
          </button>
          <div className="flex rounded-md border border-zinc-200 bg-zinc-50 p-0.5 text-xs">
            <button
              type="button"
              onClick={() => setView("schema")}
              className={`rounded px-2.5 py-1 font-medium ${
                view === "schema" ? "bg-white text-zinc-950 shadow-2xs" : "text-zinc-500"
              }`}
            >
              Áreas y Equipos
            </button>
            <button
              type="button"
              onClick={() => setView("plan")}
              className={`inline-flex items-center gap-1 rounded px-2.5 py-1 font-medium ${
                view === "plan" ? "bg-white text-zinc-950 shadow-2xs" : "text-zinc-500"
              }`}
            >
              <ImageIcon className="h-3 w-3" />
              <span>{planAssetUrl ? "Plano Cargado" : "Diagrama de Flujo"}</span>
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
                Suministro Principal · {supplyId}
              </div>
              <div className="text-sm font-semibold text-zinc-950">
                Medidor General de Tienda ({coveredPct}% medido + {unmeteredPct}% resto)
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
                      {showTech && (
                        <span className="ml-2 font-mono text-[10px] text-zinc-400">
                          {area.technical_ref}
                        </span>
                      )}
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
                          <span>{showTech ? eq.technical_ref : "Equipo monitoreado"}</span>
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
            {planAssetUrl ? (
              plan?.error ? <p role="alert">{plan.error}</p> : !plan?.src ? <ZeiaLoading title="Cargando el plano original…"/> : plan.type === "application/pdf" ? (
                <div className="relative">
                  {loadedPdf !== plan.src && <ZeiaLoading title="Preparando la vista del PDF…"/>}
                  <iframe
                    src={plan.src}
                    title={`Plano de ${siteName}`}
                    onLoad={() => setLoadedPdf(plan.src)}
                    className={`mx-auto h-[60vh] w-full rounded-lg border border-zinc-200 bg-white ${loadedPdf === plan.src ? "" : "invisible absolute inset-0"}`}
                  />
                </div>
              ) : plan.type?.startsWith("image/") ? (
                <img
                  src={plan.src}
                  alt={`Plano cargado para ${siteName}`}
                  className="mx-auto max-h-[60vh] rounded-lg border border-zinc-200 bg-white object-contain"
                />
              ) : (
                <a className="approval-button" href={plan.src} download>Descargar el plano original</a>
              )
            ) : (
              <div className="space-y-3 py-3 text-xs text-zinc-600">
                <p className="font-semibold text-zinc-900">
                  Mapa Interactivo de Distribución por Áreas ({siteName})
                </p>
                <svg
                  viewBox="0 0 820 260"
                  className="mx-auto w-full max-w-[760px] rounded-lg border border-zinc-200 bg-white p-2"
                  role="img"
                  aria-label={`Diagrama de áreas operativas para ${siteName}`}
                >
                  <rect x="275" y="14" width="270" height="44" rx="6" fill="#09090b" />
                  <text x="410" y="34" textAnchor="middle" fill="#ffffff" fontSize="12" fontWeight="600">
                    Medidor General {supplyId}
                  </text>
                  <text x="410" y="49" textAnchor="middle" fill="#a1a1aa" fontSize="10">
                    {coveredPct}% por áreas · {unmeteredPct}% resto de sede
                  </text>
                  <line x1="410" y1="58" x2="410" y2="88" stroke="#0052cc" strokeWidth="2" />
                  <line x1="120" y1="88" x2="700" y2="88" stroke="#0052cc" strokeWidth="2" />
                  <line x1="120" y1="88" x2="120" y2="112" stroke="#0052cc" strokeWidth="2" />
                  <line x1="410" y1="88" x2="410" y2="112" stroke="#0052cc" strokeWidth="2" />
                  <line x1="700" y1="88" x2="700" y2="112" stroke="#0052cc" strokeWidth="2" />

                  <rect x="20" y="112" width="200" height="120" rx="6" fill="#fafafa" stroke="#e4e4e7" />
                  <text x="120" y="133" textAnchor="middle" fill="#09090b" fontSize="11" fontWeight="600">
                    Climatización y Ventilación
                  </text>
                  <text x="120" y="150" textAnchor="middle" fill="#71717a" fontSize="10">
                    Aires centrales + Extractores 24/7
                  </text>
                  <text x="120" y="185" textAnchor="middle" fill="#0052cc" fontSize="10" fontWeight="600">
                    Control de picos + Multa evitable
                  </text>

                  <rect x="310" y="112" width="200" height="120" rx="6" fill="#fafafa" stroke="#e4e4e7" />
                  <text x="410" y="133" textAnchor="middle" fill="#09090b" fontSize="11" fontWeight="600">
                    Iluminación Pisos 1–4
                  </text>
                  <text x="410" y="150" textAnchor="middle" fill="#71717a" fontSize="10">
                    Luminarias comerciales por nivel
                  </text>
                  <text x="410" y="185" textAnchor="middle" fill="#e11d48" fontSize="10" fontWeight="600">
                    Circuitos TD-A1 a TD-A4
                  </text>

                  <rect x="600" y="112" width="200" height="120" rx="6" fill="#fafafa" stroke="#e4e4e7" />
                  <text x="700" y="133" textAnchor="middle" fill="#09090b" fontSize="11" fontWeight="600">
                    Cajas, Escaleras y Servicios
                  </text>
                  <text x="700" y="150" textAnchor="middle" fill="#71717a" fontSize="10">
                    Ascensores, vitrinas y equipos TI
                  </text>
                  <text x="700" y="185" textAnchor="middle" fill="#52525b" fontSize="10">
                    Apagado programado al cierre
                  </text>
                </svg>
                <p className="text-[11px] text-zinc-500">
                  Si deseas adjuntar un plano propio en imagen o PDF para otra sede, usa el botón{" "}
                  <strong>Incorporar sede</strong> en el menú Herramientas.
                </p>
              </div>
            )}
          </div>
        )}
      </div>
    </dialog>
  );
}
