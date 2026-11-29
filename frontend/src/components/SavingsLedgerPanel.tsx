"use client";

import { useState } from "react";
import { ArrowRight, CheckCircle2, SlidersHorizontal } from "lucide-react";
import { ToggleSwitch } from "@/components/ToggleSwitch";
import { formatPEN } from "@/lib/api";
import type { SavingsLedgerItem } from "@/lib/types";

interface SavingsLedgerPanelProps {
  items: SavingsLedgerItem[];
  onInspectArea: (areaId: string) => void;
  onOpenSimulator: () => void;
  onToggleAction: (actionId: string, approved: boolean) => void;
}

export function SavingsLedgerPanel({
  items,
  onInspectArea,
  onOpenSimulator,
  onToggleAction,
}: SavingsLedgerPanelProps) {
  const [showTech, setShowTech] = useState(false);
  const approvedMonthly = items
    .filter((i) => i.approved)
    .reduce((acc, i) => acc + i.monthly_savings_pen, 0);

  return (
    <section className="flex h-full flex-col justify-between rounded-xl border border-zinc-200 bg-white p-5 shadow-2xs">
      <div>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <CheckCircle2 className="h-4 w-4 text-[#0052CC]" />
            <h2 className="text-sm font-semibold tracking-tight text-zinc-950">
              Bitácora de Acciones y Ahorros
            </h2>
          </div>
          <div className="flex items-center gap-2">
            {approvedMonthly > 0 && (
              <span className="rounded border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[10px] font-semibold text-emerald-800 tabular-nums">
                Aprobado: {formatPEN(approvedMonthly)}/mes
              </span>
            )}
            <button
              type="button"
              onClick={() => setShowTech((v) => !v)}
              className="rounded border border-zinc-200 bg-zinc-50 px-2 py-0.5 text-[10px] font-medium text-zinc-600 hover:text-zinc-950"
            >
              {showTech ? "Ocultar ficha técnica" : "Ficha técnica"}
            </button>
          </div>
        </div>
        <p className="mt-0.5 text-xs text-zinc-500">
          Aprueba con un clic las acciones recomendadas desde la web para activar el control en tienda.
        </p>

        <div className="mt-4 divide-y divide-zinc-200 rounded-lg border border-zinc-200">
          {items.map((item) => {
            const isPeak = item.tariff_axis === "DEMANDA_HORA_PUNTA_15M";
            const isFine = item.tariff_axis === "MULTA_ENERGIA_DESPERDICIADA";
            return (
              <div key={item.action_id} className="p-3">
                <div className="flex items-center justify-between gap-2">
                  <span
                    className={`rounded border px-1.5 py-0.5 text-[10px] font-medium ${
                      isPeak
                        ? "border-blue-200 bg-blue-50 text-[#0052CC]"
                        : isFine
                          ? "border-amber-200 bg-amber-50 text-amber-800"
                          : "border-rose-200 bg-rose-50 text-rose-700"
                    }`}
                  >
                    {item.tariff_badge}
                  </span>
                  <span className="text-xs font-semibold text-zinc-950 tabular-nums">
                    {formatPEN(item.monthly_savings_pen)}
                    <span className="font-normal text-zinc-500">/mes</span>
                  </span>
                </div>

                <p className="mt-1.5 text-xs font-medium text-zinc-950">{item.title}</p>
                <p className="mt-0.5 text-[11px] leading-snug text-zinc-500">
                  {item.event_impact_text}
                </p>

                <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <ToggleSwitch
                      checked={item.approved}
                      onChange={(next) => onToggleAction(item.action_id, next)}
                      label={item.approved ? "Aprobada" : "Aprobar"}
                      ariaLabel={`Aprobar medida ${item.area_name}`}
                    />
                    {showTech && (
                      <span className="rounded bg-zinc-100 px-1.5 py-0.5 font-mono text-[10px] text-zinc-500">
                        {item.technical_ref}
                      </span>
                    )}
                  </div>
                  <button
                    type="button"
                    onClick={() => onInspectArea(item.area_id)}
                    className="inline-flex shrink-0 items-center gap-1 text-[11px] font-medium text-[#0052CC] hover:underline"
                  >
                    <span>Ver área</span>
                    <ArrowRight className="h-3 w-3" />
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      </div>

      <div className="mt-4 border-t border-zinc-100 pt-3">
        <button
          type="button"
          onClick={onOpenSimulator}
          className="flex w-full items-center justify-between rounded-md bg-zinc-950 px-3.5 py-2.5 text-xs font-medium text-white transition hover:bg-zinc-800"
        >
          <span className="flex items-center gap-2">
            <SlidersHorizontal className="h-3.5 w-3.5 text-blue-400" />
            <span>Simular Ahorro en Cadena (1–300 locales)</span>
          </span>
          <ArrowRight className="h-3.5 w-3.5 text-zinc-400" />
        </button>
      </div>
    </section>
  );
}
