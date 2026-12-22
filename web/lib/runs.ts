/** Shapes returned by the Tracebase API (api/app/agents.py, api/app/runs.py). */

export type RunStatus = "queued" | "running" | "waiting_approval" | "succeeded" | "failed" | "cancelled";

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
  version_id: string;
  /** Set when an eval made this run; such runs aren't traffic. */
  eval_id: string | null;
  version: number;
  /** As stored on the version; legacy names (`fake-triage`) included. */
  model: string;
  /** Provider that served the run; null for runs from before provider-neutral models. */
  provider: string | null;
  /** Which key paid: null for offline models or a run that failed before finding one. */
  key_scope: "workspace" | "personal" | "server" | null;
  input: { ticket: string };
  output: Record<string, unknown> | null;
  error_code: string | null;
  error_message: string | null;
  input_tokens: number;
  output_tokens: number;
  /** null = a model in the run has no price: unknown, not free. */
  cost_usd: number | null;
  created_at: string;
  /** Set once the run is claimed / finishes; duration_ms is the difference. */
  started_at: string | null;
  finished_at: string | null;
  duration_ms: number | null;
};

export type Span = {
  id: string;
  parent_id: string | null;
  seq: number;
  kind: "agent" | "llm" | "tool";
  name: string;
  status: "running" | "ok" | "error";
  started_at: string;
  ended_at: string | null;
  duration_ms: number | null;
  offset_ms: number;
  input: unknown;
  output: unknown;
  attrs: Record<string, unknown>;
  input_tokens: number | null;
  output_tokens: number | null;
  cost_usd: number | null;
};

export type PendingApproval = {
  id: string;
  run_id: string;
  agent_name: string;
  tool: string;
  args: Record<string, unknown>;
  requested_at: string;
  expires_at: string;
  /** conduit: Conduit holds the call and a person decides there; Tracebase only polls. */
  source: "tracebase" | "conduit";
  call_id: string | null;
};

export type Approval = Omit<PendingApproval, "run_id" | "agent_name"> & {
  decision: "pending" | "approved" | "denied" | "cancelled" | "expired";
  decided_at: string | null;
  decided_by: string | null;
  step: number;
  call_index: number;
  audit_id: number | null;
};

export type RunDetail = RunSummary & {
  saved_case_id: string | null;
  spans: Span[];
  approvals: Approval[];
  can_review: boolean;
  /** The project's Conduit web origin, for approval and audit links. */
  conduit_web_url: string | null;
};

export const isActive = (status: RunStatus) => status === "queued" || status === "running" || status === "waiting_approval";
