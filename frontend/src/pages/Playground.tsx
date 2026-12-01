import { useEffect, useRef, useState } from "react";
import { GitCompare, ImagePlus, Mic, Play, Square, X, Zap } from "lucide-react";
import { compressImage, fileToDataURL, postJSON } from "../api";
import RunPanel from "../components/RunPanel";
import { Badge, Card, LEVEL_SHORT, LEVEL_TONE, fmtCost, fmtMs } from "../components/ui";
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
  const recRef = useRef<MediaRecorder | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const audioFileRef = useRef<HTMLInputElement>(null);
  const main = useRun();
  const base = useRun();

  // live, classifier-only route prediction while typing
  useEffect(() => {
    if (!query.trim()) return setPreview(null);
    const id = setTimeout(() => {
      postJSON<Analysis>("/api/estimate", { query, has_image: !!image }).then(setPreview).catch(() => {});
    }, 250);
    return () => clearTimeout(id);
  }, [query, image]);

  const run = () => {
    if (!query.trim() && !image && !audio) return;
    const req = { query, image, audio, mode, force_level: force === "auto" ? null : force };
    main.start({ ...req, strategy: compare ? "adaptive" : strategy });
    if (compare) base.start({ ...req, strategy: baseline, force_level: null });
    else base.reset();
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

  const busy = main.state.status === "running" || base.state.status === "running";

  return (
    <div className="space-y-4">
      <Card className="p-4">
        <div className="flex flex-col gap-3">
          <div className="relative">
            <textarea
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) run(); }}
              placeholder="Ask anything — NeuroRoute designs a computational pathway for this specific input…"
              rows={3}
              className="w-full resize-none rounded-xl bg-slate-950/70 border border-slate-800 focus:border-cyan-500/60 focus:outline-none px-4 py-3 text-[15px] placeholder:text-slate-600"
            />
            {preview && (
              <div className="absolute right-3 bottom-3 flex items-center gap-1.5 text-[11px] text-slate-400 bg-slate-950/90 rounded-md px-2 py-1">
                <Zap size={12} className="text-cyan-400" /> predicted:
                <Badge tone="cyan">{preview.category_label}</Badge>
                <Badge tone={LEVEL_TONE[preview.suggested_level]}>{LEVEL_SHORT[preview.suggested_level]}</Badge>
              </div>
            )}
          </div>

          {(image || audio) && (
            <div className="flex gap-3 items-center">
              {image && (
                <div className="relative">
                  <img src={image} className="h-16 rounded-lg border border-slate-700" />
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

          <div className="flex flex-wrap items-center gap-2">
            <input ref={fileRef} type="file" accept="image/*" hidden onChange={async (e) => {
              const f = e.target.files?.[0]; if (f) setImage(await compressImage(f)); e.target.value = "";
            }} />
            <input ref={audioFileRef} type="file" accept="audio/*" hidden onChange={async (e) => {
              const f = e.target.files?.[0]; if (f) setAudio(await fileToDataURL(f)); e.target.value = "";
            }} />
            <button onClick={() => fileRef.current?.click()} className="btn-ghost inline-flex items-center gap-1.5 text-xs text-slate-300 px-2.5 py-1.5 rounded-lg ring-1 ring-slate-800 hover:bg-slate-800">
              <ImagePlus size={14} /> Image
            </button>
            <button onClick={toggleRecord} onContextMenu={(e) => { e.preventDefault(); audioFileRef.current?.click(); }}
              title="Click to record · right-click to upload a file"
              className={`inline-flex items-center gap-1.5 text-xs px-2.5 py-1.5 rounded-lg ring-1 ${recording ? "ring-rose-500 text-rose-300 bg-rose-500/10" : "ring-slate-800 text-slate-300 hover:bg-slate-800"}`}>
              {recording ? <Square size={14} /> : <Mic size={14} />} {recording ? "Stop" : "Voice"}
            </button>

            <div className="h-5 w-px bg-slate-800 mx-1" />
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

            <button onClick={run} disabled={busy}
              className="ml-auto inline-flex items-center gap-2 rounded-lg bg-cyan-500 hover:bg-cyan-400 disabled:opacity-50 text-slate-950 font-semibold text-sm px-4 py-2">
              <Play size={15} /> {busy ? "Running…" : "Run"}
              <kbd className="hidden sm:inline text-[10px] font-mono opacity-60">Ctrl ⏎</kbd>
            </button>
          </div>

          <div className="flex flex-wrap gap-x-4 gap-y-2 pt-1">
            {EXAMPLES.map((g) => (
              <div key={g.group} className="flex items-center gap-1.5 flex-wrap">
                <Badge tone={g.tone}>{g.group}</Badge>
                {g.items.map((q) => (
                  <button key={q} onClick={() => setQuery(q)} title={q}
                    className="text-xs text-slate-400 hover:text-slate-100 max-w-[260px] truncate underline decoration-slate-700 underline-offset-2">
                    {q}
                  </button>
                ))}
              </div>
            ))}
          </div>
        </div>
      </Card>

      {compare && (main.state.status !== "idle" || base.state.status !== "idle") ? (
        <>
          <CompareSummary a={main.state} b={base.state} />
          <div className="grid lg:grid-cols-2 gap-4">
            <div>
              <div className="mb-2 text-sm font-semibold text-cyan-300">NeuroRoute (adaptive)</div>
              <RunPanel state={main.state} compact />
            </div>
            <div>
              <div className="mb-2 text-sm font-semibold text-slate-300">{STRATEGIES.find((s) => s.id === baseline)?.label}</div>
              <RunPanel state={base.state} compact />
            </div>
          </div>
        </>
      ) : main.state.status !== "idle" ? (
        <RunPanel state={main.state} />
      ) : (
        <Card className="p-8 text-center text-slate-500 text-sm">
          Pick an example or type a question. Try <span className="text-slate-300">Compare</span> to race NeuroRoute against a fixed pipeline on the same input.
        </Card>
      )}
    </div>
  );
}

function CompareSummary({ a, b }: { a: RunState; b: RunState }) {
  if (!a.trace || !b.trace) return null;
  const costSave = b.trace.cost > 0 ? 1 - a.trace.cost / b.trace.cost : 0;
  const latSave = 1 - a.trace.latency_ms / b.trace.latency_ms;
  const pct = (v: number) => `${v >= 0 ? "" : "+"}${Math.abs(v * 100).toFixed(0)}%`;
  return (
    <Card className="p-4 flex flex-wrap gap-6 items-center">
      <div className="text-sm text-slate-300">Same input, two strategies:</div>
      <div>
        <div className="text-[11px] uppercase tracking-wider text-slate-500">Cost</div>
        <div className="font-mono text-sm">{fmtCost(a.trace.cost)} vs {fmtCost(b.trace.cost)}{" "}
          <span className={costSave >= 0 ? "text-emerald-300" : "text-rose-300"}>({pct(costSave)} {costSave >= 0 ? "cheaper" : "more"})</span></div>
      </div>
      <div>
        <div className="text-[11px] uppercase tracking-wider text-slate-500">Latency</div>
        <div className="font-mono text-sm">{fmtMs(a.trace.latency_ms)} vs {fmtMs(b.trace.latency_ms)}{" "}
          <span className={latSave >= 0 ? "text-emerald-300" : "text-rose-300"}>({pct(latSave)} {latSave >= 0 ? "faster" : "slower"})</span></div>
      </div>
      <div>
        <div className="text-[11px] uppercase tracking-wider text-slate-500">Models used</div>
        <div className="font-mono text-sm">{a.trace.models.length} vs {b.trace.models.length}</div>
      </div>
    </Card>
  );
}
