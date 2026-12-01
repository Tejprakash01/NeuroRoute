import { useCallback, useRef, useState } from "react";
import { streamRoute } from "./api";
import type { RunRequest, RunState } from "./types";

const EMPTY: RunState = { status: "idle", nodes: {}, order: [], confidences: [], escalations: [] };

export function reduce(s: RunState, ev: any): RunState {
  switch (ev.type) {
    case "start":
      return { ...s, strategyLabel: ev.strategy_label };
    case "node_start":
    case "node_end": {
      const n = ev.node;
      const exists = !!s.nodes[n.id];
      return {
        ...s,
        nodes: { ...s.nodes, [n.id]: { ...(s.nodes[n.id] ?? {}), ...n } },
        order: exists ? s.order : [...s.order, n.id],
      };
    }
    case "analysis":
      return { ...s, analysis: ev.analysis };
    case "route":
      return { ...s, route: ev };
    case "transcript":
      return { ...s, transcript: ev.text };
    case "confidence":
      return { ...s, confidences: [...s.confidences, ev] };
    case "escalate":
      return { ...s, escalations: [...s.escalations, ev] };
    case "final":
      return { ...s, status: "done", trace: ev.trace };
    case "error":
      return { ...s, status: "error", error: ev.message };
    default:
      return s;
  }
}

export function useRun() {
  const [state, setState] = useState<RunState>(EMPTY);
  const abort = useRef<AbortController | null>(null);

  const start = useCallback(async (req: RunRequest) => {
    abort.current?.abort();
    const ac = new AbortController();
    abort.current = ac;
    setState({ ...EMPTY, status: "running", startedAt: performance.now() });
    try {
      await streamRoute(req, (ev) => setState((s) => reduce(s, ev)), ac.signal);
      setState((s) => (s.status === "running" ? { ...s, status: "error", error: "stream ended unexpectedly" } : s));
    } catch (e: any) {
      if (e?.name !== "AbortError") setState((s) => ({ ...s, status: "error", error: String(e?.message ?? e) }));
    }
  }, []);

  const reset = useCallback(() => {
    abort.current?.abort();
    setState(EMPTY);
  }, []);

  return { state, start, reset };
}
