import { useEffect, useState } from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { RefreshCw, RotateCcw } from "lucide-react";
import { getJSON, postJSON } from "../api";
import { AXIS, GRID, LEVEL_RAMP, Legend, STRATEGY_COLOR, STRATEGY_LABEL, TooltipBox } from "../components/chart";
import { Badge, Card, LEVEL_SHORT, LEVEL_TONE, STOP_LABEL, SectionTitle, Stat, fmtCost, fmtMs, fmtPct } from "../components/ui";

interface Metrics {
  by_strategy: { strategy: string; n: number; latency: number; cost: number; confidence: number | null; tokens: number; levels: number }[];
  by_level: { level: number; n: number; latency: number; cost: number }[];
  by_category: { category: string; n: number; latency: number; cost: number; avg_level: number; levels: number }[];
  stops: { stop_reason: string; n: number }[];
  escalation_rate: number;
  recent: any[];
}
interface Opt {
  categories: { category: string; label: string; preferred_start: number; levels: { level: number; observations: number; p_sufficient: number }[] }[];
  levels: { level: number; cost_ema: number; latency_ema: number }[];
  target: number;
}

/** Reset is admin-only on the public deployment: ask for the token once per tab if the server wants it. */
async function resetPolicy() {
  if (!confirm("Forget live learning and restore the benchmark-learned policy?")) return;
  const send = () => postJSON("/api/optimizer/reset", {}, { "X-Admin-Token": sessionStorage.getItem("nr-admin") ?? "" });
  try {
    await send();
  } catch (e) {
    if ((e as Error & { status?: number }).status !== 401) return alert((e as Error).message);
    const t = prompt("Admin token (set as ADMIN_TOKEN on the server):");
    if (!t) return;
    sessionStorage.setItem("nr-admin", t);
    await send().catch((e2: Error) => {
      sessionStorage.removeItem("nr-admin");
      alert(e2.message);
    });
  }
}

export default function Dashboard() {
  const [source, setSource] = useState<"ui" | "all">("all");
  const [m, setM] = useState<Metrics | null>(null);
  const [opt, setOpt] = useState<Opt | null>(null);
  const [page, setPage] = useState(0);
  const load = () => {
    getJSON<Metrics>(`/api/metrics?source=${source}`).then(setM).catch(() => {});
    getJSON<Opt>("/api/optimizer").then(setOpt).catch(() => {});
  };
  useEffect(load, [source]);

  const adaptive = m?.by_strategy.find((s) => s.strategy === "adaptive");
  const total = m?.by_strategy.reduce((a, s) => a + s.n, 0) ?? 0;
  const levelTotal = m?.by_level.reduce((a, l) => a + l.n, 0) ?? 0;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-lg font-semibold">Live routing dashboard</h2>
        <div className="ml-auto flex items-center gap-2">
          <select value={source} onChange={(e) => { setSource(e.target.value as any); setPage(0); }} className="text-xs bg-slate-900 ring-1 ring-slate-800 rounded-lg px-2 py-1.5">
            <option value="all">All traffic (UI + benchmark)</option>
            <option value="ui">Playground only</option>
          </select>
          <button onClick={load} className="inline-flex items-center gap-1.5 text-xs px-2.5 py-1.5 rounded-lg ring-1 ring-slate-800 hover:bg-slate-800"><RefreshCw size={13} /> Refresh</button>
        </div>
      </div>

      <div className="grid grid-cols-2 lg:grid-cols-5 gap-2">
        <Stat label="Requests served" value={total.toLocaleString()} />
        <Stat label="Adaptive avg latency" value={fmtMs(adaptive?.latency)} />
        <Stat label="Adaptive avg cost" value={fmtCost(adaptive?.cost)} />
        <Stat label="Escalation rate" value={fmtPct(m?.escalation_rate)} sub="adaptive runs needing >1 level" />
        <Stat label="Avg levels / request" value={adaptive ? adaptive.levels.toFixed(2) : "—"} />
      </div>

      <div className="grid lg:grid-cols-3 gap-4">
        <Card className="p-4">
          <SectionTitle>Where requests finished (adaptive)</SectionTitle>
          {m && levelTotal > 0 ? (
            <div className="space-y-2.5">
              {[...m.by_level].sort((a, b) => a.level - b.level).map((l) => (
                <div key={l.level}>
                  <div className="flex justify-between text-xs mb-1">
                    <Badge tone={LEVEL_TONE[l.level]}>{l.level === -1 ? "Exact tool" : LEVEL_SHORT[l.level]}</Badge>
                    <span className="font-mono text-slate-300">{l.n} · {fmtPct(l.n / levelTotal)} · {fmtMs(l.latency)} · {fmtCost(l.cost)}</span>
                  </div>
                  <div className="h-2 rounded-full bg-slate-800">
                    <div className="h-2 rounded-full" style={{ width: `${(l.n / levelTotal) * 100}%`, background: LEVEL_RAMP[l.level] }} />
                  </div>
                </div>
              ))}
            </div>
          ) : <Empty />}
        </Card>

        <Card className="p-4 lg:col-span-2">
          <SectionTitle>Average latency by category (adaptive)</SectionTitle>
          {m && m.by_category.length ? (
            <ResponsiveContainer width="100%" height={210}>
              <BarChart data={m.by_category} barCategoryGap="28%">
                <CartesianGrid vertical={false} {...GRID} />
                <XAxis dataKey="category" {...AXIS} tickLine={false} />
                <YAxis {...AXIS} tickLine={false} axisLine={false} tickFormatter={(v) => fmtMs(v)} />
                <Tooltip cursor={{ fill: "rgba(148,163,184,0.06)" }} content={<TooltipBox fmt={(v: number) => fmtMs(v)} />} />
                <Bar dataKey="latency" name="avg latency" fill="#338ced" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          ) : <Empty />}
        </Card>
      </div>

      <div className="grid lg:grid-cols-3 gap-4">
        <Card className="p-4 lg:col-span-2">
          <SectionTitle>Strategies compared on live traffic</SectionTitle>
          {m && m.by_strategy.length ? (
            <table className="w-full text-sm">
              <thead className="text-[11px] uppercase tracking-wider text-slate-500">
                <tr className="text-left"><th className="py-1.5">Strategy</th><th>Runs</th><th>Avg latency</th><th>Avg cost</th><th>Avg tokens</th><th>Avg confidence</th></tr>
              </thead>
              <tbody className="font-mono text-slate-300">
                {m.by_strategy.map((s) => (
                  <tr key={s.strategy} className="border-t border-slate-800">
                    <td className="py-1.5 font-sans"><span className="inline-block w-2.5 h-2.5 rounded-sm mr-2" style={{ background: STRATEGY_COLOR[s.strategy] }} />{STRATEGY_LABEL[s.strategy] ?? s.strategy}</td>
                    <td>{s.n}</td><td>{fmtMs(s.latency)}</td><td>{fmtCost(s.cost)}</td><td>{Math.round(s.tokens)}</td>
                    <td>{s.confidence != null ? fmtPct(s.confidence) : "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : <Empty />}
        </Card>
        <Card className="p-4">
          <SectionTitle>Why runs stopped (adaptive)</SectionTitle>
          {m && m.stops.length ? (
            <ul className="space-y-1.5 text-sm">
              {m.stops.map((s) => (
                <li key={s.stop_reason} className="flex justify-between text-slate-300">
                  <span>{STOP_LABEL[s.stop_reason] ?? s.stop_reason}</span><span className="font-mono">{s.n}</span>
                </li>
              ))}
            </ul>
          ) : <Empty />}
        </Card>
      </div>

      <Card className="p-4">
        <SectionTitle right={
          <button onClick={() => resetPolicy().then(load)} className="inline-flex items-center gap-1 text-[11px] text-slate-400 hover:text-rose-300">
            <RotateCcw size={12} /> reset to benchmark policy
          </button>
        }>Self-optimizer: learned routing policy</SectionTitle>
        <p className="text-xs text-slate-400 mb-3">
          For every category the router keeps a Beta posterior of <i>P(level alone is sufficient)</i>, updated after every request.
          New requests start at the cheapest level whose Thompson sample clears {opt ? fmtPct(opt.target) : "65%"}. Cells show the posterior mean (observations).
        </p>
        {opt ? (
          <div className="overflow-x-auto">
            <table className="w-full text-sm min-w-[560px]">
              <thead className="text-[11px] uppercase tracking-wider text-slate-500">
                <tr className="text-left"><th className="py-1.5">Category</th><th>L0 small</th><th>L1 medium + evidence</th><th>L2 ensemble</th><th>Preferred start</th></tr>
              </thead>
              <tbody>
                {opt.categories.map((c) => (
                  <tr key={c.category} className="border-t border-slate-800">
                    <td className="py-1.5 text-slate-300">{c.label}</td>
                    {c.levels.map((l) => (
                      <td key={l.level} className="py-1">
                        <div className="inline-flex items-center gap-2 font-mono text-xs rounded-md px-2 py-1"
                          style={{ background: `rgba(51,140,237,${0.08 + l.p_sufficient * 0.45})`, color: "var(--text)" }}>
                          {l.p_sufficient.toFixed(2)} <span className="text-slate-400">({l.observations})</span>
                        </div>
                      </td>
                    ))}
                    <td><Badge tone={LEVEL_TONE[c.preferred_start]}>{LEVEL_SHORT[c.preferred_start]}</Badge></td>
                  </tr>
                ))}
              </tbody>
            </table>
            <div className="mt-3 flex gap-4 text-xs text-slate-400 flex-wrap">
              {opt.levels.map((l) => (
                <span key={l.level}>{LEVEL_SHORT[l.level]} learned cost ≈ <span className="font-mono text-slate-200">{fmtCost(l.cost_ema)}</span>, latency ≈ <span className="font-mono text-slate-200">{fmtMs(l.latency_ema)}</span></span>
              ))}
            </div>
          </div>
        ) : <Empty />}
      </Card>

      <Card className="p-4">
        <SectionTitle right={<Legend items={Object.entries(STRATEGY_COLOR).filter(([k]) => k !== "adaptive_warm").map(([k, c]) => ({ label: STRATEGY_LABEL[k], color: c }))} />}>Recent requests</SectionTitle>
        {m && m.recent.length ? (() => {
          const pages = Math.max(1, Math.ceil(m.recent.length / PAGE_SIZE));
          const p = Math.min(page, pages - 1);
          const rows = m.recent.slice(p * PAGE_SIZE, (p + 1) * PAGE_SIZE);
          return (<>
          <div className="overflow-x-auto">
            <table className="w-full text-xs min-w-[720px]">
              <thead className="text-[11px] uppercase tracking-wider text-slate-500 text-left">
                <tr><th className="py-1">Query</th><th>Strategy</th><th>Category</th><th>Path</th><th>Conf.</th><th>Latency</th><th>Cost</th><th>Stop</th></tr>
              </thead>
              <tbody className="text-slate-300">
                {rows.map((r) => (
                  <tr key={r.id} className="border-t border-slate-800/70 h-9">
                    <td className="max-w-[280px] truncate" title={r.query}>{r.query}</td>
                    <td><span className="inline-block w-2 h-2 rounded-sm mr-1.5" style={{ background: STRATEGY_COLOR[r.strategy] }} />{STRATEGY_LABEL[r.strategy]}</td>
                    <td>{r.category}</td>
                    <td><Badge tone={LEVEL_TONE[r.final_level]}>{LEVEL_SHORT[r.final_level]}{r.levels_run > 1 ? ` (${r.levels_run})` : ""}</Badge></td>
                    <td className="font-mono">{r.confidence != null ? fmtPct(r.confidence) : "—"}</td>
                    <td className="font-mono">{fmtMs(r.latency_ms)}</td>
                    <td className="font-mono">{fmtCost(r.cost)}</td>
                    <td className="text-slate-400">{r.stop_reason}</td>
                  </tr>
                ))}
                {/* pad the last page so the pager never moves */}
                {Array.from({ length: PAGE_SIZE - rows.length }, (_, i) => (
                  <tr key={`pad${i}`} className="h-9" aria-hidden><td colSpan={8} /></tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="mt-3 flex items-center justify-between text-xs text-slate-400">
            <span>
              {p * PAGE_SIZE + 1}–{p * PAGE_SIZE + rows.length} of {m.recent.length}
            </span>
            <div className="flex items-center gap-1">
              <button onClick={() => setPage(0)} disabled={p === 0} className="px-2 py-1 rounded ring-1 ring-slate-800 hover:bg-slate-800 disabled:opacity-30">«</button>
              <button onClick={() => setPage(p - 1)} disabled={p === 0} className="px-2.5 py-1 rounded ring-1 ring-slate-800 hover:bg-slate-800 disabled:opacity-30">Prev</button>
              <span className="px-2 font-mono text-slate-300">{p + 1} / {pages}</span>
              <button onClick={() => setPage(p + 1)} disabled={p >= pages - 1} className="px-2.5 py-1 rounded ring-1 ring-slate-800 hover:bg-slate-800 disabled:opacity-30">Next</button>
              <button onClick={() => setPage(pages - 1)} disabled={p >= pages - 1} className="px-2 py-1 rounded ring-1 ring-slate-800 hover:bg-slate-800 disabled:opacity-30">»</button>
            </div>
          </div>
          </>);
        })() : <Empty />}
      </Card>
    </div>
  );
}

const PAGE_SIZE = 10;

function Empty() {
  return <div className="text-sm text-slate-500 py-6 text-center">No data yet. Run a few requests in the Playground.</div>;
}
