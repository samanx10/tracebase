import Link from "next/link";

import { loadSampleAgent } from "@/app/app/run-actions";
import { RunForm } from "@/components/app/RunForm";
import { StatusChip } from "@/components/app/StatusChip";
import { apiGet } from "@/lib/api";
import { formatCount, formatDuration, formatUsd } from "@/lib/format";
import { product } from "@/lib/product";
import type { Agent, RunSummary } from "@/lib/runs";
import type { CurrentUser } from "@/lib/session";

const SAMPLE_TICKET =
  "I can't connect to the VPN since this morning. It says authentication failed. I'm working from home and can't reach the file server.";

/** Tracebase's /app body (kit contract): agents, a run form each, and recent runs. */
export async function WorkspaceHome({ user }: { user: CurrentUser; sampleRequested: boolean }) {
  const [agents, runs] = await Promise.all([
    apiGet<{ agents: Agent[] }>("/agents"),
    apiGet<{ runs: RunSummary[] }>("/runs?limit=10"),
  ]);

  if (!agents.ok) return <ApiDown error={agents.error} status={agents.status} />;

  if (agents.data.agents.length === 0) {
    return (
      <section aria-labelledby="empty-title" className="rounded-md border border-dashed border-line px-6 py-12 text-center">
        <h2 id="empty-title" className="text-lg font-semibold text-fg">
          {product.emptyState.title}
        </h2>
        <p className="mx-auto mt-2 max-w-md text-sm text-muted">{product.emptyState.description}</p>
        <form action={loadSampleAgent} className="mt-6">
          <button
            type="submit"
            className="inline-flex h-11 items-center rounded-sm bg-accent px-4 text-sm font-medium text-on-accent transition-colors duration-150 hover:bg-fg"
          >
            {product.emptyState.action}
          </button>
        </form>
        {user.isDemo ? <p className="mt-3 text-xs text-muted">Demo sessions can start 5 runs.</p> : null}
      </section>
    );
  }

  return (
    <div className="flex flex-col gap-10">
      <section aria-labelledby="agents-title" className="flex flex-col gap-4">
        <h2 id="agents-title" className="text-sm font-medium text-fg">
          Agents
        </h2>
        {agents.data.agents.map((agent) => (
          <article key={agent.id} className="rounded-md border border-line bg-surface p-5">
            <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
              <h3 className="font-medium text-fg">{agent.name}</h3>
              <span className="font-mono text-xs text-muted">
                v{agent.live_version} · {agent.model} · {(agent.tools ?? []).join(", ") || "no tools"}
              </span>
              <span className="ml-auto text-xs text-muted">{formatCount(agent.run_count)} runs</span>
            </div>
            <div className="mt-4">
              <RunForm agentId={agent.id} defaultTicket={SAMPLE_TICKET} />
            </div>
          </article>
        ))}
      </section>

      <section aria-labelledby="runs-title">
        <h2 id="runs-title" className="mb-3 text-sm font-medium text-fg">
          Recent runs
        </h2>
        {runs.ok && runs.data.runs.length > 0 ? (
          <div className="overflow-x-auto rounded-md border border-line">
            <table className="w-full min-w-[40rem] text-left text-sm">
              <thead className="text-xs text-muted">
                <tr className="border-b border-line">
                  <th className="px-4 py-2 font-normal">Run</th>
                  <th className="px-4 py-2 font-normal">Status</th>
                  <th className="px-4 py-2 font-normal">Agent</th>
                  <th className="px-4 py-2 text-right font-normal">Duration</th>
                  <th className="px-4 py-2 text-right font-normal">Tokens</th>
                  <th className="px-4 py-2 text-right font-normal">Cost</th>
                </tr>
              </thead>
              <tbody className="font-mono text-xs">
                {runs.data.runs.map((run) => (
                  <tr key={run.id} className="border-b border-line last:border-b-0">
                    <td className="px-4 py-2.5">
                      <Link href={`/app/runs/${run.id}`} className="text-fg underline-offset-4 hover:underline">
                        {run.id}
                      </Link>
                    </td>
                    <td className="px-4 py-2.5">
                      <StatusChip status={run.status} />
                    </td>
                    <td className="px-4 py-2.5 text-muted">
                      {run.agent_name} v{run.version}
                    </td>
                    <td className="px-4 py-2.5 text-right text-muted">
                      {run.duration_ms === null ? "—" : formatDuration(run.duration_ms)}
                    </td>
                    <td className="px-4 py-2.5 text-right text-muted">
                      {formatCount(run.input_tokens + run.output_tokens)}
                    </td>
                    <td className="px-4 py-2.5 text-right text-muted">
                      {run.cost_usd === null ? "unknown" : formatUsd(run.cost_usd)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="text-sm text-muted">No runs yet. Start one above.</p>
        )}
      </section>
    </div>
  );
}

function ApiDown({ error, status }: { error: string; status: number | null }) {
  return (
    <section className="rounded-md border border-line p-5">
      <h2 className="text-sm font-medium text-fg">The API isn&apos;t reachable</h2>
      <p className="mt-2 text-sm text-muted">
        {error}
        {status ? ` (${status})` : ""}. Start it in <code className="font-mono text-xs text-fg">api/</code> with{" "}
        <code className="font-mono text-xs text-fg">uv run python -m app.serve</code>.
      </p>
    </section>
  );
}
