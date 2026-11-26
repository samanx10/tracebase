/** Shapes returned by the Tracebase API (api/app/agents.py, api/app/runs.py). */

export type RunStatus = "queued" | "running" | "succeeded" | "failed" | "cancelled";

export type Agent = {
  id: string;
  slug: string;
  name: string;
  live_version: number | null;
  model: string | null;
  tools: string[] | null;
  run_count: number;
  last_run_at: string | null;
  sample_ticket?: string;
};

export type RunSummary = {
  id: string;
  status: RunStatus;
  agent_id: string;
  agent_name: string;
  version: number;
  model: string;
  input: { ticket: string };
  output: Record<string, unknown> | null;
  error_code: string | null;
  error_message: string | null;
  input_tokens: number;
  output_tokens: number;
  /** null = a model in the run has no price: unknown, not free. */
  cost_usd: number | null;
  created_at: string;
  duration_ms: number | null;
};

export type Span = {
  id: string;
  parent_id: string | null;
  seq: number;
  kind: "agent" | "llm" | "tool";
  name: string;
  status: "running" | "ok" | "error";
  duration_ms: number | null;
  offset_ms: number;
  input: unknown;
  output: unknown;
  attrs: Record<string, unknown>;
  input_tokens: number | null;
  output_tokens: number | null;
  cost_usd: number | null;
};

export type RunDetail = RunSummary & { spans: Span[] };

export const isActive = (status: RunStatus) => status === "queued" || status === "running";
