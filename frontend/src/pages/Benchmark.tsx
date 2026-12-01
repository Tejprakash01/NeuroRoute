import { useEffect, useState } from "react";
import {
  Bar, BarChart, CartesianGrid, Cell, LabelList, ResponsiveContainer, Scatter, ScatterChart, Tooltip, XAxis, YAxis, ZAxis,
} from "recharts";
import { getJSON } from "../api";
import { AXIS, GRID, LEVEL_RAMP, Legend, STRATEGY_COLOR, STRATEGY_LABEL, TooltipBox } from "../components/chart";
import { Card, LEVEL_SHORT, SectionTitle, Stat, fmtCost, fmtMs, fmtPct } from "../components/ui";

interface StratRow {
  strategy: string; label: string; n: number; accuracy: number; avg_cost: number; cost_per_1k: number;
  avg_latency_ms: number; p95_latency_ms: number; avg_tokens: number; escalation_rate: number;
  level_mix: Record<string, number>;
}
interface Summary {
  available: boolean; generated_at?: string; n_items?: number; mode?: string; strategies: StratRow[];
  by_category: Record<string, any>[]; headline?: { vs: string; accuracy: number; baseline_accuracy: number; cost_reduction: number; latency_reduction: number };
  calibration?: { bin: string; avg_conf: number; accuracy: number; n: number }[]; ece?: number; notes?: string[];
}

export default function Benchmark() {
  const [s, setS] = useState<Summary | null>(null);
  useEffect(() => { getJSON<Summary>("/api/benchmark").then(setS).catch(() => setS({ available: false } as any)); }, []);

  if (!s) return <div className="text-slate-500 text-sm">Loading…</div>;
  if (!s.available) {
    return (
      <Card className="p-8 text-sm text-slate-400">
        No benchmark results yet. Run <code className="font-mono text-slate-200">python -m eval.run</code> in <code className="font-mono">backend/</code> to evaluate NeuroRoute against the fixed pipelines.
      </Card>
    );
  }
  const strategies = s.strategies;
  const keys = strategies.map((r) => r.strategy);
  const h = s.headline;
  const pts = strategies.map((r) => ({ ...r, x: r.cost_per_1k, y: r.accuracy * 100 }));

  return (
    <div className="space-y-4">
      <div>
        <h2 className="text-lg font-semibold">Benchmark: adaptive routing vs fixed pipelines</h2>
        <p className="text-xs text-slate-400 mt-1">
          {s.n_items} labelled questions across {s.by_category.length} categories · mode “{s.mode}” · generated {s.generated_at?.slice(0, 16).replace("T", " ")} UTC.
          Cost is shadow cost: real token counts × each model's published paid price.
        </p>
      </div>

      {h && (
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-2">
          <Stat label="NeuroRoute accuracy" value={fmtPct(h.accuracy, 1)} sub={`${STRATEGY_LABEL[h.vs]}: ${fmtPct(h.baseline_accuracy, 1)}`} accent="text-sky-300" />
          <Stat label={`Cost vs ${STRATEGY_LABEL[h.vs]}`} value={`−${fmtPct(h.cost_reduction)}`} accent="text-emerald-300" />
          <Stat label={`Latency vs ${STRATEGY_LABEL[h.vs]}`} value={`−${fmtPct(h.latency_reduction)}`} accent="text-emerald-300" />
          <Stat label="Confidence calibration (ECE)" value={s.ece != null ? s.ece.toFixed(3) : "—"} sub="lower is better" />
        </div>
      )}

      <div className="grid lg:grid-cols-2 gap-4">
        <Card className="p-4">
          <SectionTitle>Accuracy vs cost per 1k requests</SectionTitle>
          <ResponsiveContainer width="100%" height={280}>
            <ScatterChart margin={{ top: 20, right: 40, bottom: 10, left: 0 }}>
              <CartesianGrid {...GRID} />
              <XAxis type="number" dataKey="x" name="cost / 1k" {...AXIS} tickFormatter={(v) => `$${v.toFixed(2)}`} />
              <YAxis type="number" dataKey="y" name="accuracy" domain={[0, 100]} {...AXIS} tickFormatter={(v) => `${v}%`} />
              <ZAxis range={[160, 160]} />
              <Tooltip cursor={false} content={({ active, payload }: any) => active && payload?.length ? (
                <TooltipBox active label={payload[0].payload.label} payload={[
                  { name: "accuracy", value: fmtPct(payload[0].payload.accuracy, 1), color: STRATEGY_COLOR[payload[0].payload.strategy] },
                  { name: "cost / 1k", value: fmtCost(payload[0].payload.cost_per_1k) },
                  { name: "avg latency", value: fmtMs(payload[0].payload.avg_latency_ms) },
                ]} />) : null} />
              <Scatter data={pts}>
                {pts.map((p) => <Cell key={p.strategy} fill={STRATEGY_COLOR[p.strategy]} stroke="var(--card-solid)" strokeWidth={2} />)}
                <LabelList dataKey="label" position="top" offset={10} style={{ fill: "var(--chart-label)", fontSize: 11 }} />
              </Scatter>
            </ScatterChart>
          </ResponsiveContainer>
          <p className="text-[11px] text-slate-500">Up and to the left is better.</p>
        </Card>

        <Card className="p-4">
          <SectionTitle>Average latency per request</SectionTitle>
          <ResponsiveContainer width="100%" height={280}>
            <BarChart data={strategies} layout="vertical" margin={{ left: 20, right: 50 }} barCategoryGap="30%">
              <CartesianGrid horizontal={false} {...GRID} />
              <XAxis type="number" {...AXIS} tickFormatter={(v) => fmtMs(v)} />
              <YAxis type="category" dataKey="label" width={130} {...AXIS} tickLine={false} />
              <Tooltip cursor={{ fill: "rgba(148,163,184,0.06)" }} content={<TooltipBox fmt={(v: number) => fmtMs(v)} />} />
              <Bar dataKey="avg_latency_ms" name="avg latency" radius={[0, 4, 4, 0]}>
                {strategies.map((r) => <Cell key={r.strategy} fill={STRATEGY_COLOR[r.strategy]} />)}
                <LabelList dataKey="avg_latency_ms" position="right" formatter={(v: number) => fmtMs(v)} style={{ fill: "var(--chart-label)", fontSize: 11 }} />
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </Card>
      </div>

      <Card className="p-4">
        <SectionTitle right={<Legend items={keys.map((k) => ({ label: STRATEGY_LABEL[k] ?? k, color: STRATEGY_COLOR[k] }))} />}>Accuracy by category</SectionTitle>
        <ResponsiveContainer width="100%" height={260}>
          <BarChart data={s.by_category} barCategoryGap="22%" barGap={2}>
            <CartesianGrid vertical={false} {...GRID} />
            <XAxis dataKey="category" {...AXIS} tickLine={false} />
            <YAxis domain={[0, 1]} {...AXIS} tickLine={false} axisLine={false} tickFormatter={(v) => `${Math.round(v * 100)}%`} />
            <Tooltip cursor={{ fill: "rgba(148,163,184,0.06)" }} content={<TooltipBox fmt={(v: number) => fmtPct(v)} />} />
            {keys.map((k) => <Bar key={k} dataKey={k} name={STRATEGY_LABEL[k] ?? k} fill={STRATEGY_COLOR[k]} radius={[4, 4, 0, 0]} />)}
          </BarChart>
        </ResponsiveContainer>
      </Card>

      <div className="grid lg:grid-cols-3 gap-4">
        <Card className="p-4 lg:col-span-2">
          <SectionTitle>Full results</SectionTitle>
          <div className="overflow-x-auto">
            <table className="w-full text-sm min-w-[640px]">
              <thead className="text-[11px] uppercase tracking-wider text-slate-500 text-left">
                <tr><th className="py-1.5">Strategy</th><th>Accuracy</th><th>Cost / 1k</th><th>Avg latency</th><th>p95 latency</th><th>Avg tokens</th><th>Escalated</th></tr>
              </thead>
              <tbody className="font-mono text-slate-300">
                {strategies.map((r) => (
                  <tr key={r.strategy} className="border-t border-slate-800">
                    <td className="py-1.5 font-sans"><span className="inline-block w-2.5 h-2.5 rounded-sm mr-2" style={{ background: STRATEGY_COLOR[r.strategy] }} />{r.label}</td>
                    <td>{fmtPct(r.accuracy, 1)}</td><td>{fmtCost(r.cost_per_1k)}</td><td>{fmtMs(r.avg_latency_ms)}</td>
                    <td>{fmtMs(r.p95_latency_ms)}</td><td>{Math.round(r.avg_tokens)}</td>
                    <td>{r.strategy.startsWith("adaptive") ? fmtPct(r.escalation_rate) : "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {strategies.filter((r) => r.strategy.startsWith("adaptive")).map((r) => (
            <div key={r.strategy} className="mt-4">
              <div className="text-xs text-slate-400 mb-1.5">{r.label}: where requests were answered</div>
              <div className="flex h-3 rounded-full overflow-hidden gap-[2px]">
                {Object.entries(r.level_mix).sort(([a], [b]) => +a - +b).map(([lvl, frac]) => (
                  <div key={lvl} title={`${LEVEL_SHORT[+lvl]}: ${fmtPct(frac)}`} style={{ width: `${frac * 100}%`, background: LEVEL_RAMP[+lvl] }} />
                ))}
              </div>
              <div className="flex gap-3 mt-1 text-[11px] text-slate-400">
                {Object.entries(r.level_mix).sort(([a], [b]) => +a - +b).map(([lvl, frac]) => (
                  <span key={lvl}><span className="inline-block w-2 h-2 rounded-sm mr-1" style={{ background: LEVEL_RAMP[+lvl] }} />{+lvl === -1 ? "Exact tool" : LEVEL_SHORT[+lvl]} {fmtPct(frac)}</span>
                ))}
              </div>
            </div>
          ))}
        </Card>

        <Card className="p-4">
          <SectionTitle>Confidence calibration (NeuroRoute)</SectionTitle>
          {s.calibration?.length ? (
            <table className="w-full text-xs">
              <thead className="text-[11px] uppercase tracking-wider text-slate-500 text-left">
                <tr><th className="py-1">Confidence</th><th>n</th><th>Avg conf.</th><th>Accuracy</th></tr>
              </thead>
              <tbody className="font-mono text-slate-300">
                {s.calibration.map((c) => (
                  <tr key={c.bin} className="border-t border-slate-800"><td className="py-1">{c.bin}</td><td>{c.n}</td><td>{fmtPct(c.avg_conf)}</td><td>{fmtPct(c.accuracy)}</td></tr>
                ))}
              </tbody>
            </table>
          ) : <div className="text-sm text-slate-500">—</div>}
          {s.notes?.length ? <ul className="mt-3 text-[11px] text-slate-500 list-disc pl-4 space-y-0.5">{s.notes.map((n, i) => <li key={i}>{n}</li>)}</ul> : null}
        </Card>
      </div>
    </div>
  );
}
