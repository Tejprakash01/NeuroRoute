import { useEffect, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { AlertTriangle, ArrowUpRight, Loader2 } from "lucide-react";
import type { RunState } from "../types";
import PipelineGraph from "./PipelineGraph";
import Timeline from "./Timeline";
import {
  Badge, Card, ConfidenceBar, LEVEL_COLOR, LEVEL_SHORT, LEVEL_TONE, STOP_LABEL, SectionTitle, Stat,
  fmtCost, fmtMs, fmtPct,
} from "./ui";

function useTicker(active: boolean) {
  const [, set] = useState(0);
  useEffect(() => {
    if (!active) return;
    const id = setInterval(() => set((x) => x + 1), 100);
    return () => clearInterval(id);
  }, [active]);
}

const NEED_LABEL: Record<string, string> = {
  kb: "Knowledge base", web: "Web evidence", calculator: "Calculator", datetime: "Date/time",
  vision: "Vision", audio: "Speech",
};

export default function RunPanel({ state, compact = false, hideAnswer = false }: {
  state: RunState; compact?: boolean; hideAnswer?: boolean;
}) {
  const running = state.status === "running";
  useTicker(running);
  const nodes = state.order.map((id) => state.nodes[id]);
  const t = state.trace;
  const liveMs = running && state.startedAt ? performance.now() - state.startedAt : t?.latency_ms;
  const liveCost = t?.cost ?? nodes.reduce((a, n) => a + (n.cost ?? 0), 0);
  const liveTokens = t?.tokens ?? nodes.reduce((a, n) => a + (n.tokens ?? 0), 0);
  const lastConf = state.confidences[state.confidences.length - 1];
  const a = state.analysis;

  return (
    <div className="space-y-3 min-w-0">
      <div className={`grid gap-2 ${compact ? "grid-cols-2 sm:grid-cols-4" : "grid-cols-2 sm:grid-cols-3 lg:grid-cols-6"}`}>
        <Stat label="Latency" value={fmtMs(liveMs)} accent={running ? "text-cyan-300" : "text-slate-100"} />
        <Stat label="Shadow cost" value={fmtCost(liveCost)} sub={`${liveTokens.toLocaleString()} tokens`} />
        <Stat
          label="Confidence"
          value={t?.confidence != null ? fmtPct(t.confidence) : lastConf?.score != null ? fmtPct(lastConf.score) : "—"}
          sub={t ? `threshold ${fmtPct(t.threshold)}` : state.route ? `threshold ${fmtPct(state.route.threshold)}` : undefined}
          accent={t?.confidence != null && t.confidence >= t.threshold ? "text-emerald-300" : "text-slate-100"}
        />
        <Stat
          label="Path"
          value={
            t ? (
              <span style={{ color: LEVEL_COLOR[t.final_level] }}>
                {t.start_level === t.final_level ? LEVEL_SHORT[t.final_level] : `${LEVEL_SHORT[t.start_level]} → ${LEVEL_SHORT[t.final_level]}`}
              </span>
            ) : state.route ? LEVEL_SHORT[state.route.start_level] ?? "—" : "—"
          }
          sub={t ? `${t.levels_run} level${t.levels_run > 1 ? "s" : ""} run` : undefined}
        />
        {!compact && (
          <>
            <Stat label="Category" value={<span className="text-base">{a?.category_label ?? "—"}</span>} sub={a ? `${a.risk} risk · ${a.method}` : undefined} />
            <Stat label="Stopped because" value={<span className="text-sm leading-6">{t ? STOP_LABEL[t.stop_reason] ?? t.stop_reason : running ? "running…" : "—"}</span>} />
          </>
        )}
      </div>

      <PipelineGraph nodes={nodes} height={compact ? 260 : 330} />

      {state.status === "error" && (
        <Card className="p-3 border-rose-500/40 text-rose-300 text-sm flex gap-2 items-start">
          <AlertTriangle size={16} className="mt-0.5 shrink-0" /> {state.error}
        </Card>
      )}

      <div className={compact ? "space-y-3" : "grid lg:grid-cols-5 gap-3"}>
        {!hideAnswer && <Card className={`p-4 ${compact ? "" : "lg:col-span-3"}`}>
          <SectionTitle right={t && <span className="text-[11px] text-slate-500 font-mono truncate max-w-[60%]">{t.models.join(" · ")}</span>}>
            Answer
          </SectionTitle>
          {state.transcript && (
            <div className="mb-2 text-xs text-slate-400">Transcribed: <span className="italic text-slate-300">“{state.transcript}”</span></div>
          )}
          {t ? (
            <div className="prose-nr text-slate-200 break-words">
              <ReactMarkdown remarkPlugins={[remarkGfm]}>{t.answer}</ReactMarkdown>
            </div>
          ) : running ? (
            <div className="flex items-center gap-2 text-sm text-slate-400"><Loader2 className="animate-spin" size={16} /> Building and executing the pipeline…</div>
          ) : (
            <div className="text-sm text-slate-500">No answer yet.</div>
          )}
          {t && t.citations.length > 0 && !compact && (
            <div className="mt-4 border-t border-slate-800 pt-3">
              <div className="text-[11px] uppercase tracking-wider text-slate-500 mb-2">Evidence used</div>
              <ol className="space-y-1.5 text-xs text-slate-400">
                {t.citations.map((c, i) => (
                  <li key={i} className="flex gap-2">
                    <span className="text-cyan-400 font-mono">[{i + 1}]</span>
                    <span className="truncate" title={c.text}>
                      {c.source.startsWith("http") ? (
                        <a href={c.source} target="_blank" rel="noreferrer" className="hover:text-cyan-300 inline-flex items-center gap-0.5">
                          {c.source.replace(/^https?:\/\//, "").slice(0, 70)} <ArrowUpRight size={11} />
                        </a>
                      ) : c.source}
                    </span>
                  </li>
                ))}
              </ol>
            </div>
          )}
        </Card>}

        {!compact && (
          <div className={hideAnswer ? "lg:col-span-5 grid md:grid-cols-3 gap-3 items-start" : "lg:col-span-2 space-y-3"}>
            {a && (
              <Card className="p-4">
                <SectionTitle right={<span className="text-[11px] font-mono text-slate-500">{fmtMs(a.latency_ms)}</span>}>Complexity estimate</SectionTitle>
                <div className="flex items-center gap-2 mb-2 flex-wrap">
                  <Badge tone="cyan">{a.category_label}</Badge>
                  <Badge tone={a.risk === "high" ? "rose" : a.risk === "medium" ? "amber" : "emerald"}>{a.risk} risk</Badge>
                  {Object.entries(a.needs).filter(([, v]) => v).map(([k]) => <Badge key={k} tone="sky">{NEED_LABEL[k] ?? k}</Badge>)}
                </div>
                <div className="text-xs text-slate-400 mb-1 flex justify-between"><span>Complexity</span><span className="font-mono">{a.complexity.toFixed(2)}</span></div>
                <ConfidenceBar value={a.complexity} />
                <ul className="mt-3 space-y-0.5 text-xs text-slate-400 list-disc pl-4">
                  {a.reasons.map((r, i) => <li key={i}>{r}</li>)}
                </ul>
              </Card>
            )}
            {state.route && state.route.start_level >= 0 && (
              <Card className="p-4">
                <SectionTitle>Routing decision</SectionTitle>
                <div className="text-sm text-slate-200 mb-2">Start at <Badge tone={LEVEL_TONE[state.route.start_level]}>{state.route.plan}</Badge></div>
                <div className="text-xs text-slate-400">
                  Budget: ≤ {fmtCost(state.route.budget.max_cost)} · ≤ {fmtMs(state.route.budget.max_latency_ms)} · max {LEVEL_SHORT[state.route.max_level]}
                </div>
                {state.route.bandit.length > 0 && (
                  <div className="mt-2 text-xs text-slate-400">
                    <div className="mb-1">Self-optimizer (Thompson sampling, P(level sufficient)):</div>
                    <div className="flex gap-2 flex-wrap font-mono">
                      {state.route.bandit.map((b) => (
                        <span key={b.level} className="px-1.5 py-0.5 rounded bg-slate-800/70">
                          {LEVEL_SHORT[b.level]}: μ={b.mean.toFixed(2)} s={b.sample.toFixed(2)}
                        </span>
                      ))}
                    </div>
                  </div>
                )}
              </Card>
            )}
            {state.confidences.length > 0 && (
              <Card className="p-4">
                <SectionTitle>Confidence checks</SectionTitle>
                <div className="space-y-3">
                  {state.confidences.map((c, i) => (
                    <div key={i}>
                      <div className="flex items-center justify-between text-xs mb-1">
                        <Badge tone={LEVEL_TONE[c.level]}>{LEVEL_SHORT[c.level]}</Badge>
                        <span className={`font-mono ${c.score == null ? "text-slate-500" : c.passed ? "text-emerald-300" : "text-amber-300"}`}>
                          {c.score == null ? "not checked (fixed)" : `${fmtPct(c.score)} ${c.passed ? "✓ pass" : "✗ below threshold"}`}
                        </span>
                      </div>
                      {c.score != null && <ConfidenceBar value={c.score} threshold={c.threshold} />}
                      <div className="flex flex-wrap gap-x-3 gap-y-0.5 mt-1.5 text-[11px] font-mono text-slate-500">
                        {Object.entries(c.signals).map(([k, v]) => <span key={k}>{k}={Number(v).toFixed(2)}</span>)}
                      </div>
                      {c.issues && <div className="text-[11px] text-amber-300/80 mt-1">↳ {c.issues}</div>}
                    </div>
                  ))}
                </div>
                {state.escalations.map((e, i) => (
                  <div key={i} className="mt-3 text-xs rounded-lg bg-amber-500/10 border border-amber-500/30 text-amber-200 px-2.5 py-1.5">
                    ⤴ Escalated {LEVEL_SHORT[e.from_level]} → {LEVEL_SHORT[e.to_level]}: {e.reason}
                  </div>
                ))}
              </Card>
            )}
          </div>
        )}
      </div>

      {!compact && nodes.length > 1 && (
        <Card className="p-4">
          <SectionTitle>Execution timeline</SectionTitle>
          <Timeline nodes={nodes} total={liveMs ?? 0} />
        </Card>
      )}
    </div>
  );
}
