import { useEffect, useState } from "react";
import { Activity, BarChart3, Github, Network, PlayCircle } from "lucide-react";
import { getJSON } from "./api";
import Architecture from "./pages/Architecture";
import Benchmark from "./pages/Benchmark";
import Dashboard from "./pages/Dashboard";
import Playground from "./pages/Playground";

const TABS = [
  { id: "playground", label: "Playground", icon: PlayCircle },
  { id: "dashboard", label: "Dashboard", icon: Activity },
  { id: "benchmark", label: "Benchmark", icon: BarChart3 },
  { id: "architecture", label: "Architecture", icon: Network },
] as const;
type Tab = (typeof TABS)[number]["id"];

export default function App() {
  const initial = (location.hash.slice(1) as Tab) || "playground";
  const [tab, setTab] = useState<Tab>(TABS.some((t) => t.id === initial) ? initial : "playground");
  const [providers, setProviders] = useState<Record<string, boolean> | null>(null);

  useEffect(() => { location.hash = tab; }, [tab]);
  useEffect(() => { getJSON<any>("/api/health").then((h) => setProviders(h.providers)).catch(() => setProviders(null)); }, []);

  return (
    <div className="min-h-full bg-grid">
      <header className="sticky top-0 z-20 border-b border-slate-800/80 bg-[#070b16]/85 backdrop-blur">
        <div className="max-w-[1400px] mx-auto px-4 h-14 flex items-center gap-4">
          <div className="flex items-center gap-2">
            <img src="/favicon.svg" className="w-7 h-7" alt="" />
            <div className="leading-tight">
              <div className="font-semibold tracking-tight">NeuroRoute</div>
              <div className="text-[10.5px] text-slate-500 -mt-0.5 hidden sm:block">Self-optimizing AI inference</div>
            </div>
          </div>
          <nav className="flex gap-1 ml-2 overflow-x-auto">
            {TABS.map((t) => (
              <button key={t.id} onClick={() => setTab(t.id)}
                className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-sm whitespace-nowrap transition ${tab === t.id ? "bg-slate-800 text-white" : "text-slate-400 hover:text-slate-200"}`}>
                <t.icon size={15} /> <span className="hidden sm:inline">{t.label}</span>
              </button>
            ))}
          </nav>
          <div className="ml-auto flex items-center gap-3">
            {providers && (
              <div className="hidden md:flex items-center gap-2 text-[11px] text-slate-400">
                {Object.entries(providers).map(([p, ok]) => (
                  <span key={p} className="inline-flex items-center gap-1">
                    <span className={`w-1.5 h-1.5 rounded-full ${ok ? "bg-emerald-400" : "bg-rose-500"}`} />{p}
                  </span>
                ))}
              </div>
            )}
            <a href="https://github.com/Tejprakash01/NeuroRoute" target="_blank" rel="noreferrer" className="text-slate-400 hover:text-slate-200" title="Source"><Github size={18} /></a>
          </div>
        </div>
      </header>
      <main className="max-w-[1400px] mx-auto px-4 py-5">
        {tab === "playground" && <Playground />}
        {tab === "dashboard" && <Dashboard />}
        {tab === "benchmark" && <Benchmark />}
        {tab === "architecture" && <Architecture />}
      </main>
    </div>
  );
}
