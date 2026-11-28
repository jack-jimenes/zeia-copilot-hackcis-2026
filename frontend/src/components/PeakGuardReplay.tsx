"use client";

import { useEffect, useState } from "react";
import {
  Area,
  AreaChart,
  CartesianGrid,
  Legend,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { CheckCircle2, Play, RotateCcw, ShieldAlert, Zap } from "lucide-react";
import { fetchPeakGuardReplay, formatPEN } from "@/lib/api";
import type { PeakGuardReplay } from "@/lib/types";

interface PeakGuardReplayProps {
  tc: number;
  onTriggerWorkOrder: (targetId: string) => void;
}

export function PeakGuardReplay({ tc, onTriggerWorkOrder }: PeakGuardReplayProps) {
  const [episode, setEpisode] = useState<"2026-07-25" | "2026-07-03">("2026-07-25");
  const [data, setData] = useState<PeakGuardReplay | null>(null);
  const [stepIdx, setStepIdx] = useState<number>(16);
  const [playing, setPlaying] = useState(false);
  const [guardActive, setGuardActive] = useState(true);

  useEffect(() => {
    let active = true;
    fetchPeakGuardReplay(episode, tc)
      .then((res) => {
        if (active) {
          setData(res);
          setStepIdx(res.series.length);
        }
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [episode, tc]);

  useEffect(() => {
    if (!playing || !data) return;
    if (stepIdx >= data.series.length) {
      setPlaying(false);
      return;
    }
    const timer = setTimeout(() => {
      setStepIdx((prev) => prev + 1);
    }, 260);
    return () => clearTimeout(timer);
  }, [playing, stepIdx, data]);

  function startReplay() {
    setGuardActive(true);
    setStepIdx(3);
    setPlaying(true);
  }

  if (!data) {
    return (
      <div className="flex h-[290px] items-center justify-center text-xs text-slate-500">
        Cargando episodio real de telemetría 15-min...
      </div>
    );
  }

  const visibleSeries = data.series.slice(0, stepIdx);

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => setEpisode("2026-07-25")}
            className={`rounded-lg px-2.5 py-1 text-[11px] font-semibold transition ${
              episode === "2026-07-25"
                ? "bg-[#0B1F3A] text-white"
                : "border border-slate-200 bg-slate-50 text-slate-700"
            }`}
          >
            Episodio 25 Jul (555.2 kW)
          </button>
          <button
            type="button"
            onClick={() => setEpisode("2026-07-03")}
            className={`rounded-lg px-2.5 py-1 text-[11px] font-semibold transition ${
              episode === "2026-07-03"
                ? "bg-[#0B1F3A] text-white"
                : "border border-slate-200 bg-slate-50 text-slate-700"
            }`}
          >
            Episodio 03 Jul (Pico Kallpa 601 kW)
          </button>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={startReplay}
            className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white shadow-xs transition hover:bg-emerald-700"
          >
            <Play className="h-3.5 w-3.5 fill-current" />
            <span>{playing ? "Simulando..." : "Simular Peak-Guard en Vivo"}</span>
          </button>
          <button
            type="button"
            onClick={() => setGuardActive((v) => !v)}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-[11px] font-medium text-slate-700 hover:bg-slate-50"
          >
            <RotateCcw className="h-3 w-3" />
            <span>{guardActive ? "Ocultar Corte" : "Mostrar Corte"}</span>
          </button>
        </div>
      </div>

      <div className="h-[215px] w-full">
        <ResponsiveContainer width="100%" height="100%">
          <AreaChart data={visibleSeries} margin={{ top: 10, right: 12, left: 0, bottom: 0 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
            <XAxis dataKey="hhmm" stroke="#64748b" fontSize={11} />
            <YAxis stroke="#64748b" fontSize={11} domain={[300, 580]} unit=" kW" />
            <Tooltip
              contentStyle={{
                backgroundColor: "#ffffff",
                borderColor: "#cbd5e1",
                borderRadius: "10px",
                fontSize: "11px",
              }}
            />
            <Legend wrapperStyle={{ fontSize: "11px" }} />
            <ReferenceLine
              y={data.cap_kw}
              stroke="#0B1F3A"
              strokeDasharray="4 4"
              label={{ value: `Límite Peak-Guard ${data.cap_kw} kW`, position: "insideTopLeft", fill: "#0B1F3A", fontSize: 10, fontWeight: 600 }}
            />
            <Area
              type="monotone"
              dataKey="sum3_kw"
              name="Demanda Real Sin Control (kW)"
              stroke="#E11D48"
              fill="#FFE4E6"
              fillOpacity={0.65}
              strokeWidth={2.5}
              isAnimationActive={false}
            />
            {guardActive && (
              <Area
                type="monotone"
                dataKey="peak_guard_kw"
                name="Con Piloto Automático Peak-Guard (kW)"
                stroke="#059669"
                fill="#D1FAE5"
                fillOpacity={0.75}
                strokeWidth={2.5}
                isAnimationActive={false}
              />
            )}
          </AreaChart>
        </ResponsiveContainer>
      </div>

      {/* Línea de tiempo autónoma + Impacto económico */}
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-4">
        {data.timeline.map((step, i) => (
          <div
            key={i}
            className="rounded-xl border border-slate-200 bg-slate-50 px-2.5 py-2 text-[11px]"
          >
            <div className="flex items-center gap-1 font-semibold text-[#0B1F3A]">
              {i === 3 ? (
                <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
              ) : (
                <Zap className="h-3.5 w-3.5 text-amber-600" />
              )}
              <span>
                {step.time} · {step.stage}
              </span>
            </div>
            <p className="mt-0.5 leading-snug text-slate-600">{step.detail}</p>
          </div>
        ))}
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-3.5 py-2 text-xs">
        <div className="flex items-center gap-2 text-emerald-950">
          <ShieldAlert className="h-4 w-4 text-emerald-700" />
          <span>
            <strong>Recorte simulado en 15 min:</strong> -{data.kw_shaved} kW ({data.peak_real_kw} →{" "}
            {data.peak_guarded_kw} kW) ={" "}
            <strong className="text-emerald-700">{formatPEN(data.savings_pen)} salvados</strong>{" "}
            (a {formatPEN(data.kw_hp_pen)}/kW-mes).
          </span>
        </div>
        <button
          type="button"
          onClick={() => onTriggerWorkOrder("PICO_HP_20260725_1830")}
          className="rounded-lg bg-[#0B1F3A] px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-slate-800"
        >
          Despachar Bloqueo Chiller →
        </button>
      </div>
    </div>
  );
}
