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
import type { PeakGuardReplay as PeakGuardReplayData } from "@/lib/types";

interface PeakGuardReplayProps {
  tc: number;
  onTriggerWorkOrder: (targetId: string) => void;
}

export function PeakGuardReplay({ tc, onTriggerWorkOrder }: PeakGuardReplayProps) {
  const [episode, setEpisode] = useState<"2026-07-25" | "2026-07-03">("2026-07-25");
  const [data, setData] = useState<PeakGuardReplayData | null>(null);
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
    }, 240);
    return () => clearTimeout(timer);
  }, [playing, stepIdx, data]);

  function startReplay() {
    setGuardActive(true);
    setStepIdx(3);
    setPlaying(true);
  }

  if (!data) {
    return (
      <div className="flex h-[360px] items-center justify-center rounded-xl border border-zinc-200 bg-white text-xs text-zinc-500">
        Cargando episodio real de telemetría 15-min...
      </div>
    );
  }

  const visibleSeries = data.series.slice(0, stepIdx);

  return (
    <section className="space-y-4 rounded-xl border border-zinc-200 bg-white p-5 shadow-2xs">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold tracking-tight text-zinc-950">
            Piloto Automático Peak-Guard — Telemetría Real 15-min (Hora Punta 18:00–20:45 h)
          </h2>
          <p className="mt-0.5 text-xs text-zinc-500">
            Detecta la rampa simultánea de Chillers y bloquea el segundo compresor antes del cierre 15-min de Kallpa.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="flex rounded-md border border-zinc-200 bg-zinc-50 p-0.5 text-xs">
            <button
              type="button"
              onClick={() => setEpisode("2026-07-25")}
              className={`rounded px-2.5 py-1 text-xs font-medium transition ${
                episode === "2026-07-25"
                  ? "bg-white text-zinc-950 shadow-2xs"
                  : "text-zinc-500 hover:text-zinc-950"
              }`}
            >
              25 Jul (555.2 kW)
            </button>
            <button
              type="button"
              onClick={() => setEpisode("2026-07-03")}
              className={`rounded px-2.5 py-1 text-xs font-medium transition ${
                episode === "2026-07-03"
                  ? "bg-white text-zinc-950 shadow-2xs"
                  : "text-zinc-500 hover:text-zinc-950"
              }`}
            >
              03 Jul (Pico 601 kW)
            </button>
          </div>

          <button
            type="button"
            onClick={startReplay}
            className="inline-flex items-center gap-1.5 rounded-md bg-zinc-950 px-3 py-1.5 text-xs font-medium text-white transition hover:bg-zinc-800"
          >
            <Play className="h-3.5 w-3.5 fill-current" />
            <span>{playing ? "Simulando..." : "Simular Peak-Guard"}</span>
          </button>

          <button
            type="button"
            onClick={() => setGuardActive((v) => !v)}
            className="inline-flex items-center gap-1 rounded-md border border-zinc-200 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-700 hover:bg-zinc-50"
          >
            <RotateCcw className="h-3 w-3" />
            <span>{guardActive ? "Ocultar Corte" : "Mostrar Corte"}</span>
          </button>
        </div>
      </div>

      <div className="h-[310px] w-full">
        <ResponsiveContainer width="100%" height="100%">
          <AreaChart data={visibleSeries} margin={{ top: 12, right: 16, left: 0, bottom: 0 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="#e4e4e7" vertical={false} />
            <XAxis dataKey="hhmm" stroke="#71717a" fontSize={11} tickLine={false} />
            <YAxis
              stroke="#71717a"
              fontSize={11}
              domain={[300, 580]}
              unit=" kW"
              tickLine={false}
              axisLine={false}
            />
            <Tooltip
              contentStyle={{
                backgroundColor: "#ffffff",
                borderColor: "#e4e4e7",
                borderRadius: "8px",
                fontSize: "12px",
                color: "#09090b",
              }}
            />
            <Legend wrapperStyle={{ fontSize: "12px" }} />
            <ReferenceLine
              y={data.cap_kw}
              stroke="#18181b"
              strokeDasharray="4 4"
              label={{
                value: `Límite Peak-Guard ${data.cap_kw} kW`,
                position: "insideTopLeft",
                fill: "#18181b",
                fontSize: 11,
                fontWeight: 600,
              }}
            />
            <Area
              type="monotone"
              dataKey="sum3_kw"
              name="Demanda Real Sin Control (kW)"
              stroke="#e11d48"
              fill="#e11d48"
              fillOpacity={0.14}
              strokeWidth={2}
              isAnimationActive={false}
            />
            {guardActive && (
              <Area
                type="monotone"
                dataKey="peak_guard_kw"
                name="Con Piloto Automático Peak-Guard (kW)"
                stroke="#0052cc"
                fill="#0052cc"
                fillOpacity={0.18}
                strokeWidth={2.5}
                isAnimationActive={false}
              />
            )}
          </AreaChart>
        </ResponsiveContainer>
      </div>

      <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 xl:grid-cols-4">
        {data.timeline.map((step, i) => (
          <div
            key={i}
            className="rounded-lg border border-zinc-200 bg-zinc-50/70 px-3 py-2.5 text-xs"
          >
            <div className="flex items-center gap-1.5 font-semibold text-zinc-950">
              {i === 3 ? (
                <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
              ) : (
                <Zap className="h-3.5 w-3.5 text-[#0052CC]" />
              )}
              <span>
                {step.time} · {step.stage}
              </span>
            </div>
            <p className="mt-1 text-[11px] leading-relaxed text-zinc-600">{step.detail}</p>
          </div>
        ))}
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-zinc-200 bg-zinc-50 px-4 py-3 text-xs">
        <div className="flex items-center gap-2 text-zinc-800">
          <ShieldAlert className="h-4 w-4 text-[#0052CC]" />
          <span>
            <strong className="font-semibold text-zinc-950">Recorte simulado en 15 min:</strong> -
            {data.kw_shaved} kW ({data.peak_real_kw} → {data.peak_guarded_kw} kW) ={" "}
            <strong className="font-semibold text-[#0052CC] tabular-nums">
              {formatPEN(data.savings_pen)} salvados
            </strong>{" "}
            <span className="text-zinc-500">(a {formatPEN(data.kw_hp_pen)}/kW-mes).</span>
          </span>
        </div>
        <button
          type="button"
          onClick={() => onTriggerWorkOrder("PICO_HP_20260725_1830")}
          className="rounded-md bg-zinc-950 px-3 py-1.5 text-xs font-medium text-white transition hover:bg-zinc-800"
        >
          Despachar Bloqueo Chiller →
        </button>
      </div>
    </section>
  );
}
