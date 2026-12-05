"use client";

import { useState } from "react";
import { ArrowRight, Building2, Info, Plus } from "lucide-react";
import { ToggleSwitch } from "@/components/ToggleSwitch";
import { formatPEN } from "@/lib/api";
import type { PortfolioPayload } from "@/lib/types";
import { ZeiaLoading } from "./ZeiaLoading";

interface PortfolioViewProps {
  portfolio: PortfolioPayload | null;
  error?: string;
  onRetry: () => void;
  onSelectSite: (siteId: string) => void;
  onNavigateSimulator: () => void;
  onOpenOnboard?: () => void;
}

export function PortfolioView({
  portfolio,
  error,
  onRetry,
  onSelectSite,
  onNavigateSimulator,
  onOpenOnboard,
}: PortfolioViewProps) {
  const [onlyAudited, setOnlyAudited] = useState(false);

  if (!portfolio) {
    return error ? <section className="evidence-panel">
      <p role="alert">{error}</p>
      <button type="button" className="approval-button mt-3" onClick={onRetry}>Reintentar</button>
    </section> : <ZeiaLoading title="Cargando la comparación de sedes…"/>;
  }

  const visibleSites = onlyAudited
    ? portfolio.sites.filter((s) => !s.is_simulated && s.monthly_bill_pen != null)
    : portfolio.sites;

  const k = portfolio.portfolio_kpis;

  return (
    <div className="space-y-4">
      {/* KPIs de Portafolio Multi-Sede */}
      <section className="grid grid-cols-1 gap-4 md:grid-cols-3">
        <article className="rounded-xl border border-zinc-200 bg-white p-5 shadow-2xs">
          <div className="flex items-center justify-between text-xs font-medium text-zinc-500">
            <span>Sedes con recibo registrado</span>
            <span className="rounded border border-zinc-200 bg-zinc-50 px-2 py-0.5 text-[10px] text-zinc-700">
              RECIBO
            </span>
          </div>
          <p className="mt-2 text-2xl font-semibold text-zinc-950 tabular-nums">
            {k.audited_sites} {k.audited_sites === 1 ? "sede" : "sedes"}
          </p>
          <p className="mt-1 text-xs text-zinc-500">
            Oportunidad estimada promedio{" "}
            <strong className="font-medium text-rose-600 tabular-nums">
              {k.reference_monthly_waste_pen == null ? "Sin recibos del período" : `${formatPEN(k.reference_monthly_waste_pen)}/mes`}
            </strong>
          </p>
        </article>

        <article className="rounded-xl border border-dashed border-zinc-300 bg-white p-5 shadow-2xs">
          <div className="flex items-center justify-between text-xs font-medium text-zinc-600">
            <span>Vista de Red (Ranking)</span>
            <span className="rounded border border-blue-200 bg-blue-50 px-2 py-0.5 text-[10px] font-medium text-[#0052CC]">
              {k.simulated_preview_sites} SIMULADAS
            </span>
          </div>
          <p className="mt-2 text-2xl font-semibold text-zinc-950 tabular-nums">
            {portfolio.sites.length} locales en consola
          </p>
          <p className="mt-1 text-xs text-zinc-500">
            Ordenados automáticamente de mayor a menor pérdida evitable
          </p>
        </article>

        <article className="rounded-xl border border-dashed border-zinc-300 bg-white p-5 shadow-2xs">
          <div className="flex items-center justify-between text-xs font-medium text-zinc-600">
            <span>Potencial Cadena ({k.chain_scale_reference} locales)</span>
            <span className="rounded border border-blue-200 bg-blue-50 px-2 py-0.5 text-[10px] font-medium text-[#0052CC]">
              PROYECCIÓN · POR VALIDAR
            </span>
          </div>
          <p className="mt-2 text-2xl font-semibold text-[#0052CC] tabular-nums">
            {k.projected_300_annual_savings_pen == null ? "Sin base de cálculo" : <>{formatPEN(k.projected_300_annual_savings_pen)}
              <span className="text-sm font-normal text-zinc-400">/año</span></>}
          </p>
          {k.projected_300_low_pen != null && k.projected_300_high_pen != null && (
            <p className="mt-0.5 text-[11px] text-zinc-500 tabular-nums">
              Rango por formatos: {formatPEN(k.projected_300_low_pen)} – {formatPEN(k.projected_300_high_pen)}
            </p>
          )}
          <button
            type="button"
            onClick={onNavigateSimulator}
            className="mt-1 text-xs font-medium text-[#0052CC] hover:underline"
          >
            Ajustar supuestos en Simulador →
          </button>
        </article>
      </section>

      {/* Tabla Ranking por Excepción */}
      <section className="rounded-xl border border-zinc-200 bg-white p-5 shadow-2xs">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-zinc-100 pb-4">
          <div>
            <div className="flex items-center gap-2">
              <Building2 className="h-4 w-4 text-[#0052CC]" />
              <h2 className="text-sm font-semibold tracking-tight text-zinc-950">
                Ranking de Locales por Desperdicio Evitable
              </h2>
            </div>
            <p className="mt-0.5 text-xs text-zinc-500">
              Haz clic en cualquier tienda para inspeccionar su infraestructura por áreas y pisos.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {onOpenOnboard && <button
              type="button"
              onClick={onOpenOnboard}
              className="inline-flex items-center gap-1.5 rounded-md border border-blue-200 bg-blue-50/70 px-3 py-1.5 text-xs font-medium text-[#0052CC] hover:bg-blue-100"
            >
              <Plus className="h-3.5 w-3.5" />
              <span>Incorporar nueva sede</span>
            </button>}
            <div className="rounded-lg border border-zinc-200 bg-zinc-50 px-3 py-1.5">
              <ToggleSwitch
                checked={onlyAudited}
                onChange={setOnlyAudited}
                label="Solo Auditadas"
                ariaLabel="Mostrar solo sedes auditadas"
              />
            </div>
          </div>
        </div>

        <div className="mt-3 flex items-start gap-2 rounded-lg border border-zinc-200 bg-zinc-50 px-3.5 py-2 text-xs text-zinc-600">
          <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#0052CC]" />
          <span>{portfolio.disclaimer}</span>
        </div>

        <div className="mt-4 overflow-x-auto">
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-zinc-200 text-[11px] font-medium text-zinc-500">
                <th className="py-2.5 pr-3">Sede / Formato</th>
                <th className="px-3 py-2.5">Estado de Datos</th>
                <th className="px-3 py-2.5 text-right">Factura Mes</th>
                <th className="px-3 py-2.5 text-right">Gasto Evitable</th>
                <th className="px-3 py-2.5">Foco Principal Detectado</th>
                <th className="py-2.5 pl-3 text-right">Acción</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-200">
              {visibleSites.map((s) => (
                <tr
                  key={s.site_id}
                  onClick={() => onSelectSite(s.site_id)}
                  className="cursor-pointer transition hover:bg-zinc-50/90"
                >
                  <td className="py-3 pr-3">
                    <div className="font-semibold text-zinc-950">{s.name}</div>
                    <div className="text-[11px] text-zinc-500">
                      {s.city} · {s.format}
                    </div>
                  </td>
                  <td className="px-3 py-3">
                    <span
                      className={`inline-flex whitespace-nowrap rounded border px-2 py-0.5 text-[10px] font-medium ${
                        s.is_simulated
                          ? "border-blue-200 bg-blue-50 text-[#0052CC]"
                          : "border-emerald-200 bg-emerald-50 text-emerald-800"
                      }`}
                    >
                      {s.is_simulated ? "SIMULADO · MODELO MULTI-SEDE" : s.data_status}
                    </span>
                  </td>
                  <td className="px-3 py-3 text-right font-medium text-zinc-800 tabular-nums">
                    {s.monthly_bill_pen == null ? "Sin recibo" : formatPEN(s.monthly_bill_pen)}
                  </td>
                  <td className="px-3 py-3 text-right tabular-nums">
                    <span className="font-semibold text-rose-600">
                      {s.recoverable_waste_monthly_pen == null ? "Sin estimación" : `${formatPEN(s.recoverable_waste_monthly_pen)}/mes`}
                    </span>
                    {s.waste_pct_of_bill != null && <span className="block text-[10px] text-zinc-500">
                      {s.waste_pct_of_bill}% del recibo
                    </span>}
                  </td>
                  <td className="max-w-xs px-3 py-3 text-[11px] text-zinc-600">{s.top_issue}</td>
                  <td className="py-3 pl-3 text-right">
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        onSelectSite(s.site_id);
                      }}
                      className="inline-flex items-center gap-1 rounded-md border border-zinc-200 bg-white px-2.5 py-1 text-[11px] font-medium text-zinc-900 hover:bg-zinc-950 hover:text-white"
                    >
                      <span>Inspeccionar</span>
                      <ArrowRight className="h-3 w-3" />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
