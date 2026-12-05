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
  return <span className="cad-storey-shape"><svg className="cad-elevation-drawing" viewBox="0 0 112 56" aria-hidden="true">
    {ground && <path className="cad-elevation-grade" d="M3 8h106"/>}
    <path className="cad-elevation-top" d="M12 22 36 10h67L79 22Z"/>
    <path className="cad-elevation-side" d="M79 22 103 10v31L79 53Z"/>
    <path className="cad-elevation-shell" d="M12 22h67v31H12Z"/>
    {kind === "roof" ? <>
      <path className="cad-elevation-side" d="M68 13 81 6v14l-13 7Z"/>
      <path className="cad-elevation-top" d="M35 13 48 6h33l-13 7Z"/>
      <path className="cad-elevation-shell" d="M35 13h33v14H35Z"/>
      <path className="cad-elevation-detail" d="M29 34h34m-34 7h44"/>
    </> : <>
      <path className="cad-elevation-window" d="M21 30h14v13H21Zm20 0h14v13H41Zm20 0h10v13H61Z"/>
      {kind === "basement"
        ? <path className="cad-elevation-detail" d="m84 39 14-7m-14 14 14-7"/>
        : <path className="cad-elevation-window" d="m85 28 11-5v12l-11 5Z"/>}
    </>}
    <path className="cad-elevation-slab" d="M12 48h67v5H12Zm67 0 24-12v5L79 53Z"/>
  </svg></span>;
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
  const highestSpend = Math.max(0, ...ordered.map(level => level.spend ?? 0));

  return <ul className="cad-floor-elevation" aria-labelledby={labelledBy}>
    {ordered.map((level, index) => {
      const kind: StoreyKind = level.id === "sin-piso" ? "unassigned"
        : level.order < 0 || /^sótano\b/i.test(level.name) ? "basement"
          : /^azotea\b/i.test(level.name) ? "roof" : "upper";
      const floorName = kind === "basement" && /^sótano$/i.test(level.name) ? "Sótano 1" : level.name;
      const ground = kind === "basement" && !(ordered[index - 1]?.order < 0 || /^sótano\b/i.test(ordered[index - 1]?.name ?? ""));
      const spendShare = highestSpend > 0 && level.spend != null ? Math.max(0, level.spend) / highestSpend : 0;
      return <li key={level.id} data-storey={kind}>
        <button type="button" aria-pressed={level.id === selected} aria-controls={controls}
          onClick={() => onSelect(level.id)}>
          <span className="cad-elevation-column" aria-hidden="true">{kind !== "unassigned" && <Storey kind={kind} ground={ground}/>}</span>
          <strong className="cad-floor-name">{floorName}</strong>
          <span className="cad-floor-amount" data-missing={level.spend == null}>
            {level.spend == null ? missingCostLabel : `${formatInfrastructureSpend(level.spend)}/mes`}
            {level.spend != null && highestSpend > 0 && <span className="cad-floor-spend-track" aria-hidden="true">
              <span style={{ width: `${spendShare * 100}%` }}/>
            </span>}
          </span>
          <span className="cad-floor-reserve" data-available={level.reserves > 0}>{level.reserves} en reserva</span>
          <ChevronRight className="cad-floor-arrow" size={16} aria-hidden="true"/>
        </button>
      </li>;
    })}
  </ul>;
}
