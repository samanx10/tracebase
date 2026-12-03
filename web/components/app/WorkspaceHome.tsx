import { ArrowUpRight, Sparkles } from "lucide-react";
import Link from "next/link";

import { loadSampleAgent } from "@/app/app/run-actions";
import { EmptyState, PageHeader, Section, StatStrip } from "@/components/app/PageParts";
import { RunForm } from "@/components/app/RunForm";
import { RunsTable } from "@/components/app/RunsTable";
import { LiveStatus, Tag } from "@/components/app/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { apiGet } from "@/lib/api";
import { formatCount, formatCost } from "@/lib/format";
import { product } from "@/lib/product";
import type { VersionMetrics } from "@/lib/release";
import type { Agent, RunSummary } from "@/lib/runs";
import type { CurrentUser } from "@/lib/session";

const SAMPLE_TICKET =
  "I can't connect to the VPN since this morning. It says authentication failed. I'm working from home and can't reach the file server.";

/** Tracebase's /app page (kit contract): header, 30-day numbers, agents with a run form, recent runs. */
export async function WorkspaceHome({ user }: { user: CurrentUser; sampleRequested: boolean }) {
  const [agents, runs, metrics] = await Promise.all([
    apiGet<{ agents: Agent[] }>("/agents"),
    apiGet<{ runs: RunSummary[] }>("/runs?limit=8"),
    apiGet<{ versions: VersionMetrics[] }>("/metrics?days=30"),
  ]);

  const header = (
    <PageHeader
      eyebrow={user.isDemo ? <Tag>Demo · resets nightly</Tag> : null}
      title={greeting(user)}
      tone="Every step recorded."
      description="Run an agent on a ticket, open the trace, keep good and bad answers as cases, and ship the next version only when it passes."
    />
  );

  if (!agents.ok) {
    return (
      <>
        {header}
        <ApiDown error={agents.error} status={agents.status} />
      </>
    );
  }

  if (agents.data.agents.length === 0) {
    return (
      <>
        {header}
        <EmptyState
          icon={<Sparkles />}
          title={product.emptyState.title}
          description={
            <>
              {product.emptyState.description}
              {user.isDemo ? " Demo sessions can start 5 runs." : null}
            </>
          }
          action={
            <form action={loadSampleAgent}>
              <Button type="submit" variant="primary">
                {product.emptyState.action}
                <ArrowUpRight />
              </Button>
            </form>
          }
        />
      </>
    );
  }

  return (
    <>
      {header}
      {metrics.ok ? <Totals rows={metrics.data.versions} /> : null}

      <Section title="Agents" description="Each runs its live version. Open one to change it, eval it and promote.">
        <div className="flex flex-col gap-4">
          {agents.data.agents.map((agent) => (
            <Card key={agent.id} className="gap-5">
              <CardHeader>
                <CardTitle className="flex items-center gap-2.5 text-base">
                  {agent.name}
                  <LiveStatus />
                </CardTitle>
                <CardDescription className="font-mono text-xs">
                  v{agent.live_version} · {agent.model} · {(agent.tools ?? []).join(", ") || "no tools"} ·{" "}
                  {formatCount(agent.run_count)} runs
                </CardDescription>
                <CardAction>
                  <Button asChild variant="secondary" size="sm">
                    <Link href={`/app/agents/${agent.id}`}>
                      Versions and evals
                      <ArrowUpRight />
                    </Link>
                  </Button>
                </CardAction>
              </CardHeader>
              <CardContent>
                <RunForm agentId={agent.id} defaultTicket={SAMPLE_TICKET} />
              </CardContent>
            </Card>
          ))}
        </div>
      </Section>

      <Section title="Recent runs" description="Real traffic only. Eval runs live on their eval's page.">
        {runs.ok && runs.data.runs.length > 0 ? (
          <RunsTable runs={runs.data.runs} />
        ) : (
          <p className="text-sm text-muted">No runs yet. Start one above.</p>
        )}
      </Section>
    </>
  );
}

function Totals({ rows }: { rows: VersionMetrics[] }) {
  const total = rows.reduce((n, r) => n + r.runs, 0);
  const succeeded = rows.reduce((n, r) => n + r.succeeded, 0);
  const finished = rows.reduce((n, r) => n + r.succeeded + r.failed, 0);
  const tokens = rows.reduce((n, r) => n + Math.round(r.avg_tokens * r.runs), 0);
  const cost = rows.some((r) => r.cost_usd === null) ? null : rows.reduce((n, r) => n + (r.cost_usd ?? 0), 0);
  return (
    <StatStrip
      className="border-t border-line py-8"
      stats={[
        { label: "Runs", hint: "30 days", value: formatCount(total) },
        { label: "Succeeded", value: finished ? `${Math.round((succeeded / finished) * 100)}%` : "—" },
        { label: "Tokens", value: formatCount(tokens) },
        { label: "Cost", value: formatCost(cost) },
      ]}
    />
  );
}

function greeting(user: CurrentUser): string {
  if (user.isDemo) return "Welcome to the demo.";
  const first = user.name.split(/\s+/)[0];
  return first ? `Welcome back, ${first}.` : "Welcome back.";
}

function ApiDown({ error, status }: { error: string; status: number | null }) {
  return (
    <Card className="border-fail/30">
      <CardHeader>
        <CardTitle>The API isn&apos;t reachable</CardTitle>
        <CardDescription>
          {error}
          {status ? ` (${status})` : ""}. Start it in <code className="font-mono text-xs text-fg">api/</code> with{" "}
          <code className="font-mono text-xs text-fg">uv run python -m app.serve</code>.
        </CardDescription>
      </CardHeader>
    </Card>
  );
}

export function WorkspaceHomeSkeleton() {
  return (
    <div aria-hidden="true" className="flex flex-col gap-8">
      <div className="flex flex-col gap-3">
        <Skeleton className="h-8 w-72" />
        <Skeleton className="h-8 w-56" />
        <Skeleton className="h-4 w-96 max-w-full" />
      </div>
      <Skeleton className="h-16 w-full" />
      <Skeleton className="h-56 w-full rounded-xl" />
    </div>
  );
}
