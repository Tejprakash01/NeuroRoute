// Chart tokens (validated categorical palette for the dark surface; see dataviz validator run).
export const STRATEGY_COLOR: Record<string, string> = {
  adaptive: "#338ced",
  adaptive_warm: "#8a63d2",  // learned 2nd pass: own hue so it never shares a colour with the cold pass (validated dark+light)
  fixed_small: "#e76624",
  fixed_large: "#00a888",
  fixed_full: "#d28e05",
};
export const STRATEGY_LABEL: Record<string, string> = {
  adaptive: "NeuroRoute",
  adaptive_warm: "NeuroRoute (warm)",
  fixed_small: "Fixed small",
  fixed_large: "Fixed large",
  fixed_full: "Fixed full pipeline",
};
// ordinal blue ramp for L0 → L2 (dark-mode safe steps)
export const LEVEL_RAMP: Record<number, string> = { [-1]: "#9dc8f7", 0: "#6aabf1", 1: "#257de0", 2: "#1757ac" };

export const AXIS = { stroke: "#334155", tick: { fill: "#94a3b8", fontSize: 11 } };
export const GRID = { stroke: "#1e293b", strokeDasharray: "0" };

export function TooltipBox({ active, payload, label, fmt }: any) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-lg bg-slate-900/95 border border-slate-700 px-3 py-2 text-xs shadow-xl">
      {label != null && <div className="text-slate-300 font-medium mb-1">{label}</div>}
      {payload.map((p: any, i: number) => (
        <div key={i} className="flex items-center gap-2 text-slate-300">
          <span className="inline-block w-2 h-2 rounded-sm" style={{ background: p.color || p.payload?.fill }} />
          <span className="text-slate-400">{p.name}</span>
          <span className="ml-auto font-mono text-slate-100">{fmt ? fmt(p.value, p.name) : p.value}</span>
        </div>
      ))}
    </div>
  );
}

export function Legend({ items }: { items: { label: string; color: string }[] }) {
  return (
    <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-400">
      {items.map((i) => (
        <span key={i.label} className="inline-flex items-center gap-1.5">
          <span className="w-2.5 h-2.5 rounded-sm" style={{ background: i.color }} /> {i.label}
        </span>
      ))}
    </div>
  );
}
