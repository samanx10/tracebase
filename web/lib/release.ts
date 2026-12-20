/** Shapes returned by the release-loop API (api/app/release.py, api/app/metrics.py). */

import type { Agent } from "@/lib/runs";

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
};

export type AgentDetail = Agent & {
  live_version_id: string | null;
  rollback_version: number | null;
  max_steps: number | null;
  case_count: number;
  versions: Version[];
};

type Expectations = { category: Category; must_call?: string[]; must_not_call?: string[] };

export type EvalCase = {
  id: string;
  name: string;
  input: { ticket: string };
  expected: Expectations;
  source_run_id: string | null;
  created_at: string;
};

export type EvalStatus = "queued" | "running" | "done" | "error";

export type EvalSummary = {
  id: string;
  agent_id: string;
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
};

export type ScoreDetail = {
  expected: string;
  got: string | null;
  run_status?: string;
  error_code?: string | null;
  checks?: Partial<Record<"category_match" | "schema_valid" | "must_call" | "must_not_call", boolean>>;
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

export type EvalDetail = EvalSummary & { results: EvalCaseResult[] };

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
  last_run_at: string;
};

export const isEvalActive = (status: EvalStatus) => status === "queued" || status === "running";
