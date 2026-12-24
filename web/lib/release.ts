/** Shapes returned by the release-loop API (api/app/release.py, api/app/metrics.py). */

import type { Agent, OutputSchema, RunInput } from "@/lib/runs";

export const CATEGORIES = ["access", "network", "hardware", "software", "security", "other"] as const;
export type Category = (typeof CATEGORIES)[number];

export type Version = {
  id: string;
  number: number;
  model: string;
  tools: string[];
  max_steps: number;
  content_hash: string;
  system_prompt: string;
  created_at: string;
  is_live: boolean;
  output_schema?: OutputSchema | null;
  /** The version this one was edited from. */
  base_version?: number | null;
};

export type AgentDetail = Agent & {
  live_version_id: string | null;
  rollback_version: number | null;
  max_steps: number | null;
  case_count: number;
  versions: Version[];
};

export type CheckOp = "equals" | "contains" | "one_of" | "exists";
export type Check = { path: string; op: CheckOp; value?: unknown };
/** Legacy triage form, or JSON-path checks (contract K5). */
export type Expectations = {
  category?: Category;
  checks?: Check[];
  must_call?: string[];
  must_not_call?: string[];
};

export type CaseSource = "run" | "import" | "manual" | "seed";

export type EvalCase = {
  id: string;
  name: string;
  input: RunInput;
  expected: Expectations;
  source_run_id: string | null;
  source?: CaseSource;
  created_at: string;
  updated_at?: string | null;
  has_recordings?: boolean;
};

export type ImportRow = { row: number; ok: boolean; error?: string; name?: string; case_id?: string };
export type ImportReport = {
  dry_run: boolean;
  rows: number;
  valid: number;
  invalid: number;
  created: number;
  report: ImportRow[];
};

export type EvalStatus = "queued" | "running" | "done" | "error" | "cancelled";

export type EvalSummary = {
  id: string;
  agent_id: string;
  agent_name?: string;
  policy_matches?: boolean;
  suite_matches?: boolean;
  cancel_requested_at?: string | null;
  status: EvalStatus;
  verdict: "pass" | "fail" | null;
  reasons: string[];
  case_count: number;
  error_message: string | null;
  candidate_score: number | null;
  baseline_score: number | null;
  candidate_version_id: string;
  candidate_version: number;
  baseline_version_id: string;
  baseline_version: number;
  created_at: string;
  finished_at: string | null;
  promotable: boolean;
  candidate_is_live: boolean;
  promotion_used: boolean;
  trials: number;
  use_cache: boolean;
  tolerance: number;
  /** The allowed rise in mean cost per run (0.15 = +15%), or null when it wasn't limited. */
  max_cost_increase: number | null;
  /** Mean cost per trial run; null until the eval is done, or when a model has no price. */
  candidate_cost_usd: number | null;
  baseline_cost_usd: number | null;
};

export type ScoreDetail = {
  expected: string;
  got: string | null;
  run_status?: string;
  error_code?: string | null;
  /** The legacy names below, or a JSON-path check's label ("$.total equals"). */
  checks?: Partial<Record<string, boolean>>;
  missing_tools?: string[];
  forbidden_tools?: string[];
};

export type Trial = {
  trial: number;
  score: number;
  cached: boolean;
  run_id: string;
  detail: ScoreDetail;
};

export type EvalCaseResult = {
  candidate_trials: Trial[];
  baseline_trials: Trial[];
  case_id: string;
  name: string;
  expected: Expectations;
  candidate_score: number | null;
  candidate_detail: ScoreDetail | null;
  candidate_run_id: string | null;
  baseline_score: number | null;
  baseline_detail: ScoreDetail | null;
  baseline_run_id: string | null;
};

export type EvalSpend = { runs: number; cost_usd: number | null; unpriced: number; tokens: number };
export type EvalDetail = EvalSummary & { results: EvalCaseResult[]; spend?: EvalSpend };

export type Promotion = {
  id: string;
  kind: "promote" | "rollback";
  eval_id: string | null;
  created_at: string;
  from_version: number;
  to_version: number;
};

export type VersionMetrics = {
  agent_id: string;
  agent_name: string;
  version_id: string;
  version: number;
  model: string;
  is_live: boolean;
  runs: number;
  succeeded: number;
  failed: number;
  success_rate: number | null;
  p50_ms: number | null;
  p95_ms: number | null;
  avg_tokens: number;
  total_tokens: number;
  waiting: number;
  /** null = some run's cost is unknown. */
  cost_usd: number | null;
  /** What is known: the sum over priced runs, and how many runs had no price. */
  cost_known_usd?: number;
  unpriced_runs?: number;
  last_run_at: string;
};

export type DailyMetrics = { day: string; runs: number; failed: number; cost_known_usd: number; unpriced_runs: number };
export type EvalSpendRow = {
  eval_id: string;
  agent_name: string;
  created_at: string;
  runs: number;
  cost_known_usd: number;
  unpriced_runs: number;
};
export type MetricsResponse = {
  days: number;
  versions: VersionMetrics[];
  daily?: DailyMetrics[];
  evals?: EvalSpendRow[];
  eval_daily?: { day: string; evals: number; cost_known_usd: number; unpriced_runs: number }[];
};

export const isEvalActive = (status: EvalStatus) => status === "queued" || status === "running";
