"use client";

import { useState } from "react";
import { ArrowUpRight, Radio } from "lucide-react";
import { formatPEN } from "@/lib/api";
import type { InfrastructureTarget } from "@/lib/infrastructure";
import type { AnomalyEvent, AnomalyReport } from "@/lib/types";
import { InfoTip } from "./InfoTip";

const VISIBLE = 6;
const WEEKDAYS = ["dom", "lun", "mar", "mié", "jue", "vie", "sáb"];
const BANDS: Record<AnomalyEvent["band"], string> = {
  nocturno: "Madrugada (23–07 h)",
  hora_punta: "Hora punta (18–23 h)",
  comercial: "Horario comercial",
};

const kw = (value: number) => value.toLocaleString("es-PE", { maximumFractionDigits: 1 });

// Las horas llegan como hora local de la sede (sin zona): se leen del texto para no desplazarlas.
function parts(iso: string) {
  const [day, time] = iso.split("T");
  const [y, m, d] = day.split("-").map(Number);
  return { y, m, d, hhmm: time.slice(0, 5), weekday: WEEKDAYS[new Date(y, m - 1, d).getDay()] };
}

function when(start: string, end: string): string {
  const a = parts(start);
  const b = parts(end);
  const dayA = `${a.weekday} ${String(a.d).padStart(2, "0")}/${String(a.m).padStart(2, "0")}`;
  const sameDay = start.slice(0, 10) === end.slice(0, 10) || (b.hhmm === "00:00" && a.hhmm !== "00:00" &&
    new Date(b.y, b.m - 1, b.d).getTime() - new Date(a.y, a.m - 1, a.d).getTime() === 86_400_000);
  if (sameDay) return `${dayA} · ${a.hhmm}–${b.hhmm === "00:00" ? "24:00" : b.hhmm}`;
  return `${dayA} ${a.hhmm} → ${b.weekday} ${String(b.d).padStart(2, "0")}/${String(b.m).padStart(2, "0")} ${b.hhmm}`;
}

function where(event: AnomalyEvent): string {
  return [
    event.circuit_code,
    event.floor_number ? `Piso ${event.floor_number}` : null,
    event.board_code && event.board_code !== event.circuit_code ? `tablero ${event.board_code}` : null,
  ].filter(Boolean).join(" · ");
}

function monthLabel(ym: string): string {
  const [y, m] = ym.split("-").map(Number);
  return new Date(y, m - 1, 1).toLocaleDateString("es-PE", { month: "short", year: "numeric" });
}

export function AnomalyPanel({
  report,
  onInspect,
}: {
  report: AnomalyReport;
  onInspect: (area: string, location?: Omit<InfrastructureTarget, "areaId">) => void;
}) {
  const [showAll, setShowAll] = useState(false);
  const excess = report.events.filter((event) => event.kind === "exceso");
  const drops = report.events.filter((event) => event.kind === "caida");
  const priced = excess.length > 0 && excess.every((event) => event.impact_pen !== null);
  const impact = excess.reduce((sum, event) => sum + (event.impact_pen ?? 0), 0);
  const excessKwh = excess.reduce((sum, event) => sum + event.excess_kwh, 0);
  const ongoing = report.events.filter((event) => event.ongoing);
  const ordered = [...ongoing, ...report.events.filter((event) => !event.ongoing)];
  const shown = showAll ? ordered : ordered.slice(0, VISIBLE);
  const maxMonth = Math.max(1, ...report.months.map((month) => month.excess_kwh));
  const asOf = report.as_of ? parts(report.as_of) : null;

  return (
    <section className="exec-panel anomaly-panel" aria-label="Comportamientos atípicos por circuito" data-tour="agent-anomalies">
      <div className="panel-header">
        <div>
          <div className="panel-title-row">
            <h2>Comportamientos atípicos</h2>
            <InfoTip
              label="Cómo se detecta un comportamiento atípico"
              text={`Cada circuito se compara con su propia historia: ${report.method.baseline} Es atípico si supera ${report.method.threshold.charAt(0).toLowerCase()}${report.method.threshold.slice(1)} El impacto usa los precios de tu recibo.`}
            />
          </div>
          <p>
            Fecha, equipo e impacto estimado de cada evento.
          </p>
        </div>
        {report.live && asOf ? (
          <span className="threshold-pill is-alert anomaly-live">
            <Radio size={13} aria-hidden="true" /> En vivo · corte {String(asOf.d).padStart(2, "0")}/
            {String(asOf.m).padStart(2, "0")} {asOf.hhmm}
          </span>
        ) : (
          null
        )}
      </div>

      <dl className="reconcile-grid anomaly-totals">
        <div>
          <dt>Eventos de consumo atípico</dt>
          <dd>
            {excess.length}
            {ongoing.length > 0 && <small className="anomaly-ongoing-count"> · {ongoing.length} en curso</small>}
          </dd>
        </div>
        <div>
          <dt>Energía sobre lo habitual</dt>
          <dd>{kw(excessKwh)} kWh</dd>
        </div>
        <div>
          <dt>Impacto estimado</dt>
          <dd className="text-waste">
            {priced ? formatPEN(impact) : "—"}
            {!priced && excess.length > 0 && <small className="block font-normal">Falta tarifa para estimar el costo</small>}
          </dd>
        </div>
      </dl>

      {report.watch.length > 0 && (
        <ul className="anomaly-watch" aria-label="Lecturas en observación">
          {report.watch.map((row) => (
            <li key={row.circuit_id}>
              <strong>En observación:</strong> {row.name} marcó {kw(row.kw)} kW en el último corte frente a{" "}
              {kw(row.expected_kw)} kW habituales.
            </li>
          ))}
        </ul>
      )}

      {shown.length > 0 ? (
        <ol className="anomaly-list">
          {shown.map((event) => {
            const circuitId = event.circuit_id.replace(/__resto$/, "");
            return (
              <li key={event.event_id} className={`anomaly-row${event.ongoing ? " is-ongoing" : ""}${event.kind === "caida" ? " is-drop" : ""}`}>
                <div className="anomaly-when">
                  <strong>{when(event.start, event.end)}</strong>
                  <span>
                    {event.ongoing && <em className="anomaly-badge">En curso</em>}
                    {event.kind === "caida" ? "Caída de consumo" : BANDS[event.band]}
                    {event.occurrences > 1 && ` · ${event.occurrences} veces`}
                  </span>
                </div>
                <div className="anomaly-what">
                  <strong>{event.name}</strong>
                  <span className="anomaly-where">{where(event)}</span>
                  <p>{event.summary}</p>
                </div>
                <div className="anomaly-impact">
                  {event.kind === "exceso" ? (
                    <>
                      <strong className="text-waste">
                        {event.impact_pen !== null ? formatPEN(event.impact_pen) : `${kw(event.excess_kwh)} kWh`}
                      </strong>
                      <small>
                        {kw(event.observed_kw)} kW vs. {kw(event.expected_kw)} kW habituales
                        {event.impact_pen !== null && ` · ${kw(event.excess_kwh)} kWh de más`}
                      </small>
                      {event.coincident_hit_kw !== null && event.demand_pen > 0 && (
                        <small className="anomaly-demand">
                          Incluye {formatPEN(event.demand_pen)} de potencia: cayó en la demanda coincidente del recibo
                        </small>
                      )}
                    </>
                  ) : (
                    <>
                      <strong>{kw(event.deficit_kwh)} kWh menos</strong>
                      <small>Revisar si el equipo o su medidor dejó de operar</small>
                    </>
                  )}
                  {event.area_id && (
                    <button
                      type="button"
                      className="op-arrow no-print"
                      onClick={() => onInspect(event.area_id ?? "", {
                        circuitId,
                        floorLabel: event.floor_number ? `Piso ${event.floor_number}` : undefined,
                      })}
                    >
                      Ver en mapa <ArrowUpRight size={14} aria-hidden="true" />
                    </button>
                  )}
                </div>
              </li>
            );
          })}
        </ol>
      ) : (
        <p className="panel-footnote">
          {report.live
            ? "Hasta el último corte, ningún circuito se apartó de su comportamiento habitual."
            : "En este período ningún circuito se apartó de su comportamiento habitual."}
        </p>
      )}

      {ordered.length > VISIBLE && (
        <button type="button" className="opp-expand-btn anomaly-more no-print" onClick={() => setShowAll((value) => !value)}>
          {showAll ? "Ver menos" : `Ver los ${ordered.length} eventos`}
        </button>
      )}

      {report.months.length > 1 && (
        <div className="anomaly-months" aria-label="Energía atípica por mes">
          <small>Energía atípica por mes</small>
          <ul>
            {report.months.map((month) => (
              <li key={month.ym} className={month.ym === report.month ? "is-current" : undefined}>
                <span>{monthLabel(month.ym)}</span>
                <span className="anomaly-month-track">
                  <span style={{ width: `${Math.max(3, (100 * month.excess_kwh) / maxMonth)}%` }} />
                </span>
                <strong>
                  {month.priced ? formatPEN(month.impact_pen) : `${kw(month.excess_kwh)} kWh`}
                </strong>
              </li>
            ))}
          </ul>
        </div>
      )}

      <details className="anomaly-method">
        <summary>Método y calidad de datos</summary>
        <ul>
          <li><strong>Lo habitual:</strong> {report.method.baseline}</li>
          <li><strong>Atípico:</strong> {report.method.threshold}</li>
          <li><strong>Noches:</strong> {report.method.night}</li>
          {drops.length > 0 && <li>{drops.length} caídas atípicas: no suman gasto, pero pueden indicar un equipo o medidor detenido.</li>}
          {report.data_quality.map((row) => (
            <li key={`${row.board}-${row.kind}`}><strong>{row.board}:</strong> {row.detail}</li>
          ))}
        </ul>
      </details>
    </section>
  );
}
