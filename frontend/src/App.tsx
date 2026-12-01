import { useEffect, useState } from "react";
import { Activity, BarChart3, Github, Menu, Moon, Network, PlayCircle, Sun, X } from "lucide-react";
import { getJSON } from "./api";
import Architecture from "./pages/Architecture";
import Benchmark from "./pages/Benchmark";
import Dashboard from "./pages/Dashboard";
import Playground from "./pages/Playground";
import { useTheme } from "./theme";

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
  const [menu, setMenu] = useState(false);
  const { theme, toggle } = useTheme();

  useEffect(() => { location.hash = tab; setMenu(false); }, [tab]);
  useEffect(() => { getJSON<any>("/api/health").then((h) => setProviders(h.providers)).catch(() => setProviders(null)); }, []);
  useEffect(() => {
    if (!menu) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setMenu(false);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [menu]);

  const status = providers && (
    <div className="flex items-center gap-2 text-[11px] text-slate-400">
      {Object.entries(providers).map(([p, ok]) => (
        <span key={p} className="inline-flex items-center gap-1">
          <span className={`w-1.5 h-1.5 rounded-full ${ok ? "bg-emerald-400" : "bg-rose-500"}`} />{p}
        </span>
      ))}
    </div>
  );

  return (
    <div className="min-h-full bg-grid">
      <header className="sticky top-0 z-30 border-b border-slate-800/80 bg-[var(--header)] backdrop-blur">
        <div className="max-w-[1400px] mx-auto px-3 sm:px-4 h-14 flex items-center gap-2 sm:gap-4">
          <button className="md:hidden -ml-1 p-2 rounded-lg text-slate-300 hover:bg-slate-800" onClick={() => setMenu(!menu)}
            aria-label={menu ? "Close menu" : "Open menu"} aria-expanded={menu}>
            {menu ? <X size={20} /> : <Menu size={20} />}
          </button>
          <div className="flex items-center gap-2 min-w-0">
            <img src="/favicon.svg" className="w-7 h-7 shrink-0" alt="" />
            <div className="leading-tight min-w-0">
              <div className="font-semibold tracking-tight">NeuroRoute</div>
              <div className="text-[10.5px] text-slate-500 -mt-0.5 hidden lg:block">Self-optimizing AI inference</div>
            </div>
          </div>
          <nav className="hidden md:flex gap-1 ml-2">
            {TABS.map((t) => (
              <button key={t.id} onClick={() => setTab(t.id)}
                className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-sm whitespace-nowrap transition ${tab === t.id ? "bg-slate-800 text-white" : "text-slate-400 hover:text-slate-200"}`}>
                <t.icon size={15} /> {t.label}
              </button>
            ))}
          </nav>
          <div className="ml-auto flex items-center gap-1 sm:gap-3">
            <div className="hidden lg:block">{status}</div>
            <button onClick={toggle} title={theme === "dark" ? "Switch to light theme" : "Switch to dark theme"}
              aria-label="Toggle theme"
              className="p-1.5 rounded-lg text-slate-400 hover:text-slate-200 hover:bg-slate-800">
              {theme === "dark" ? <Sun size={16} /> : <Moon size={16} />}
            </button>
            <a href="https://github.com/Tejprakash01/NeuroRoute" target="_blank" rel="noreferrer"
              className="p-1.5 rounded-lg text-slate-400 hover:text-slate-200 hover:bg-slate-800" title="Source"><Github size={17} /></a>
          </div>
        </div>

        {/* mobile menu */}
        {menu && (
          <div className="md:hidden border-t border-slate-800 bg-[var(--card-solid)] shadow-xl">
            <nav className="px-3 py-2 flex flex-col">
              {TABS.map((t) => (
                <button key={t.id} onClick={() => setTab(t.id)}
                  className={`flex items-center gap-3 px-3 py-3 rounded-lg text-[15px] text-left ${tab === t.id ? "bg-slate-800 text-white" : "text-slate-300 hover:bg-slate-800/60"}`}>
                  <t.icon size={18} /> {t.label}
                </button>
              ))}
            </nav>
            {status && <div className="px-6 pb-3 pt-1">{status}</div>}
          </div>
        )}
      </header>
      {menu && <div className="md:hidden fixed inset-0 z-20 bg-[var(--overlay)]" onClick={() => setMenu(false)} />}

      <main className="max-w-[1400px] mx-auto px-3 sm:px-4 py-4 sm:py-5">
        {tab === "playground" && <Playground />}
        {tab === "dashboard" && <Dashboard />}
        {tab === "benchmark" && <Benchmark />}
        {tab === "architecture" && <Architecture />}
      </main>
    </div>
  );
}
