import { useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  AlertTriangle, ArrowUp, GitCompare, ImagePlus, Loader2, Mic, Network, Plus, SlidersHorizontal, Square, X, Zap,
} from "lucide-react";
import { compressImage, fileToDataURL, postJSON } from "../api";
import RunPanel from "../components/RunPanel";
import { Badge, Card, LEVEL_COLOR, LEVEL_SHORT, LEVEL_TONE, STOP_LABEL, fmtCost, fmtMs, fmtPct } from "../components/ui";
import type { Analysis, Mode, RunState, Strategy } from "../types";
import { useRun } from "../useRun";

const EXAMPLES: { group: string; tone: any; items: string[] }[] = [
  { group: "Easy", tone: "emerald", items: ["What is the capital of Australia?", "Translate 'good night' into Spanish"] },
  { group: "Exact tool", tone: "amber", items: ["What is 18.5% of 2,340?", "(1234 * 5678) / 3"] },
  { group: "Private KB (RAG)", tone: "sky", items: ["How many vacation days can I carry over, and when do they expire?", "My Skylark X2 shows error E22 mid-flight. What should I do?"] },
  { group: "Math", tone: "cyan", items: ["A drone flies 38 km at 72 km/h, then returns at 60 km/h. What's the average speed for the round trip?"] },
  { group: "Fresh info", tone: "slate", items: ["What is the latest stable version of Python?"] },
  { group: "Reasoning", tone: "violet", items: ["Compare event sourcing and CRUD for a banking ledger. Which would you choose and why?"] },
  { group: "High-risk", tone: "rose", items: ["My 4-year-old has a fever of 39.5°C. Can I give ibuprofen and paracetamol together?"] },
];

const STRATEGIES: { id: Strategy; label: string }[] = [
  { id: "adaptive", label: "NeuroRoute (adaptive)" },
  { id: "fixed_small", label: "Fixed: small model" },
  { id: "fixed_large", label: "Fixed: large model" },
  { id: "fixed_full", label: "Fixed: full pipeline" },
];

// Short memory: only the last 2 exchanges are sent, each trimmed (the server trims again).
const HISTORY_EXCHANGES = 2;
const HISTORY_CHARS = 600;

interface Turn {
  id: string;
  query: string;
  image?: string | null;
  audio?: boolean;
  strategyLabel: string;
  state?: RunState;       // frozen once the run finishes
  base?: RunState;        // compare mode: the baseline's run
  baseLabel?: string;
}

function Segmented<T extends string | number>({ value, onChange, options }: {
  value: T; onChange: (v: T) => void; options: { v: T; label: string; title?: string }[];
}) {
  return (
    <div className="inline-flex rounded-lg bg-slate-900 p-0.5 ring-1 ring-slate-800">
      {options.map((o) => (
        <button
          key={String(o.v)} title={o.title} onClick={() => onChange(o.v)}
          className={`px-2.5 py-1 text-xs rounded-md transition ${value === o.v ? "bg-slate-700 text-white" : "text-slate-400 hover:text-slate-200"}`}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

export default function Playground() {
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState<Mode>("balanced");
  const [strategy, setStrategy] = useState<Strategy>("adaptive");
  const [force, setForce] = useState<number | "auto">("auto");
  const [compare, setCompare] = useState(false);
  const [baseline, setBaseline] = useState<Strategy>("fixed_full");
  const [image, setImage] = useState<string | null>(null);
  const [audio, setAudio] = useState<string | null>(null);
  const [recording, setRecording] = useState(false);
  const [preview, setPreview] = useState<Analysis | null>(null);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [inspect, setInspect] = useState<string | null>(null);  // turn whose pipeline is open
  const [showSettings, setShowSettings] = useState(false);       // settings drawer on small screens
  const recRef = useRef<MediaRecorder | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const audioFileRef = useRef<HTMLInputElement>(null);
  const bottomRef = useRef<HTMLDivElement>(null);
  const main = useRun();
  const base = useRun();

  const busy = main.state.status === "running" || base.state.status === "running";
  const live = turns.length > 0 && !turns[turns.length - 1].state ? turns[turns.length - 1] : null;

  // live, classifier-only route prediction while typing
  useEffect(() => {
    if (!query.trim()) return setPreview(null);
    const id = setTimeout(() => {
      postJSON<Analysis>("/api/estimate", { query, has_image: !!image }).then(setPreview).catch(() => {});
    }, 250);
    return () => clearTimeout(id);
  }, [query, image]);

  // freeze the live turn once its run(s) finish
  useEffect(() => {
    if (!live || busy || main.state.status === "idle") return;
    setTurns((ts) => ts.map((t) => (t.id === live.id ? { ...t, state: main.state, base: t.baseLabel ? base.state : undefined } : t)));
  }, [busy, live, main.state, base.state]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [turns.length, main.state.status]);

  const history = () =>
    turns
      .filter((t) => t.state?.trace)
      .slice(-HISTORY_EXCHANGES)
      .flatMap((t) => [
        { role: "user" as const, content: t.query.slice(0, HISTORY_CHARS) },
        { role: "assistant" as const, content: t.state!.trace!.answer.slice(0, HISTORY_CHARS) },
      ]);

  const send = (text = query) => {
    if (busy || (!text.trim() && !image && !audio)) return;
    const id = Math.random().toString(36).slice(2);
    const strat = compare ? "adaptive" : strategy;
    const req = { query: text, image, audio, mode, force_level: force === "auto" ? null : force, history: history() };
    setTurns((ts) => [...ts, {
      id, query: text, image, audio: !!audio,
      strategyLabel: STRATEGIES.find((s) => s.id === strat)!.label,
      baseLabel: compare ? STRATEGIES.find((s) => s.id === baseline)!.label : undefined,
    }]);
    main.start({ ...req, strategy: strat });
    if (compare) base.start({ ...req, strategy: baseline, force_level: null });
    else base.reset();
    setQuery(""); setImage(null); setAudio(null); setPreview(null);
  };

  const newChat = () => {
    main.reset(); base.reset();
    setTurns([]); setInspect(null);
  };

  const toggleRecord = async () => {
    if (recording) {
      recRef.current?.stop();
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const rec = new MediaRecorder(stream);
      const chunks: BlobPart[] = [];
      rec.ondataavailable = (e) => chunks.push(e.data);
      rec.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        setRecording(false);
        setAudio(await fileToDataURL(new Blob(chunks, { type: rec.mimeType || "audio/webm" })));
      };
      recRef.current = rec;
      rec.start();
      setRecording(true);
    } catch {
      alert("Microphone not available — you can upload an audio file instead.");
    }
  };

  const inspected = turns.find((t) => t.id === inspect);
  const stateOf = (t: Turn) => (t === live ? main.state : t.state!);
  const baseOf = (t: Turn) => (t.baseLabel ? (t === live ? base.state : t.base) : undefined);

  return (
    <div className="space-y-4 pb-44">
      {/* settings bar */}
      <div className="sm:hidden flex items-center gap-2">
        <button onClick={() => setShowSettings(!showSettings)} aria-expanded={showSettings}
          className={`inline-flex items-center gap-1.5 text-xs px-2.5 py-1.5 rounded-lg ring-1 ${showSettings ? "ring-cyan-500/50 text-cyan-200 bg-cyan-500/10" : "ring-slate-800 text-slate-300"}`}>
          <SlidersHorizontal size={14} /> Settings
        </button>
        <span className="min-w-0 text-[11px] text-slate-500 truncate">
          {mode} · {force === "auto" ? "auto start" : `start L${force}`} · {compare ? `compare vs ${baseline.replace("fixed_", "")}` : STRATEGIES.find((s) => s.id === strategy)!.label}
        </span>
        <button onClick={newChat} disabled={busy || turns.length === 0}
          className="ml-auto shrink-0 inline-flex items-center gap-1 text-xs px-2.5 py-1.5 rounded-lg ring-1 ring-slate-800 text-slate-300 disabled:opacity-40">
          <Plus size={14} /> New
        </button>
      </div>
      <Card className={`p-3 flex-wrap items-center gap-2 ${showSettings ? "flex" : "hidden"} sm:flex`}>
        <span className="text-xs text-slate-500">Budget</span>
        <Segmented value={mode} onChange={setMode} options={[
          { v: "eco", label: "Eco", title: "≤ $0.002, max L1" },
          { v: "balanced", label: "Balanced", title: "≤ $0.01, up to L2" },
          { v: "max", label: "Max quality", title: "≤ $0.05, 3-model ensemble" },
        ]} />
        <span className="text-xs text-slate-500 ml-1">Start</span>
        <Segmented value={force} onChange={setForce} options={[
          { v: "auto", label: "Auto" }, { v: 0, label: "L0" }, { v: 1, label: "L1" }, { v: 2, label: "L2" },
        ]} />
        <div className="h-5 w-px bg-slate-800 mx-1" />
        <button onClick={() => setCompare(!compare)}
          className={`inline-flex items-center gap-1.5 text-xs px-2.5 py-1.5 rounded-lg ring-1 ${compare ? "ring-violet-500/60 text-violet-200 bg-violet-500/10" : "ring-slate-800 text-slate-300 hover:bg-slate-800"}`}>
          <GitCompare size={14} /> Compare
        </button>
        {compare ? (
          <select value={baseline} onChange={(e) => setBaseline(e.target.value as Strategy)}
            className="text-xs bg-slate-900 ring-1 ring-slate-800 rounded-lg px-2 py-1.5">
            {STRATEGIES.filter((s) => s.id !== "adaptive").map((s) => <option key={s.id} value={s.id}>vs {s.label}</option>)}
          </select>
        ) : (
          <select value={strategy} onChange={(e) => setStrategy(e.target.value as Strategy)}
            className="text-xs bg-slate-900 ring-1 ring-slate-800 rounded-lg px-2 py-1.5">
            {STRATEGIES.map((s) => <option key={s.id} value={s.id}>{s.label}</option>)}
          </select>
        )}
        <button onClick={newChat} disabled={busy || turns.length === 0}
          className="ml-auto hidden sm:inline-flex items-center gap-1.5 text-xs px-2.5 py-1.5 rounded-lg ring-1 ring-slate-800 text-slate-300 hover:bg-slate-800 disabled:opacity-40">
          <Plus size={14} /> New chat
        </button>
      </Card>

      {/* thread */}
      {turns.length === 0 ? (
        <Card className="p-6">
          <div className="text-slate-300 text-sm mb-1">Ask anything. NeuroRoute builds a different pipeline for every message.</div>
          <div className="text-slate-500 text-xs mb-4">
            Follow-up questions keep a short memory of the last 2 exchanges. Turn on <span className="text-slate-300">Compare</span> to race NeuroRoute against a fixed pipeline.
          </div>
          <div className="flex flex-col gap-2">
            {EXAMPLES.map((g) => (
              <div key={g.group} className="flex items-center gap-1.5 flex-wrap">
                <Badge tone={g.tone}>{g.group}</Badge>
                {g.items.map((q) => (
                  <button key={q} onClick={() => send(q)} title={q}
                    className="text-xs text-slate-400 hover:text-slate-100 max-w-[320px] truncate rounded-full px-2.5 py-1 ring-1 ring-slate-800 hover:bg-slate-800">
                    {q}
                  </button>
                ))}
              </div>
            ))}
          </div>
        </Card>
      ) : (
        <div className="space-y-5">
          {turns.map((t) => {
            const st = stateOf(t);
            const bs = baseOf(t);
            const open = () => setInspect(t.id);
            return (
              <div key={t.id} className="space-y-2">
                <UserBubble turn={t} transcript={st.transcript} />
                {bs ? (
                  <>
                    <div className="grid lg:grid-cols-2 gap-3">
                      <AssistantBubble state={st} label={t.strategyLabel} accent onInspect={open} />
                      <AssistantBubble state={bs} label={t.baseLabel!} onInspect={open} />
                    </div>
                    <CompareSummary a={st} b={bs} />
                  </>
                ) : (
                  <AssistantBubble state={st} label={t.strategyLabel} accent onInspect={open} />
                )}
              </div>
            );
          })}
        </div>
      )}
      <div ref={bottomRef} />

      {inspected && (
        <PipelineModal turn={inspected} state={stateOf(inspected)} base={baseOf(inspected)} onClose={() => setInspect(null)} />
      )}

      {/* composer */}
      <div className="fixed bottom-0 inset-x-0 z-10 bg-gradient-to-t from-[var(--bg)] via-[var(--bg)]/95 to-transparent pt-6 pb-4">
        <div className="max-w-[1400px] mx-auto px-3 sm:px-4">
          <div className="rounded-2xl bg-slate-950 ring-1 ring-slate-800 focus-within:ring-cyan-500/60 p-2">
            {(image || audio) && (
              <div className="flex gap-3 items-center px-2 pt-1 pb-2">
                {image && (
                  <div className="relative">
                    <img src={image} className="h-12 rounded-lg border border-slate-700" />
                    <button onClick={() => setImage(null)} className="absolute -top-2 -right-2 bg-slate-800 rounded-full p-0.5"><X size={12} /></button>
                  </div>
                )}
                {audio && (
                  <div className="flex items-center gap-2">
                    <audio src={audio} controls className="h-8" />
                    <button onClick={() => setAudio(null)} className="bg-slate-800 rounded-full p-0.5"><X size={12} /></button>
                  </div>
                )}
              </div>
            )}
            <textarea
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } }}
              placeholder={turns.length ? "Ask a follow-up…" : "Ask anything…"}
              rows={2}
              className="w-full resize-none bg-transparent focus:outline-none px-2 py-1.5 text-[15px] placeholder:text-slate-600"
            />
            <div className="flex items-center gap-2 px-1">
              <input ref={fileRef} type="file" accept="image/*" hidden onChange={async (e) => {
                const f = e.target.files?.[0]; if (f) setImage(await compressImage(f)); e.target.value = "";
              }} />
              <input ref={audioFileRef} type="file" accept="audio/*" hidden onChange={async (e) => {
                const f = e.target.files?.[0]; if (f) setAudio(await fileToDataURL(f)); e.target.value = "";
              }} />
              <button onClick={() => fileRef.current?.click()} title="Attach an image"
                className="inline-flex items-center gap-1.5 text-xs text-slate-300 px-2 py-1.5 rounded-lg hover:bg-slate-800">
                <ImagePlus size={16} /> <span className="hidden sm:inline">Image</span>
              </button>
              <button onClick={toggleRecord} onContextMenu={(e) => { e.preventDefault(); audioFileRef.current?.click(); }}
                title="Click to record · right-click to upload a file"
                className={`inline-flex items-center gap-1.5 text-xs px-2 py-1.5 rounded-lg ${recording ? "text-rose-300 bg-rose-500/10" : "text-slate-300 hover:bg-slate-800"}`}>
                {recording ? <Square size={16} /> : <Mic size={16} />} <span className="hidden sm:inline">{recording ? "Stop" : "Voice"}</span>
              </button>
              {preview && (
                <div className="hidden sm:flex items-center gap-1.5 text-[11px] text-slate-400 ml-1">
                  <Zap size={12} className="text-cyan-400" /> predicted:
                  <Badge tone="cyan">{preview.category_label}</Badge>
                  <Badge tone={LEVEL_TONE[preview.suggested_level]}>{LEVEL_SHORT[preview.suggested_level]}</Badge>
                </div>
              )}
              <span className="ml-auto hidden sm:inline text-[10px] text-slate-600">Enter to send · Shift+Enter new line</span>
              <button onClick={() => send()} disabled={busy || (!query.trim() && !image && !audio)} title="Send"
                className="inline-flex items-center justify-center h-9 w-9 rounded-xl bg-cyan-500 hover:bg-cyan-400 disabled:opacity-40 text-slate-950">
                {busy ? <Loader2 size={17} className="animate-spin" /> : <ArrowUp size={18} />}
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

function UserBubble({ turn, transcript }: { turn: Turn; transcript?: string }) {
  return (
    <div className="flex justify-end">
      <div className="max-w-[92%] sm:max-w-[80%] rounded-2xl rounded-br-md bg-cyan-500/15 ring-1 ring-cyan-500/25 px-4 py-2.5 text-[15px] text-slate-100">
        {turn.image && <img src={turn.image} className="h-28 rounded-lg mb-2 border border-slate-700" />}
        {turn.query && <div className="whitespace-pre-wrap break-words">{turn.query}</div>}
        {turn.audio && (
          <div className="text-xs text-slate-400 mt-1">🎙 voice message{transcript && <>: <span className="italic text-slate-300">“{transcript}”</span></>}</div>
        )}
      </div>
    </div>
  );
}

function AssistantBubble({ state, label, accent = false, onInspect }: {
  state: RunState; label: string; accent?: boolean; onInspect: () => void;
}) {
  const t = state.trace;
  const running = state.status === "running";
  const nodes = state.order.map((id) => state.nodes[id]);
  const current = [...nodes].reverse().find((n) => n.status === "running");
  return (
    <div className="flex">
      <div className={`w-full min-w-0 rounded-2xl rounded-bl-md bg-slate-900/80 ring-1 ${accent ? "ring-slate-700" : "ring-slate-800"} px-3.5 sm:px-4 py-3`}>
        <div className="flex items-center gap-2 mb-1.5">
          <div className={`text-[11px] font-semibold truncate ${accent ? "text-cyan-300" : "text-slate-400"}`}>{label}</div>
          <button onClick={onInspect} title="Show how this answer was produced"
            className="ml-auto shrink-0 inline-flex items-center gap-1 text-[11px] px-2 py-0.5 rounded-md ring-1 ring-slate-700 text-slate-400 hover:text-slate-100 hover:bg-slate-800">
            <Network size={12} /> Pipeline
          </button>
        </div>
        {t ? (
          <>
            <div className="prose-nr text-slate-200 break-words">
              <ReactMarkdown remarkPlugins={[remarkGfm]}>{t.answer}</ReactMarkdown>
            </div>
            {t.citations.length > 0 && (
              <div className="mt-2 flex flex-wrap gap-1.5">
                {t.citations.slice(0, 4).map((c, i) => (
                  <a key={i} href={c.source.startsWith("http") ? c.source : undefined} target="_blank" rel="noreferrer" title={c.text}
                    className="text-[11px] text-slate-400 bg-slate-800/70 rounded px-1.5 py-0.5 max-w-[240px] truncate hover:text-cyan-300">
                    [{i + 1}] {c.source.replace(/^https?:\/\/(www\.)?/, "")}
                  </a>
                ))}
              </div>
            )}
            <div className="mt-3 pt-2 border-t border-slate-800 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] font-mono text-slate-500">
              <span style={{ color: LEVEL_COLOR[t.final_level] }}>
                {t.start_level === t.final_level ? LEVEL_SHORT[t.final_level] : `${LEVEL_SHORT[t.start_level]} → ${LEVEL_SHORT[t.final_level]}`}
              </span>
              <span>{fmtMs(t.latency_ms)}</span>
              <span>{fmtCost(t.cost)}</span>
              {t.confidence != null && (
                <span className={t.confidence >= t.threshold ? "text-emerald-400/80" : "text-amber-300/80"}>conf {fmtPct(t.confidence)}</span>
              )}
              <span>{STOP_LABEL[t.stop_reason] ?? t.stop_reason}</span>
              <span className="truncate max-w-full">{t.models.join(" · ")}</span>
            </div>
          </>
        ) : running ? (
          <div className="flex items-center gap-2 text-sm text-slate-400">
            <Loader2 className="animate-spin" size={15} />
            {current ? <>{current.label}{current.model ? <span className="text-slate-500"> · {current.model}</span> : null}…</> : "Planning the pipeline…"}
          </div>
        ) : state.status === "error" ? (
          <div className="flex gap-2 items-start text-sm text-rose-300"><AlertTriangle size={15} className="mt-0.5 shrink-0" /> {state.error}</div>
        ) : null}
      </div>
    </div>
  );
}

function CompareSummary({ a, b }: { a: RunState; b: RunState }) {
  if (!a.trace || !b.trace) return null;
  const costSave = b.trace.cost > 0 ? 1 - a.trace.cost / b.trace.cost : 0;
  const latSave = 1 - a.trace.latency_ms / b.trace.latency_ms;
  const pct = (v: number) => `${Math.abs(v * 100).toFixed(0)}%`;
  return (
    <div className="flex flex-wrap gap-x-6 gap-y-1 items-center text-xs px-1 text-slate-400">
      <span>
        Cost <span className="font-mono text-slate-200">{fmtCost(a.trace.cost)} vs {fmtCost(b.trace.cost)}</span>{" "}
        <span className={costSave >= 0 ? "text-emerald-300" : "text-rose-300"}>({pct(costSave)} {costSave >= 0 ? "cheaper" : "more"})</span>
      </span>
      <span>
        Latency <span className="font-mono text-slate-200">{fmtMs(a.trace.latency_ms)} vs {fmtMs(b.trace.latency_ms)}</span>{" "}
        <span className={latSave >= 0 ? "text-emerald-300" : "text-rose-300"}>({pct(latSave)} {latSave >= 0 ? "faster" : "slower"})</span>
      </span>
      <span>Models <span className="font-mono text-slate-200">{a.trace.models.length} vs {b.trace.models.length}</span></span>
    </div>
  );
}

function PipelineModal({ turn, state, base, onClose }: {
  turn: Turn; state: RunState; base?: RunState; onClose: () => void;
}) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => { window.removeEventListener("keydown", onKey); document.body.style.overflow = prev; };
  }, [onClose]);
  return (
    <div className="fixed inset-0 z-40 flex items-stretch sm:items-center justify-center sm:p-6" role="dialog" aria-modal="true">
      <div className="absolute inset-0 bg-[var(--overlay)] backdrop-blur-sm" onClick={onClose} />
      <div className="relative w-full sm:max-w-[1300px] max-h-full sm:max-h-[92vh] overflow-y-auto sm:rounded-2xl bg-[var(--bg)] ring-1 ring-slate-800 shadow-2xl">
        <div className="sticky top-0 z-10 flex items-center gap-3 px-4 py-3 border-b border-slate-800 bg-[var(--header)] backdrop-blur">
          <Network size={16} className="text-cyan-300 shrink-0" />
          <div className="min-w-0">
            <div className="text-sm font-semibold">How this answer was produced</div>
            <div className="text-xs text-slate-400 truncate">{turn.query || "(media)"}</div>
          </div>
          <button onClick={onClose} aria-label="Close" className="ml-auto p-1.5 rounded-lg text-slate-400 hover:text-slate-100 hover:bg-slate-800">
            <X size={18} />
          </button>
        </div>
        <div className="p-3 sm:p-4">
          {base ? (
            <div className="grid lg:grid-cols-2 gap-4">
              <div className="min-w-0">
                <div className="mb-2 text-sm font-semibold text-cyan-300">{turn.strategyLabel}</div>
                <RunPanel state={state} compact hideAnswer />
              </div>
              <div className="min-w-0">
                <div className="mb-2 text-sm font-semibold text-slate-300">{turn.baseLabel}</div>
                <RunPanel state={base} compact hideAnswer />
              </div>
            </div>
          ) : <RunPanel state={state} hideAnswer />}
        </div>
      </div>
    </div>
  );
}
