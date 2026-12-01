import { useEffect, useState } from "react";
import { ArrowRight } from "lucide-react";
import { getJSON } from "../api";
import { Badge, Card, LEVEL_TONE, SectionTitle, fmtCost, fmtMs } from "../components/ui";

const STAGES = [
  { t: "Input", d: "Text, image or voice", c: "#94a3b8" },
  { t: "Complexity estimator", d: "~1 ms classifier + LLM router fallback", c: "#22d3ee" },
  { t: "Graph planner", d: "Self-optimizing start level + budget", c: "#38bdf8" },
  { t: "Execution", d: "Async DAG: RAG, tools, vision, models", c: "#a78bfa" },
  { t: "Confidence check", d: "Judge, grounding, agreement, hedging", c: "#34d399" },
  { t: "Escalate / stop", d: "Next level only if confidence < threshold and budget allows", c: "#fbbf24" },
];

const LEVELS = [
  { l: 0, name: "L0 · Small model", body: "Fast small model (GPT-OSS 20B). Gets KB passages / web evidence / calculator only if the estimator says the request needs them. Trivial low-risk requests are fast-accepted without a judge call." },
  { l: 1, name: "L1 · Medium model + evidence", body: "120B-class model, retrieval added automatically (private KB via hybrid BM25+embeddings, or web + Wikipedia), tools enabled. The judge's notes from L0 are passed in." },
  { l: 2, name: "L2 · Ensemble + verifier", body: "Two (Max mode: three) models from different families answer in parallel; a reasoning verifier cross-checks them, measures agreement and writes the final answer." },
];

interface Cfg {
  modes: Record<string, { max_cost: number; max_latency_ms: number; max_level: number; thr_shift: number; voters: number }>;
  thresholds: Record<string, number>;
  roles: Record<string, { key: string; label: string; provider: string; price: number[]; available: boolean; disabled?: string }[]>;
  providers: Record<string, boolean>;
  estimator: { heldout_accuracy?: number; train_samples?: number; seeds?: number };
  kb: { chunks: number; docs: number; embeddings: string };
}

const ROLE_DESC: Record<string, string> = {
  small: "L0 answers", medium: "L1 answers / L2 voter", large: "L2 voter (different family)", alt: "3rd voter (Max mode)",
  judge: "confidence judge", verifier: "L2 verifier + synthesis", vision: "image understanding", router: "estimator fallback",
};

export default function Architecture() {
  const [cfg, setCfg] = useState<Cfg | null>(null);
  useEffect(() => { getJSON<Cfg>("/api/config").then(setCfg).catch(() => {}); }, []);

  return (
    <div className="space-y-4">
      <Card className="p-5">
        <SectionTitle>Architecture</SectionTitle>
        <div className="flex flex-col sm:flex-row sm:flex-wrap items-stretch gap-2">
          {STAGES.map((s, i) => (
            <div key={s.t} className="flex flex-col sm:flex-row items-center gap-2">
              <div className="rounded-xl border px-3 py-2.5 w-full sm:w-[170px] bg-slate-950/60" style={{ borderColor: `${s.c}66` }}>
                <div className="text-sm font-semibold" style={{ color: s.c }}>{s.t}</div>
                <div className="text-[11px] text-slate-400 mt-0.5 leading-snug">{s.d}</div>
              </div>
              {i < STAGES.length - 1 && <ArrowRight size={16} className="text-slate-600 shrink-0 rotate-90 sm:rotate-0" />}
            </div>
          ))}
        </div>
        <p className="text-sm text-slate-400 mt-4 max-w-4xl">
          NeuroRoute doesn't send every input through the same model. It builds a separate computation graph for each request:
          which model runs, whether to retrieve, whether to call tools or vision, whether to verify, how much budget to spend and when to stop.
          Results from every run feed back into the router, so it learns where to start for each type of request.
        </p>
      </Card>

      <div className="grid lg:grid-cols-3 gap-4">
        {LEVELS.map((l) => (
          <Card key={l.l} className="p-4">
            <Badge tone={LEVEL_TONE[l.l]}>{l.name}</Badge>
            <p className="text-sm text-slate-300 mt-2 leading-relaxed">{l.body}</p>
          </Card>
        ))}
      </div>

      <div className="grid lg:grid-cols-2 gap-4">
        <Card className="p-4">
          <SectionTitle>Model registry (role → fallback chain)</SectionTitle>
          {cfg ? (
            <div className="space-y-2.5">
              {Object.entries(cfg.roles).map(([role, chain]) => (
                <div key={role}>
                  <div className="text-xs text-slate-400 mb-1"><span className="text-slate-200 font-medium">{role}</span> · {ROLE_DESC[role]}</div>
                  <div className="flex flex-wrap gap-1.5">
                    {chain.map((m, i) => (
                      <span key={m.key} title={m.disabled ?? `${m.provider} · $${m.price[0]}/$${m.price[1]} per 1M`}
                        className={`text-[11px] font-mono rounded-md px-1.5 py-0.5 ring-1 ${m.available ? (i === 0 ? "ring-cyan-500/40 text-cyan-200 bg-cyan-500/10" : "ring-slate-700 text-slate-300") : "ring-slate-800 text-slate-600 line-through"}`}>
                        {m.label}
                      </span>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          ) : <div className="text-sm text-slate-500">Loading…</div>}
        </Card>

        <div className="space-y-4">
          <Card className="p-4">
            <SectionTitle>Budget modes</SectionTitle>
            {cfg && (
              <table className="w-full text-sm">
                <thead className="text-[11px] uppercase tracking-wider text-slate-500 text-left"><tr><th className="py-1">Mode</th><th>Max cost</th><th>Max latency</th><th>Max level</th><th>Threshold shift</th></tr></thead>
                <tbody className="font-mono text-slate-300">
                  {Object.entries(cfg.modes).map(([k, m]) => (
                    <tr key={k} className="border-t border-slate-800"><td className="py-1 font-sans">{k}</td><td>{fmtCost(m.max_cost)}</td><td>{fmtMs(m.max_latency_ms)}</td><td>L{m.max_level}</td><td>{m.thr_shift >= 0 ? "+" : ""}{m.thr_shift}</td></tr>
                  ))}
                </tbody>
              </table>
            )}
            {cfg && <div className="text-xs text-slate-400 mt-2">Confidence thresholds by risk: {Object.entries(cfg.thresholds).map(([k, v]) => `${k} ${v}`).join(" · ")}</div>}
          </Card>
          <Card className="p-4">
            <SectionTitle>Confidence signals</SectionTitle>
            <ul className="text-sm text-slate-300 space-y-1">
              <li><b className="text-emerald-300">judge</b>: a separate model grades the answer 0–10 against the question and evidence</li>
              <li><b className="text-emerald-300">verifier / agreement</b>: at L2, how much the ensemble members agree</li>
              <li><b className="text-emerald-300">grounding</b>: share of the answer that is supported by retrieved passages</li>
              <li><b className="text-emerald-300">hedge</b>: penalises “I'm not sure”-style uncertainty</li>
              <li><b className="text-emerald-300">tool</b>: an exact tool result backs the answer</li>
            </ul>
          </Card>
          {cfg && (
            <Card className="p-4 text-xs text-slate-400 space-y-1">
              <div>Estimator: softmax regression, {cfg.estimator.train_samples} training prompts ({cfg.estimator.seeds} labelled seeds), held-out accuracy {cfg.estimator.heldout_accuracy}</div>
              <div>Knowledge base: {cfg.kb.docs} docs / {cfg.kb.chunks} chunks · embeddings: {cfg.kb.embeddings}</div>
              <div>Providers: {Object.entries(cfg.providers).map(([p, ok]) => `${p} ${ok ? "✓" : "✗ (no key)"}`).join(" · ")}</div>
            </Card>
          )}
        </div>
      </div>
    </div>
  );
}
