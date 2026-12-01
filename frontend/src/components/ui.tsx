import type { ReactNode } from "react";
import {
  Brain, Calculator, CheckCircle2, Database, Eye, FileInput, Gauge, Globe, Mic, Scale, ShieldCheck, Sparkles,
} from "lucide-react";
import type { NodeKind } from "../types";

export function Card({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <div className={`card ${className}`}>{children}</div>;
}

export function SectionTitle({ children, right }: { children: ReactNode; right?: ReactNode }) {
  return (
    <div className="flex items-center justify-between mb-3">
      <h3 className="text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-400">{children}</h3>
      {right}
    </div>
  );
}

export function Stat({ label, value, sub, accent = "text-slate-100" }: {
  label: string; value: ReactNode; sub?: ReactNode; accent?: string;
}) {
  return (
    <div className="card px-4 py-3 min-w-0">
      <div className="text-[11px] uppercase tracking-wider text-slate-400 truncate">{label}</div>
      <div className={`text-xl font-semibold mt-0.5 tabular-nums ${accent}`}>{value}</div>
      {sub && <div className="text-xs text-slate-500 mt-0.5 truncate">{sub}</div>}
    </div>
  );
}

export function Badge({ children, tone = "slate" }: { children: ReactNode; tone?: keyof typeof TONES }) {
  return (
    <span className={`inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-[11px] font-medium ring-1 ring-inset ${TONES[tone]}`}>
      {children}
    </span>
  );
}

export const TONES = {
  slate: "bg-slate-800/60 text-slate-300 ring-slate-700",
  cyan: "bg-cyan-500/10 text-cyan-300 ring-cyan-500/30",
  violet: "bg-violet-500/10 text-violet-300 ring-violet-500/30",
  emerald: "bg-emerald-500/10 text-emerald-300 ring-emerald-500/30",
  amber: "bg-amber-500/10 text-amber-300 ring-amber-500/30",
  rose: "bg-rose-500/10 text-rose-300 ring-rose-500/30",
  sky: "bg-sky-500/10 text-sky-300 ring-sky-500/30",
};

export const KIND_STYLE: Record<NodeKind, { color: string; icon: any; tone: keyof typeof TONES }> = {
  input: { color: "#94a3b8", icon: FileInput, tone: "slate" },
  asr: { color: "#f472b6", icon: Mic, tone: "rose" },
  estimator: { color: "#22d3ee", icon: Gauge, tone: "cyan" },
  tool: { color: "#fbbf24", icon: Calculator, tone: "amber" },
  retrieval: { color: "#38bdf8", icon: Database, tone: "sky" },
  vision: { color: "#f472b6", icon: Eye, tone: "rose" },
  generate: { color: "#a78bfa", icon: Brain, tone: "violet" },
  judge: { color: "#34d399", icon: Scale, tone: "emerald" },
  verify: { color: "#34d399", icon: ShieldCheck, tone: "emerald" },
  check: { color: "#34d399", icon: CheckCircle2, tone: "emerald" },
  output: { color: "#e2e8f0", icon: Sparkles, tone: "slate" },
};

export function kindIcon(kind: NodeKind, id?: string) {
  if (kind === "retrieval" && id === "web_search") return Globe;
  return KIND_STYLE[kind]?.icon ?? Brain;
}

export const LEVEL_TONE: Record<number, keyof typeof TONES> = { [-1]: "amber", 0: "emerald", 1: "sky", 2: "violet" };
export const LEVEL_SHORT: Record<number, string> = { [-1]: "Tool", 0: "L0", 1: "L1", 2: "L2" };
// CSS variables so level colours keep contrast in both themes (see index.css)
export const LEVEL_COLOR: Record<number, string> = { [-1]: "var(--lvl-tool)", 0: "var(--lvl-0)", 1: "var(--lvl-1)", 2: "var(--lvl-2)" };

export const fmtMs = (ms?: number | null) =>
  ms == null ? "—" : ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(2)} s`;

export const fmtCost = (c?: number | null) => {
  if (c == null) return "—";
  if (c === 0) return "$0";
  if (c < 0.0001) return `$${(c * 1e6).toFixed(1)}µ`;
  return `$${c.toFixed(c < 0.01 ? 5 : 4)}`;
};

export const fmtPct = (v?: number | null, d = 0) => (v == null ? "—" : `${(v * 100).toFixed(d)}%`);

export const STOP_LABEL: Record<string, string> = {
  confident: "Confident — stopped early",
  max_level: "Reached max level",
  budget_cost: "Cost budget exhausted",
  budget_latency: "Latency budget exhausted",
  fixed_pipeline: "Fixed pipeline (no adaptivity)",
  exact_tool: "Exact tool answer",
};

export function ConfidenceBar({ value, threshold }: { value: number | null; threshold?: number }) {
  const v = value ?? 0;
  const color = threshold == null ? "#a78bfa" : v >= threshold ? "#34d399" : "#fbbf24";
  return (
    <div className="relative h-2 rounded-full bg-slate-800 overflow-visible">
      <div className="h-2 rounded-full transition-all duration-500" style={{ width: `${v * 100}%`, background: color }} />
      {threshold != null && (
        <div className="absolute -top-1 h-4 w-0.5 bg-slate-200/80" style={{ left: `${threshold * 100}%` }} title={`threshold ${threshold}`} />
      )}
    </div>
  );
}
