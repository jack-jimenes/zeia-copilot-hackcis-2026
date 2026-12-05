import { ChevronRight } from "lucide-react";
import { formatInfrastructureSpend } from "@/lib/infrastructure";

type ElevationLevel = {
  id: string;
  name: string;
  order: number;
  reserves: number;
  spend?: number | null;
};

type StoreyKind = "roof" | "upper" | "basement" | "unassigned";

function Storey({ kind, ground }: { kind: Exclude<StoreyKind, "unassigned">; ground: boolean }) {
  return <svg className="cad-elevation-drawing" viewBox="0 0 112 64" preserveAspectRatio="none" aria-hidden="true">
    {kind === "roof" ? <>
      <path className="cad-elevation-shell" d="M14 64V46h8V21h64v25h12v18Z"/>
      <path className="cad-elevation-slab" d="M9 57h94v7H9ZM18 17h72v7H18Z"/>
      <path className="cad-elevation-detail" d="M28 26v14h52V26M26 45h56"/>
    </> : <>
      <path className="cad-elevation-shell" d="M14 0h84v64H14Z"/>
      {kind === "basement" ? <>
        <path className="cad-elevation-detail" d="M0 14 14 0M0 30l14-14M0 46l14-14M0 62l14-14m84-34 14-14M98 30l14-14M98 46l14-14M98 62l14-14"/>
        <path className="cad-elevation-window" d="M24 44V20h26v24Zm36 0V20h28v24Z"/>
        <path className="cad-elevation-detail" d="M26 38h22m14 0h24"/>
      </> : <>
        <path className="cad-elevation-window" d="M24 14h37v32H24Z"/>
        <path className="cad-elevation-detail" d="M43 14v32M24 28h37m10 18h6v-7h5v-7h5v-7h5"/>
      </>}
      <path className="cad-elevation-slab" d="M11 57h90v7H11Z"/>
    </>}
    {ground && <path className="cad-elevation-grade" d="M0 2h112"/>}
  </svg>;
}

export function FloorElevation({ levels, selected, onSelect, labelledBy, controls, missingCostLabel }: {
  levels: ElevationLevel[];
  selected: string;
  onSelect: (id: string) => void;
  labelledBy: string;
  controls: string;
  missingCostLabel: string;
}) {
  const ordered = [...levels].sort((a, b) =>
    Number(a.id === "sin-piso") - Number(b.id === "sin-piso") || b.order - a.order);

  return <ul className="cad-floor-elevation" aria-labelledby={labelledBy}>
    {ordered.map((level, index) => {
      const kind: StoreyKind = level.id === "sin-piso" ? "unassigned"
        : level.order < 0 || /^sótano\b/i.test(level.name) ? "basement"
          : /^azotea\b/i.test(level.name) ? "roof" : "upper";
      const floorName = kind === "basement" && /^sótano$/i.test(level.name) ? "Sótano 1" : level.name;
      const ground = kind === "basement" && !(ordered[index - 1]?.order < 0 || /^sótano\b/i.test(ordered[index - 1]?.name ?? ""));
      return <li key={level.id} data-storey={kind}>
        <button type="button" aria-pressed={level.id === selected} aria-controls={controls}
          onClick={() => onSelect(level.id)}>
          <span className="cad-elevation-column" aria-hidden="true">{kind !== "unassigned" && <Storey kind={kind} ground={ground}/>}</span>
          <strong className="cad-floor-name">{floorName}</strong>
          <span className="cad-floor-amount" data-missing={level.spend == null}>
            {level.spend == null ? missingCostLabel : `${formatInfrastructureSpend(level.spend)}/mes`}
          </span>
          <span className="cad-floor-reserve" data-available={level.reserves > 0}>{level.reserves} en reserva</span>
          <ChevronRight className="cad-floor-arrow" size={16} aria-hidden="true"/>
        </button>
      </li>;
    })}
  </ul>;
}
