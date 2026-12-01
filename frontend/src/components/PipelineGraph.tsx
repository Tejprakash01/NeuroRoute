import { useEffect, useMemo, useRef, useState } from "react";
import {
  Background, Handle, MarkerType, Position, ReactFlow, ReactFlowProvider, useReactFlow,
  type Edge, type Node, type NodeProps,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import type { NodeRec } from "../types";
import { KIND_STYLE, LEVEL_COLOR, LEVEL_SHORT, fmtCost, fmtMs, kindIcon } from "./ui";

const W = 196;
const H = 78;
const GAP_X = 52;
const GAP_Y = 22;

type NRData = { rec: NodeRec; vertical: boolean };

function NRNode({ data }: NodeProps<Node<NRData>>) {
  const n = data.rec;
  const [tgt, src] = data.vertical ? [Position.Top, Position.Bottom] : [Position.Left, Position.Right];
  const st = KIND_STYLE[n.kind] ?? KIND_STYLE.generate;
  const Icon = kindIcon(n.kind, n.id);
  const dur = n.end != null ? n.end - n.start : undefined;
  const border =
    n.status === "error" ? "#f43f5e" : n.status === "running" ? st.color : n.status === "done" ? `${st.color}99` : "var(--edge-idle)";
  return (
    <div
      className={`rounded-xl px-3 py-2 text-left ${n.status === "running" ? "node-running" : ""}`}
      style={{ width: W, height: H, background: "var(--node-bg)", border: `1.5px solid ${border}`, opacity: n.status === "pending" || n.status === "skipped" ? 0.5 : 1 }}
    >
      <Handle type="target" position={tgt} style={{ background: "var(--edge)", border: 0, width: 6, height: 6 }} />
      <div className="flex items-center gap-1.5">
        <Icon size={14} color={st.color} />
        <span className="text-[12.5px] font-semibold text-slate-100 truncate">{n.label}</span>
        {n.level != null && n.level >= 0 && (
          <span className="ml-auto text-[9.5px] font-mono px-1 rounded" style={{ color: LEVEL_COLOR[n.level], background: `color-mix(in srgb, ${LEVEL_COLOR[n.level]} 12%, transparent)` }}>
            {LEVEL_SHORT[n.level]}
          </span>
        )}
      </div>
      <div className="text-[10.5px] font-mono text-slate-400 truncate mt-0.5">{n.model ?? " "}</div>
      <div className="flex items-center justify-between mt-1 text-[10.5px] font-mono">
        <span className={n.status === "error" ? "text-rose-400" : "text-slate-300"}>
          {n.status === "running" ? "running…" : n.status === "error" ? "failed" : n.status === "skipped" ? "cut off (too slow)" : fmtMs(dur)}
        </span>
        <span className="text-slate-500">{n.cost ? fmtCost(n.cost) : ""}</span>
      </div>
      <Handle type="source" position={src} style={{ background: "var(--edge)", border: 0, width: 6, height: 6 }} />
    </div>
  );
}

const nodeTypes = { nr: NRNode };

/** Layered layout: each node sits one layer after its deepest parent. Horizontal on wide screens,
 *  top-to-bottom on narrow ones so nodes stay readable on phones. */
function layout(recs: NodeRec[], vertical: boolean) {
  const byId = Object.fromEntries(recs.map((r) => [r.id, r]));
  const depth: Record<string, number> = {};
  const d = (id: string, seen = new Set<string>()): number => {
    if (depth[id] != null) return depth[id];
    if (seen.has(id)) return 0;
    seen.add(id);
    const r = byId[id];
    const parents = (r?.deps ?? []).filter((p) => byId[p]);
    depth[id] = parents.length ? Math.max(...parents.map((p) => d(p, seen))) + 1 : 0;
    return depth[id];
  };
  recs.forEach((r) => d(r.id));
  const cols: Record<number, string[]> = {};
  recs.forEach((r) => (cols[depth[r.id]] ??= []).push(r.id));
  const pos: Record<string, { x: number; y: number }> = {};
  Object.entries(cols).forEach(([c, ids]) => {
    ids.forEach((id, i) => {
      const along = Number(c), across = i - (ids.length - 1) / 2;
      pos[id] = vertical
        ? { x: across * (W + 16), y: along * (H + 34) }
        : { x: along * (W + GAP_X), y: across * (H + GAP_Y) };
    });
  });
  return { pos, layers: Object.keys(cols).length, width: Math.max(...Object.values(cols).map((c) => c.length)) };
}

function Inner({ nodes: recs, vertical }: { nodes: NodeRec[]; vertical: boolean }) {
  const rf = useReactFlow();
  const { nodes, edges } = useMemo(() => {
    const { pos } = layout(recs, vertical);
    const ids = new Set(recs.map((r) => r.id));
    const nodes: Node<NRData>[] = recs.map((r) => ({
      id: r.id, type: "nr", position: pos[r.id], data: { rec: r, vertical }, draggable: false,
    }));
    const edges: Edge[] = [];
    recs.forEach((r) =>
      r.deps.filter((p) => ids.has(p)).forEach((p) => {
        const esc = r.edge === "escalate";
        const color = esc ? "var(--lvl-tool)" : r.status === "pending" ? "var(--edge-idle)" : "var(--edge)";
        edges.push({
          id: `${p}->${r.id}`, source: p, target: r.id, animated: r.status === "running" || esc,
          label: esc ? "escalate" : undefined,
          labelStyle: { fill: "var(--lvl-tool)", fontWeight: 600 }, labelBgStyle: { fill: "var(--node-bg)" },
          style: { stroke: color, strokeWidth: esc ? 2 : 1.5, strokeDasharray: esc ? "6 4" : undefined },
          markerEnd: { type: MarkerType.ArrowClosed, color, width: 14, height: 14 },
        });
      }),
    );
    return { nodes, edges };
  }, [recs, vertical]);

  useEffect(() => {
    const t = setTimeout(() => rf.fitView({ padding: 0.15, duration: 250, maxZoom: 1.05 }), 30);
    return () => clearTimeout(t);
  }, [recs.length, rf, vertical]);

  return (
    <ReactFlow
      nodes={nodes} edges={edges} nodeTypes={nodeTypes} fitView proOptions={{ hideAttribution: true }}
      nodesConnectable={false} elementsSelectable={false} panOnScroll={false} zoomOnScroll={false}
      minZoom={0.3} maxZoom={1.5}
    >
      <Background color="var(--flow-dot)" gap={20} size={1} />
    </ReactFlow>
  );
}

export default function PipelineGraph({ nodes, height = 320 }: { nodes: NodeRec[]; height?: number }) {
  const box = useRef<HTMLDivElement>(null);
  const [vertical, setVertical] = useState(false);
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => setVertical(e.contentRect.width < 560));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  // vertical graphs grow downwards instead of shrinking to fit
  const h = vertical && nodes.length ? Math.max(height, layout(nodes, true).layers * (H + 34) + 40) : height;
  return (
    <div ref={box} style={{ height: h }} className="w-full rounded-xl overflow-hidden bg-[var(--graph-bg)] border border-slate-800">
      {nodes.length === 0 ? (
        <div className="h-full grid place-items-center text-sm text-slate-500">
          The computation graph for your request will be built here, live.
        </div>
      ) : (
        <ReactFlowProvider>
          <Inner nodes={nodes} vertical={vertical} />
        </ReactFlowProvider>
      )}
    </div>
  );
}
