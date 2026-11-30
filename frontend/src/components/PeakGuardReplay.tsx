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
import { ArrowRight, CheckCircle2, Play, RotateCcw, ShieldAlert, Zap } from "lucide-react";
import { fetchPeakGuardReplay, formatPEN } from "@/lib/api";
import type { PeakGuardReplay as PeakGuardReplayData } from "@/lib/types";

interface PeakGuardReplayProps {
  tc: number;
  siteId?: string;
  onNavigateSimulator: () => void;
  compact?: boolean;
}

export function PeakGuardReplay({
  tc,
  siteId = "salaverry",
  onNavigateSimulator,
  compact = false,
}: PeakGuardReplayProps) {
  const [episode, setEpisode] = useState<string>("2026-07-25");
  const [data, setData] = useState<PeakGuardReplayData | null>(null);
  const [error, setError] = useState(false);
  const [stepIdx, setStepIdx] = useState<number>(16);
  const [playing, setPlaying] = useState(false);
  const [guardActive, setGuardActive] = useState(true);

  useEffect(() => {
    let active = true;
    fetchPeakGuardReplay(episode, tc, siteId)
      .then((res) => {
        if (active) {
          setData(res);
          setError(false);
          setStepIdx(res.series.length);
          if (res.episode !== episode) {
            setEpisode(res.episode);
          }
        }
      })
      .catch(() => {
        if (active) {
          setData(null);
          setError(true);
        }
      });
    return () => {
      active = false;
    };
  }, [episode, tc, siteId]);

  useEffect(() => {
    if (!playing || !data) return;
    if (stepIdx >= data.series.length) {
      setPlaying(false);
      return;
    }
    const timer = setTimeout(() => {
      setStepIdx((prev) => prev + 1);
    }, 220);
    return () => clearTimeout(timer);
  }, [playing, stepIdx, data]);

  function startReplay() {
    setGuardActive(true);
    setStepIdx(3);
    setPlaying(true);
  }

  if (!data) {
    return (
      <div className="flex h-[280px] items-center justify-center rounded-lg border border-zinc-200 bg-zinc-50 text-xs text-zinc-500">
        {error ? "No se pudo cargar el registro de demanda." : "Cargando registro operativo cada 15 minutos..."}
      </div>
    );
  }

  const visibleSeries = data.series.slice(0, stepIdx);

  return (
    <div className="space-y-3.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex rounded-md border border-zinc-200 bg-zinc-50 p-0.5 text-[11px]">
            {(data.available_episodes || []).map((ep) => (
              <button
                key={ep.id}
                type="button"
                onClick={() => setEpisode(ep.id)}
                className={`rounded px-2 py-1 font-medium transition ${
                  episode === ep.id
                    ? "bg-white text-zinc-950 shadow-2xs"
                    : "text-zinc-500 hover:text-zinc-950"
                }`}
              >
                {ep.id === "2026-07-25"
                  ? "25 Julio"
                  : ep.id === "2026-07-03"
                    ? "03 Julio"
                    : "15 Setiembre"}
              </button>
            ))}
          </div>
          <span className="rounded border border-zinc-200 bg-zinc-50 px-2 py-0.5 text-[10px] font-medium text-zinc-600">
            Control cada 15 min
          </span>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={startReplay}
            className="inline-flex items-center gap-1.5 rounded-md bg-zinc-950 px-3 py-1.5 text-xs font-medium text-white transition hover:bg-zinc-800"
          >
            <Play className="h-3 w-3 fill-current" />
            <span>{playing ? "Simulando..." : "Simular Control"}</span>
          </button>

          <button
            type="button"
            onClick={() => setGuardActive((v) => !v)}
            className="inline-flex items-center gap-1 rounded-md border border-zinc-200 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-700 hover:bg-zinc-50"
          >
            <RotateCcw className="h-3 w-3" />
            <span>{guardActive ? "Ocultar Ahorro" : "Mostrar Ahorro"}</span>
          </button>
        </div>
      </div>

      <div className={compact ? "h-[225px] w-full" : "h-[280px] w-full"}>
        <ResponsiveContainer width="100%" height="100%">
          <AreaChart data={visibleSeries} margin={{ top: 10, right: 12, left: 0, bottom: 0 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="#e4e4e7" vertical={false} />
            <XAxis dataKey="hhmm" stroke="#71717a" fontSize={11} tickLine={false} />
            <YAxis
              stroke="#71717a"
              fontSize={11}
              domain={["auto", "auto"]}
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
            <Legend wrapperStyle={{ fontSize: "11px" }} />
            <ReferenceLine
              y={data.cap_kw}
              stroke="#18181b"
              strokeDasharray="4 4"
              label={{
                value: `Meta eficiente ${data.cap_kw} kW`,
                position: "insideTopLeft",
                fill: "#18181b",
                fontSize: 10,
                fontWeight: 600,
              }}
            />
            <Area
              type="monotone"
              dataKey="sum3_kw"
              name="Demanda real sin regulación (kW)"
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
                name="Con regulación preventiva Zeia (kW)"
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

      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 xl:grid-cols-4">
        {data.timeline.map((step, i) => (
          <div
            key={i}
            className="rounded-lg border border-zinc-200 bg-zinc-50/70 px-3 py-2 text-[11px]"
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
            <p className="mt-0.5 leading-snug text-zinc-600">{step.detail}</p>
          </div>
        ))}
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-zinc-200 bg-zinc-50 px-3.5 py-2.5 text-xs">
        <div className="flex items-center gap-2 text-zinc-800">
          <ShieldAlert className="h-4 w-4 shrink-0 text-[#0052CC]" />
          <span>
            <strong>Recorte en bloque crítico de 15 min:</strong> -{data.kw_shaved} kW (
            {data.peak_real_kw} → {data.peak_guarded_kw} kW) ={" "}
            <strong className="text-[#0052CC] tabular-nums">
              {formatPEN(data.savings_pen)} de ahorro estimado
            </strong>
            .
          </span>
        </div>
        <button
          type="button"
          onClick={onNavigateSimulator}
          className="inline-flex items-center gap-1 rounded-md bg-zinc-950 px-2.5 py-1.5 text-[11px] font-medium text-white transition hover:bg-zinc-800"
        >
          <span>Proyectar en Simulador</span>
          <ArrowRight className="h-3 w-3" />
        </button>
      </div>
    </div>
  );
}
