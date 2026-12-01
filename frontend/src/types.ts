export type NodeKind =
  | "input" | "asr" | "estimator" | "tool" | "retrieval" | "vision" | "generate" | "judge"
  | "verify" | "check" | "output";

export interface NodeRec {
  id: string;
  label: string;
  kind: NodeKind;
  deps: string[];
  model?: string | null;
  level?: number | null;
  edge?: string | null;
  start: number;
  end?: number;
  status: "pending" | "running" | "done" | "error" | "skipped";
  cost?: number;
  tokens?: number;
  preview?: string;
  detail?: Record<string, unknown>;
  error?: string;
}

export interface Analysis {
  category: string;
  category_label: string;
  probs: Record<string, number>;
  confidence: number;
  complexity: number;
  risk: "low" | "medium" | "high";
  needs: Record<string, boolean>;
  kb_score: number;
  suggested_level: number;
  method: string;
  reasons: string[];
  latency_ms: number;
}

export interface RouteInfo {
  start_level: number;
  max_level: number;
  threshold: number;
  budget: { max_cost: number; max_latency_ms: number; max_level: number };
  bandit: { level: number; alpha: number; beta: number; mean: number; sample: number }[];
  plan: string;
}

export interface ConfidenceEv {
  level: number;
  score: number | null;
  signals: Record<string, number>;
  threshold: number;
  passed: boolean;
  issues: string;
}

export interface EscalationEv {
  from_level: number;
  to_level: number;
  reason: string;
  t: number;
}

export interface Citation { source: string; text: string; }

export interface Trace {
  id: string;
  query: string;
  answer: string;
  strategy: string;
  strategy_label: string;
  mode: string;
  category: string;
  category_label: string;
  risk: string;
  complexity: number;
  start_level: number;
  final_level: number;
  levels_run: number;
  confidence: number | null;
  threshold: number;
  cost: number;
  latency_ms: number;
  tokens: number;
  stop_reason: string;
  models: string[];
  nodes: NodeRec[];
  citations: Citation[];
}

export interface RunState {
  status: "idle" | "running" | "done" | "error";
  nodes: Record<string, NodeRec>;
  order: string[];
  analysis?: Analysis;
  route?: RouteInfo;
  confidences: ConfidenceEv[];
  escalations: EscalationEv[];
  transcript?: string;
  trace?: Trace;
  error?: string;
  startedAt?: number;
  strategyLabel?: string;
}

export type Mode = "eco" | "balanced" | "max";
export type Strategy = "adaptive" | "fixed_small" | "fixed_large" | "fixed_full";

export interface RunRequest {
  query: string;
  image?: string | null;
  audio?: string | null;
  mode: Mode;
  strategy: Strategy;
  force_level?: number | null;
  learn?: boolean;
  history?: { role: "user" | "assistant"; content: string }[];
}
