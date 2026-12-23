"use server";

import { apiGet } from "@/lib/api";
import type { EvalSummary } from "@/lib/release";
import type { Agent, RunSummary } from "@/lib/runs";
import { requireActionUser } from "@/lib/session";

export type PaletteRun = Pick<RunSummary, "id" | "status" | "agent_name" | "version" | "created_at">;
export type PaletteEval = Pick<
  EvalSummary,
  "id" | "status" | "verdict" | "candidate_version" | "baseline_version" | "created_at"
> & { agent_name: string };
export type PaletteData = { runs: PaletteRun[]; evals: PaletteEval[] } | { error: string };

/** Agents whose evals the palette lists: the most recently run few. */
const EVAL_AGENTS = 5;

/**
 * Recent runs and evals for the command palette, fetched when it opens (not on every
 * page). Reads only, as the signed-in user: the API scopes everything to their project.
 */
export async function loadPaletteData(): Promise<PaletteData> {
  const user = await requireActionUser("/app");
  if ("error" in user) return { error: user.error };
  const [runs, agents] = await Promise.all([
    apiGet<{ runs: RunSummary[] }>("/runs?limit=20"),
    apiGet<{ agents: Agent[] }>("/agents"),
  ]);
  if (!runs.ok) return { error: runs.error };
  const recent = agents.ok
    ? [...agents.data.agents]
        .sort((a, b) => (b.last_run_at ?? "").localeCompare(a.last_run_at ?? ""))
        .slice(0, EVAL_AGENTS)
    : [];
  const evalLists = await Promise.all(
    recent.map(async (agent) => {
      const result = await apiGet<{ evals: EvalSummary[] }>(`/agents/${agent.id}/evals`);
      return result.ok ? result.data.evals.slice(0, 5).map((e) => ({ ...e, agent_name: agent.name })) : [];
    }),
  );
  return {
    runs: runs.data.runs.map(({ id, status, agent_name, version, created_at }) => ({
      id,
      status,
      agent_name,
      version,
      created_at,
    })),
    evals: evalLists
      .flat()
      .sort((a, b) => b.created_at.localeCompare(a.created_at))
      .slice(0, 15)
      .map(({ id, status, verdict, candidate_version, baseline_version, created_at, agent_name }) => ({
        id,
        status,
        verdict,
        candidate_version,
        baseline_version,
        created_at,
        agent_name,
      })),
  };
}
