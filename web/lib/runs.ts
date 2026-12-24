/** Shapes returned by the Tracebase API (api/app/agents.py, api/app/runs.py). */

export type RunStatus = "queued" | "running" | "waiting_approval" | "succeeded" | "failed" | "cancelled";

/** A run's input as stored: `{ticket}` for text sent to a triage agent (the original
 * form), `{input}` for everything else: text, or a JSON object. */
export type RunInput = { ticket: string } | { input: string | Record<string, unknown> };
export type InputValue = string | Record<string, unknown>;

export type OutputPreset = "triage" | "text" | "json";
export type OutputSchema = { preset: "text" } | { preset: "json"; schema?: Record<string, unknown> };
export type ReleasePolicy = {
  trials: 1 | 3 | 5;
  tolerance: number;
  /** 0.15 = +15% per run. null: no limit. Missing: the server's default. */
  max_cost_increase?: number | null;
};

export type Agent = {
  id: string;
  slug: string;
  name: string;
  created_at: string;
  live_version_id: string | null;
  live_version: number | null;
  model: string | null;
  tools: string[] | null;
  run_count: number;
  last_run_at: string | null;
  case_count: number;
  sample_ticket?: string;
  /** Tolerant reads: older API builds don't send these. */
  archived_at?: string | null;
  sample_input?: InputValue | null;
  release_policy?: ReleasePolicy | null;
  template?: string | null;
  output_schema?: OutputSchema | null;
  output_preset?: OutputPreset;
  examples?: { label: string; input: string }[];
};

export type AgentsResponse = { agents: Agent[]; archived_count?: number };

/** The text or object a stored input holds. */
export function inputValue(input: RunInput | Record<string, unknown> | null | undefined): InputValue {
  if (!input) return "";
  if ("input" in input) return input.input as InputValue;
  if ("ticket" in input && typeof input.ticket === "string") return input.ticket;
  return input as Record<string, unknown>;
}

/** Input as editable text: the string itself, or an object as pretty JSON. */
export function inputText(input: RunInput | Record<string, unknown> | null | undefined): string {
  const value = inputValue(input);
  return typeof value === "string" ? value : JSON.stringify(value, null, 2);
}

/** One line for lists. */
export function inputPreview(input: RunInput | Record<string, unknown> | null | undefined, max = 120): string {
  const value = inputValue(input);
  const text = (typeof value === "string" ? value : JSON.stringify(value)).replace(/\s+/g, " ").trim();
  return text.length > max ? `${text.slice(0, max - 1)}…` : text;
}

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
  input: RunInput;
  /** An object for triage and JSON agents, a string for text agents. */
  output: unknown;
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
  /** A saved version tried on one input: not traffic. */
  playground?: boolean;
  /** Set when someone pressed Cancel and the worker hasn't stopped yet. */
  cancel_requested_at?: string | null;
};

export type RunsPage = { runs: RunSummary[]; total?: number; next_cursor?: string | null };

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
  // rejected, withdrawn and disconnected are Conduit outcomes (W9); denied is a local reviewer's.
  decision: "pending" | "approved" | "denied" | "rejected" | "cancelled" | "expired" | "withdrawn" | "disconnected";
  decided_at: string | null;
  decided_by: string | null;
  step: number;
  call_index: number;
  audit_id: number | null;
  /** Conduit holds of cancelled runs: whether Conduit confirmed the withdrawal (W9). */
  withdraw_state?: "pending" | "done" | "failed" | null;
  withdraw_error?: string | null;
  last_polled_at?: string | null;
};

export type RunDetail = RunSummary & {
  saved_case_id: string | null;
  spans: Span[];
  approvals: Approval[];
  can_review: boolean;
  /** The project's Conduit web origin, for approval and audit links. */
  conduit_web_url: string | null;
  /** Whether the run used the version that is live now (cases with recordings need that). */
  is_live_version?: boolean;
  agent_archived?: boolean;
};

export const isActive = (status: RunStatus) => status === "queued" || status === "running" || status === "waiting_approval";
