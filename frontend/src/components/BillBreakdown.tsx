"use client";

import { CircleCheck, TriangleAlert } from "lucide-react";
import { formatPEN } from "@/lib/api";
import type { BillBreakdown, BillLine } from "@/lib/types";
import { InfoTip } from "./InfoTip";

const DRIVERS: Record<BillLine["driver"], { label: string; color: string }> = {
  consumo: { label: "Depende de los kWh", color: "#185640" },
  demanda: { label: "Depende del pico en hora punta", color: "#c96a3b" },
  reactiva: { label: "Depende del factor de potencia", color: "#d4a24c" },
  fijo: { label: "Cargo fijo", color: "#8aa397" },
  regulado: { label: "Recargo regulado", color: "#64748b" },
  sin_detalle: { label: "El recibo no lo detalla", color: "#b8c5bd" },
};

export function BillBreakdownPanel({ breakdown }: { breakdown: BillBreakdown }) {
  const failed = breakdown.checks.filter((check) => check.ok === false);
  const max = Math.max(1, ...breakdown.lines.map((line) => line.pen));
  const controllable = breakdown.lines
    .filter((line) => line.driver === "demanda" || line.driver === "reactiva")
    .reduce((sum, line) => sum + line.pen, 0);
  const coincident = breakdown.coincident_demand;

  return (
    <section className="exec-panel bill-breakdown" aria-label="Conceptos del recibo">
      <div className="panel-header">
        <div>
          <div className="panel-title-row">
            <h2>Qué te cobra el recibo</h2>
            <InfoTip
              label="Cómo se arma el desglose"
              text="Cada concepto impreso en el recibo, en soles con su parte del IGV. Los cargos en dólares se convierten con el tipo de cambio del panel. Las líneas suman el total del recibo."
            />
          </div>
          <p>
            {breakdown.detailed
              ? `${formatPEN(controllable)} dependen del pico en hora punta y de la reactiva: se pueden gestionar.`
              : "Este recibo no detalla sus conceptos: solo se separa el recargo por reactiva."}
          </p>
        </div>
        {breakdown.checks_ok === true && (
          <span className="threshold-pill is-ok" title={breakdown.checks.map((check) => check.detail).join("\n")}>
            <CircleCheck size={13} aria-hidden="true" className="mr-1" /> Montos verificados
          </span>
        )}
        {breakdown.checks_ok === false && (
          <span className="threshold-pill is-alert">
            <TriangleAlert size={13} aria-hidden="true" className="mr-1" /> Revisar lectura del recibo
          </span>
        )}
      </div>

      <ul className="bill-lines">
        {breakdown.lines.map((line) => (
          <li key={line.key} data-tour={line.key === "reactiva" ? "agent-reactive" : undefined}>
            <div className="bill-line-head">
              <span>
                {line.label}
                <small>{DRIVERS[line.driver].label}{line.currency === "USD" ? ` · US$ ${line.original.toLocaleString("es-PE", { maximumFractionDigits: 2 })}` : ""}</small>
              </span>
              <strong>
                {formatPEN(line.pen)} <small>{line.share_pct.toLocaleString("es-PE", { maximumFractionDigits: 1 })} %</small>
              </strong>
            </div>
            <span className="bill-line-track">
              <span style={{ width: `${Math.max(2, (100 * line.pen) / max)}%`, background: DRIVERS[line.driver].color }} />
            </span>
          </li>
        ))}
      </ul>

      {coincident?.kw ? (
        <p className="panel-footnote" data-tour="agent-peak">
          Potencia facturada sobre la demanda coincidente: <strong>{coincident.kw.toLocaleString("es-PE", { maximumFractionDigits: 1 })} kW</strong>
          {coincident.at && ` el ${coincident.at}`}
          {coincident.contracted_kw ? ` · contratada ${coincident.contracted_kw.toLocaleString("es-PE")} kW` : ""}.
        </p>
      ) : null}
      {failed.length > 0 && (
        <ul className="panel-footnote bill-checks">
          {failed.map((check) => <li key={check.check}>{check.detail}</li>)}
        </ul>
      )}
    </section>
  );
}
