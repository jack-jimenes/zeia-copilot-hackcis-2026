"use client";

import { useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  Building2,
  CheckCircle2,
  Fan,
  FileCode2,
  Layers,
  Lightbulb,
  PlugZap,
  Snowflake,
} from "lucide-react";
import { formatPEN } from "@/lib/api";
import type { BusinessAreaCard, FloorComparisonItem } from "@/lib/types";

interface CircuitParetoMapProps {
  siteName: string;
  dataStatus: string;
  isSimulated: boolean;
  areas: BusinessAreaCard[];
  floors: FloorComparisonItem[];
  selectedAreaId?: string;
  onOpenUnifilarModal: () => void;
  onNavigateSimulator: () => void;
  onResetToSalaverry: () => void;
}

const AREA_ICONS: Record<string, typeof Snowflake> = {
  climatizacion: Snowflake,
  iluminacion: Lightbulb,
  ventilacion: Fan,
  servicios: PlugZap,
  no_medido: Layers,
};

export function CircuitParetoMap({
  siteName,
  dataStatus,
  isSimulated,
  areas,
  floors,
  selectedAreaId,
  onOpenUnifilarModal,
  onNavigateSimulator,
  onResetToSalaverry,
}: CircuitParetoMapProps) {
  const [activeAreaId, setActiveAreaId] = useState<string>(
    selectedAreaId || areas[0]?.area_id || "climatizacion"
  );
  const [showTech, setShowTech] = useState(false);

  const selectedArea =
    areas.find((a) => a.area_id === activeAreaId) || areas[0];
  const primaryAreas = areas.filter((a) => a.area_id !== "no_medido");
  const unmeteredArea = areas.find((a) => a.area_id === "no_medido");

  return (
    <div className="space-y-4">
      {isSimulated && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-blue-200 bg-blue-50/70 px-4 py-2.5 text-xs text-zinc-900">
          <span>
            <strong>Vista Previa Multi-Sede ({siteName}):</strong> Estás inspeccionando un perfil{" "}
            <span className="font-semibold text-[#0052CC]">{dataStatus}</span> escalado desde el
            modelo de Salaverry.
          </span>
          <button
            type="button"
            onClick={onResetToSalaverry}
            className="rounded-md bg-white px-2.5 py-1 text-[11px] font-medium text-[#0052CC] shadow-2xs hover:bg-zinc-50"
          >
            ← Volver a Sede Salaverry (Auditada)
          </button>
        </div>
      )}

      {/* 4 Áreas de Negocio Humanas + Respaldo del Plano */}
      <section className="rounded-xl border border-zinc-200 bg-white p-5 shadow-2xs">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-zinc-100 pb-4">
          <div>
            <div className="flex items-center gap-2">
              <Building2 className="h-4 w-4 text-[#0052CC]" />
              <h2 className="text-sm font-semibold tracking-tight text-zinc-950">
                ¿Qué parte de la tienda está consumiendo el dinero? ({siteName})
              </h2>
              <span className="rounded border border-zinc-200 bg-zinc-50 px-2 py-0.5 text-[10px] font-medium text-zinc-700">
                {dataStatus}
              </span>
            </div>
            <p className="mt-0.5 text-xs text-zinc-500">
              Haz clic en cualquier área operativa para ver qué equipos revisar y cuánto ahorro mensual representa.
            </p>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setShowTech((v) => !v)}
              className="rounded-md border border-zinc-200 bg-zinc-50 px-2.5 py-1.5 text-[11px] font-medium text-zinc-600 hover:text-zinc-950"
            >
              {showTech ? "Ocultar ficha técnica" : "Ficha técnica"}
            </button>
            <button
              type="button"
              onClick={onOpenUnifilarModal}
              className="inline-flex items-center gap-1.5 rounded-md border border-zinc-200 bg-white px-3 py-1.5 text-xs font-medium text-zinc-900 hover:bg-zinc-50"
            >
              <FileCode2 className="h-3.5 w-3.5 text-[#0052CC]" />
              <span>Ver Plano de Infraestructura</span>
            </button>
          </div>
        </div>

        <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
          {primaryAreas.map((area) => {
            const Icon = AREA_ICONS[area.area_id] || Layers;
            const active = selectedArea?.area_id === area.area_id;
            return (
              <button
                key={area.area_id}
                type="button"
                onClick={() => setActiveAreaId(area.area_id)}
                className={`flex flex-col justify-between rounded-xl border p-4 text-left transition ${
                  active
                    ? "border-[#0052CC] bg-blue-50/30 ring-1 ring-[#0052CC]/25"
                    : "border-zinc-200 bg-white hover:border-zinc-300 hover:bg-zinc-50/60"
                }`}
              >
                <div>
                  <div className="flex items-center justify-between gap-2">
                    <Icon
                      className={`h-4 w-4 ${active ? "text-[#0052CC]" : "text-zinc-500"}`}
                    />
                    <span
                      className={`rounded border px-1.5 py-0.5 text-[10px] font-medium ${
                        area.status === "critical"
                          ? "border-rose-200 bg-rose-50 text-rose-700"
                          : area.status === "warning"
                            ? "border-amber-200 bg-amber-50 text-amber-800"
                            : "border-zinc-200 bg-zinc-50 text-zinc-600"
                      }`}
                    >
                      {area.share_pct}% del gasto
                    </span>
                  </div>
                  <h3 className="mt-2.5 text-xs font-semibold text-zinc-950">{area.name}</h3>
                  <p className="mt-0.5 line-clamp-2 text-[11px] text-zinc-500">{area.subtitle}</p>
                </div>

                <div className="mt-3 border-t border-zinc-100 pt-2.5">
                  <div className="flex items-baseline justify-between">
                    <span className="text-base font-semibold text-zinc-950 tabular-nums">
                      {formatPEN(area.cost_pen)}
                      <span className="text-[11px] font-normal text-zinc-400">/mes</span>
                    </span>
                    <span className="text-[11px] font-semibold text-[#0052CC] tabular-nums">
                      -{formatPEN(area.monthly_savings_pen)}
                    </span>
                  </div>
                </div>
              </button>
            );
          })}
        </div>

        {unmeteredArea && (
          <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-zinc-200 bg-zinc-50 px-3.5 py-2 text-xs text-zinc-600">
            <span>
              <strong className="font-medium text-zinc-900">{unmeteredArea.name}:</strong>{" "}
              {unmeteredArea.plain_headline} ({formatPEN(unmeteredArea.cost_pen)}/mes)
              {showTech && (
                <span className="ml-1.5 font-mono text-[10px] text-zinc-400">
                  · {unmeteredArea.technical_ref}
                </span>
              )}
            </span>
            <button
              type="button"
              onClick={() => setActiveAreaId("no_medido")}
              className="text-[11px] font-medium text-[#0052CC] hover:underline"
            >
              Ver detalle →
            </button>
          </div>
        )}
      </section>

      {/* Detalle del Área + Comparativa Pisos 1–4 */}
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
        {/* Comparativa de Iluminación por Pisos (00:00–07:00 h) */}
        <section className="rounded-xl border border-zinc-200 bg-white p-5 shadow-2xs xl:col-span-5">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Lightbulb className="h-4 w-4 text-rose-600" />
              <h2 className="text-sm font-semibold tracking-tight text-zinc-950">
                Comparativa por Pisos (Tienda Cerrada)
              </h2>
            </div>
            <span className="text-[11px] text-zinc-500">12:00 a.m. – 7:00 a.m.</span>
          </div>
          <p className="mt-0.5 text-xs text-zinc-500">
            Detecta automáticamente qué piso consume más electricidad de madrugada.
          </p>

          <div className="mt-4 space-y-3">
            {floors.map((f) => (
              <div
                key={f.circuit_id}
                className={`rounded-lg border p-3 ${
                  f.is_top_offender
                    ? "border-rose-200 bg-rose-50/40"
                    : "border-zinc-200 bg-zinc-50/50"
                }`}
              >
                <div className="flex items-center justify-between gap-2 text-xs">
                  <div className="flex items-center gap-2">
                    <span className="font-semibold text-zinc-950">{f.floor_label}</span>
                    <span className="text-[11px] text-zinc-500">{f.zone_desc}</span>
                    {f.is_top_offender && (
                      <span className="rounded border border-rose-200 bg-white px-1.5 py-0.5 text-[9.5px] font-semibold text-rose-700">
                        MAYOR CONSUMO NOCTURNO
                      </span>
                    )}
                  </div>
                  <span className="font-semibold text-zinc-950 tabular-nums">
                    {formatPEN(f.est_night_pen)}/mes
                  </span>
                </div>

                <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-zinc-200">
                  <div
                    className={`h-full rounded-full ${
                      f.is_top_offender ? "bg-rose-600" : "bg-[#0052CC]"
                    }`}
                    style={{ width: `${Math.max(f.share_night_pct, 8)}%` }}
                  />
                </div>

                <div className="mt-1.5 flex items-center justify-between text-[11px] text-zinc-500">
                  <span>{f.plain_note}</span>
                  <span className="text-[11px] font-medium text-zinc-600 tabular-nums">
                    {f.share_night_pct}% nocturno
                    {showTech ? ` · ${f.night_avg_kw} kW (${f.technical_ref})` : ""}
                  </span>
                </div>
              </div>
            ))}
          </div>
        </section>

        {/* Estrategia de Ahorro del Área Seleccionada */}
        {selectedArea && (
          <section className="flex flex-col justify-between rounded-xl border border-zinc-200 bg-white p-5 shadow-2xs xl:col-span-7">
            <div>
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-zinc-100 pb-3.5">
                <div>
                  {showTech && (
                    <span className="font-mono text-[10px] uppercase tracking-wide text-zinc-400">
                      Ref. técnica: {selectedArea.technical_ref}
                    </span>
                  )}
                  <h2 className="text-sm font-semibold text-zinc-950">{selectedArea.name}</h2>
                </div>
                <div className="text-right">
                  <span className="block text-[11px] text-zinc-500">Ahorro estimado al corregir</span>
                  <span className="text-lg font-semibold text-[#0052CC] tabular-nums">
                    {formatPEN(selectedArea.monthly_savings_pen)}/mes
                  </span>
                </div>
              </div>

              <div className="mt-4 space-y-3 text-xs">
                <div className="rounded-lg border border-zinc-200 bg-zinc-50/70 p-3">
                  <p className="font-semibold text-zinc-950">Qué está pasando</p>
                  <p className="mt-1 leading-relaxed text-zinc-600">
                    {selectedArea.plain_diagnosis}
                  </p>
                </div>

                <div className="rounded-lg border border-blue-200/80 bg-blue-50/40 p-3">
                  <p className="font-semibold text-zinc-950">Estrategia de ahorro recomendada</p>
                  <p className="mt-1 leading-relaxed text-zinc-700">
                    {selectedArea.plain_strategy}
                  </p>
                </div>

                {selectedArea.equipment_list.length > 0 && (
                  <div>
                    <p className="mb-2 text-[11px] font-medium uppercase tracking-wide text-zinc-400">
                      Equipos incluidos en esta área
                    </p>
                    <div className="divide-y divide-zinc-200 rounded-lg border border-zinc-200">
                      {selectedArea.equipment_list.map((eq) => (
                        <div
                          key={eq.id}
                          className="flex items-center justify-between gap-2 px-3 py-2 text-xs"
                        >
                          <div className="flex items-center gap-2">
                            {eq.status === "critical" ? (
                              <AlertTriangle className="h-3.5 w-3.5 text-rose-600" />
                            ) : (
                              <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
                            )}
                            <div>
                              <span className="font-medium text-zinc-950">{eq.name}</span>
                              {showTech && (
                                <span className="ml-2 font-mono text-[10px] text-zinc-400">
                                  ({eq.technical_ref})
                                </span>
                              )}
                            </div>
                          </div>
                          <span className="font-medium text-zinc-800 tabular-nums">
                            {formatPEN(eq.cost_pen)}/mes
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            </div>

            <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-zinc-100 pt-3.5">
              <span className="text-xs text-zinc-500 tabular-nums">
                Impacto anual 1 tienda:{" "}
                <strong className="font-semibold text-zinc-950">
                  {formatPEN(selectedArea.annual_savings_pen)}/año
                </strong>
              </span>
              <button
                type="button"
                onClick={onNavigateSimulator}
                className="inline-flex items-center gap-1.5 rounded-md bg-zinc-950 px-3.5 py-2 text-xs font-medium text-white transition hover:bg-zinc-800"
              >
                <span>Simular impacto en cadena</span>
                <ArrowRight className="h-3.5 w-3.5" />
              </button>
            </div>
          </section>
        )}
      </div>
    </div>
  );
}
