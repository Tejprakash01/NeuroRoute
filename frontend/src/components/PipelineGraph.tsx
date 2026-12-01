import { useEffect, useMemo } from "react";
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

type NRData = { rec: NodeRec };

function NRNode({ data }: NodeProps<Node<NRData>>) {
  const n = data.rec;
  const st = KIND_STYLE[n.kind] ?? KIND_STYLE.generate;
  const Icon = kindIcon(n.kind, n.id);
  const dur = n.end != null ? n.end - n.start : undefined;
  const border =
    n.status === "error" ? "#f43f5e" : n.status === "running" ? st.color : n.status === "done" ? `${st.color}99` : "#334155";
  return (
    <div
      className={`rounded-xl px-3 py-2 text-left ${n.status === "running" ? "node-running" : ""}`}
      style={{ width: W, height: H, background: "#0b1222", border: `1.5px solid ${border}`, opacity: n.status === "pending" || n.status === "skipped" ? 0.5 : 1 }}
    >
      <Handle type="target" position={Position.Left} style={{ background: "#475569", border: 0, width: 6, height: 6 }} />
      <div className="flex items-center gap-1.5">
        <Icon size={14} color={st.color} />
        <span className="text-[12.5px] font-semibold text-slate-100 truncate">{n.label}</span>
        {n.level != null && n.level >= 0 && (
          <span className="ml-auto text-[9.5px] font-mono px-1 rounded" style={{ color: LEVEL_COLOR[n.level], background: `${LEVEL_COLOR[n.level]}1a` }}>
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
      <Handle type="source" position={Position.Right} style={{ background: "#475569", border: 0, width: 6, height: 6 }} />
    </div>
  );
}

const nodeTypes = { nr: NRNode };

function layout(recs: NodeRec[]) {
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
      pos[id] = { x: Number(c) * (W + GAP_X), y: (i - (ids.length - 1) / 2) * (H + GAP_Y) };
    });
  });
  return pos;
}

function Inner({ nodes: recs }: { nodes: NodeRec[] }) {
  const rf = useReactFlow();
  const { nodes, edges } = useMemo(() => {
    const pos = layout(recs);
    const ids = new Set(recs.map((r) => r.id));
    const nodes: Node<NRData>[] = recs.map((r) => ({
      id: r.id, type: "nr", position: pos[r.id], data: { rec: r }, draggable: false,
    }));
    const edges: Edge[] = [];
    recs.forEach((r) =>
      r.deps.filter((p) => ids.has(p)).forEach((p) => {
        const esc = r.edge === "escalate";
        const color = esc ? "#fbbf24" : r.status === "pending" ? "#334155" : "#64748b";
        edges.push({
          id: `${p}->${r.id}`, source: p, target: r.id, animated: r.status === "running" || esc,
          label: esc ? "escalate" : undefined,
          labelStyle: { fill: "#fbbf24", fontWeight: 600 }, labelBgStyle: { fill: "#0b1222" },
          style: { stroke: color, strokeWidth: esc ? 2 : 1.5, strokeDasharray: esc ? "6 4" : undefined },
          markerEnd: { type: MarkerType.ArrowClosed, color, width: 14, height: 14 },
        });
      }),
    );
    return { nodes, edges };
  }, [recs]);

  useEffect(() => {
    const t = setTimeout(() => rf.fitView({ padding: 0.15, duration: 250, maxZoom: 1.05 }), 30);
    return () => clearTimeout(t);
  }, [recs.length, rf]);

  return (
    <ReactFlow
      nodes={nodes} edges={edges} nodeTypes={nodeTypes} fitView proOptions={{ hideAttribution: true }}
      nodesConnectable={false} elementsSelectable={false} panOnScroll={false} zoomOnScroll={false}
      minZoom={0.3} maxZoom={1.5}
    >
      <Background color="#1e293b" gap={20} size={1} />
    </ReactFlow>
  );
}

export default function PipelineGraph({ nodes, height = 320 }: { nodes: NodeRec[]; height?: number }) {
  return (
    <div style={{ height }} className="w-full rounded-xl overflow-hidden bg-[#080d1a] border border-slate-800">
      {nodes.length === 0 ? (
        <div className="h-full grid place-items-center text-sm text-slate-500">
          The computation graph for your request will be built here, live.
        </div>
      ) : (
        <ReactFlowProvider>
          <Inner nodes={nodes} />
        </ReactFlowProvider>
      )}
    </div>
  );
}
