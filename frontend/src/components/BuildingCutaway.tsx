import { useId } from "react";

type Level = {
  id: string;
  label: string;
  metric: string;
  accessibleMetric?: string;
  weight?: number;
};

export function BuildingCutaway({ levels, selected, onSelect, label, controls }: {
  levels: Level[];
  selected?: string;
  onSelect: (id: string) => void;
  label: string;
  controls?: string;
}) {
  const grid = useId();
  const max = Math.max(1, ...levels.map(level => level.weight ?? 0));
  return <svg viewBox={`0 0 440 ${36 + 58 * levels.length}`} className="floor-section" role="group" aria-label={label}>
    <defs>
      <pattern id={grid} width="20" height="20" patternUnits="userSpaceOnUse">
        <path d="M20 0H0V20" fill="none" stroke="#c5d5ca" strokeWidth=".55"/>
      </pattern>
    </defs>
    <rect width="100%" height="100%" fill={`url(#${grid})`}/>
    {levels.map((level, index) => {
      const active = level.id === selected;
      const shade = level.weight === undefined ? 83 : 95 - 35 * level.weight / max;
      const title = `${level.label} · ${level.accessibleMetric ?? level.metric}`;
      return <g key={level.id} role="button" tabIndex={0} aria-pressed={active} aria-controls={controls}
        aria-label={title} className={active ? "floor selected" : "floor"} transform={`translate(0 ${41 + 58 * index})`}
        onClick={() => onSelect(level.id)} onKeyDown={event => {
          if (event.key === "Enter" || event.key === " ") {
            event.preventDefault();
            onSelect(level.id);
          }
        }}>
        <title>{title}</title>
        <rect className="floor-hit-area" x="14" y="-23" width="412" height="57" rx="5" fill="transparent"/>
        <g stroke={active ? "#145b46" : "#658579"} strokeWidth={active ? 1.6 : 1} strokeLinejoin="round">
          <path d="M31 0 L76 -21 H273 L226 0 Z" fill="#f1f5ed"/>
          <path d="M226 0 L273 -21 V8 L226 30 Z" fill={`hsl(151 21% ${shade - 8}%)`}/>
          <path d="M31 0 H226 V30 H31 Z" fill={`hsl(150 32% ${shade}%)`}/>
          {[50, 79, 108, 137, 166, 195].map(x => <path key={x} d={`M${x} 2 V27 M${x + 3} 2 V27`} fill="none" opacity=".65"/>)}
          <path d="M31 26 H226 L273 5 V10 L226 32 H31Z" fill="#ebf0e8"/>
        </g>
        <path d="M276 -6 H294" stroke={active ? "#145b46" : "#81988c"}/>
        {active && <circle cx="292" cy="-6" r="3.5" fill="#145b46"/>}
        <text x="303" y="-3" fontSize="16" fontWeight={active ? 700 : 600} fill="#203b30">{level.label}</text>
        <text x="303" y="18" fontSize="13" fill="#3e594b">{level.metric}</text>
      </g>;
    })}
  </svg>;
}
