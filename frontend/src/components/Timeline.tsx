import type { NodeRec } from "../types";
import { KIND_STYLE, fmtMs } from "./ui";

export default function Timeline({ nodes, total }: { nodes: NodeRec[]; total: number }) {
  const span = Math.max(total, ...nodes.map((n) => n.end ?? n.start), 1);
  const rows = nodes.filter((n) => n.kind !== "input" && n.kind !== "output");
  if (!rows.length) return null;
  return (
    <div className="space-y-1">
      {rows.map((n) => {
        const end = n.end ?? span;
        const left = (n.start / span) * 100;
        const width = Math.max(((end - n.start) / span) * 100, 0.6);
        const color = KIND_STYLE[n.kind]?.color ?? "#a78bfa";
        return (
          <div key={n.id} className="flex items-center gap-2 text-[11px]">
            <div className="w-24 sm:w-36 shrink-0 truncate text-slate-400" title={n.label}>{n.label}</div>
            <div className="relative flex-1 h-4 rounded bg-slate-800/50">
              <div
                className={`absolute top-0 h-4 rounded ${n.status === "running" ? "animate-pulse" : ""}`}
                style={{ left: `${left}%`, width: `${width}%`, background: `${color}cc` }}
              />
            </div>
            <div className="w-16 shrink-0 text-right font-mono text-slate-400">
              {n.end != null ? fmtMs(n.end - n.start) : "…"}
            </div>
          </div>
        );
      })}
      <div className="flex justify-between pl-26 sm:pl-38 pr-18 text-[10px] font-mono text-slate-600">
        <span>0</span>
        <span>{fmtMs(span / 2)}</span>
        <span>{fmtMs(span)}</span>
      </div>
    </div>
  );
}
