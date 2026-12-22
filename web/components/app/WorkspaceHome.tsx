import { ArrowUpRight, Sparkles } from "lucide-react";
import Link from "next/link";

import { loadSampleAgent } from "@/app/app/run-actions";
import { EmptyState, PageHeader, StatStrip } from "@/components/app/PageParts";
import { RunForm } from "@/components/app/RunForm";
import { RunsTable } from "@/components/app/RunsTable";
import { LiveStatus, Tag } from "@/components/app/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { apiGet } from "@/lib/api";
import { toolLabel } from "@/lib/conduit";
import { formatCompact, formatCost, formatCount, formatRate, formatTimestamp, plural } from "@/lib/format";
import { displayModel, parseModelRef, type ProvidersResponse } from "@/lib/models";
import { product } from "@/lib/product";
import type { VersionMetrics } from "@/lib/release";
import type { Agent, PendingApproval, RunSummary } from "@/lib/runs";
import type { CurrentUser } from "@/lib/session";

const SAMPLE_TICKET =
  "I can't connect to the VPN since this morning. It says authentication failed. I'm working from home and can't reach the file server.";

type Queue = { total: number; approvals: PendingApproval[] };
type Props = { user: CurrentUser; sampleRequested: boolean; sampleError?: boolean };

export async function WorkspaceHome({ user, sampleError }: Props) {
  const [agents, runs, metrics, queue, providers] = await Promise.all([
    apiGet<{ agents: Agent[] }>("/agents"),
    apiGet<{ runs: RunSummary[] }>("/runs?limit=8"),
    apiGet<{ versions: VersionMetrics[] }>("/metrics?days=30"),
    apiGet<Queue>("/approvals"),
    apiGet<ProvidersResponse>("/models/providers"),
  ]);
  const aliases = providers.ok ? providers.data.legacy_aliases : undefined;

  const header = (
    <PageHeader
      title="Overview"
      actions={user.isDemo ? <Tag>Demo · sample data only</Tag> : null}
    />
  );

  if (agents.ok && agents.data.agents.length === 0) {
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
              {sampleError ? <span role="alert" className="block text-danger">Couldn&apos;t load the sample. Try again.</span> : null}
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
      {queue.ok ? <ApprovalQueue {...queue.data} /> : <LoadError label="pending approvals" />}
      {metrics.ok ? <Totals rows={metrics.data.versions} /> : <LoadError label="30-day metrics" />}
      <div className="grid gap-8 border-t border-line pt-6 xl:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
        <section className="min-w-0 space-y-4">
          <h2 className="text-sm font-medium">Run an agent</h2>
          {agents.ok ? agents.data.agents.map((agent) => (
            <Card key={agent.id} className="gap-4 p-4 wrap-anywhere">
              <div className="space-y-1.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-base font-medium">{agent.name}</h3>
                  {agent.live_version !== null ? <LiveStatus /> : null}
                </div>
                <p className="font-mono text-xs leading-relaxed text-muted">
                  {agent.live_version === null ? "No live version" : `v${agent.live_version} · ${agent.model ? displayModel(agent.model, aliases) : "unknown model"}`} ·{" "}
                  {plural(agent.run_count, "run")}
                  <br />
                  {agent.tools?.join(", ") || "No tools"}
                </p>
              </div>
              {agent.live_version !== null ? (
                <RunForm
                  agentId={agent.id}
                  defaultTicket={SAMPLE_TICKET}
                  showResetExample={Boolean(
                    agent.model && parseModelRef(agent.model, aliases)?.provider === "fake" && agent.tools?.includes("reset_password"),
                  )}
                />
              ) : null}
              <Link
                href={`/app/agents/${agent.id}`}
                className="inline-flex w-fit items-center gap-1 text-13 text-muted hover:text-fg"
              >
                Versions and evals <ArrowUpRight className="size-3.5" />
              </Link>
            </Card>
          )) : <LoadError label="agents" />}
        </section>

        <section className="min-w-0 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-sm font-medium">Recent runs</h2>
            <span className="text-xs text-muted">Excludes evals</span>
          </div>
          {!runs.ok ? (
            <LoadError label="recent runs" />
          ) : runs.data.runs.length > 0 ? (
            <RunsTable runs={runs.data.runs} />
          ) : (
            <p className="rounded-md border border-dashed border-line-strong px-4 py-8 text-center text-sm text-muted">
              No runs yet. Run a ticket to see its trace here.
            </p>
          )}
        </section>
      </div>
    </>
  );
}

function LoadError({ label }: { label: string }) {
  return (
    <p role="alert" className="py-3 text-sm text-danger">
      Couldn&apos;t load {label}. <a href="/app" className="underline">Retry</a>
    </p>
  );
}

function ApprovalQueue({ total, approvals }: Queue) {
  if (!total) return <p className="pb-4 text-13 text-muted">No pending approvals for you</p>;

  const rows = approvals.map((request) => (
    <Link
      key={request.id}
      href={`/app/runs/${request.run_id}`}
      className="flex flex-wrap items-center justify-between gap-2 border-l-2 border-warn px-3 py-2.5 hover:bg-raised focus-visible:outline-2 focus-visible:outline-accent"
    >
      <div className="min-w-0 space-y-1 font-mono wrap-anywhere">
        <p className="text-13">
          <span className="text-warn">{toolLabel(request.tool)}</span>{" "}
          <bdi>{typeof request.args.user === "string" ? request.args.user : JSON.stringify(request.args)}</bdi>
        </p>
        <p className="text-xs leading-relaxed text-muted">
          {request.agent_name} · {request.run_id} ·{" "}
          <time dateTime={request.requested_at}>{formatTimestamp(request.requested_at)}</time>
        </p>
      </div>
      <span className="inline-flex items-center gap-1 text-13 font-medium">
        {request.source === "conduit" ? "Awaiting Conduit" : "Review"} <ArrowUpRight className="size-3.5" />
      </span>
    </Link>
  ));

  return (
    <section className="mb-5">
      <h2 className="mb-3 text-sm font-medium">
        {plural(total, "pending approval")}{" "}
        <span className="text-xs font-normal text-muted">
          {approvals.some((a) => a.source === "conduit") ? "· Conduit calls are approved in Conduit" : "· Simulated actions"}
        </span>
      </h2>
      <div className="divide-y divide-line bg-warn/5">{rows.slice(0, 3)}</div>
      {rows.length > 3 ? (
        <details className="group">
          <summary className="cursor-pointer py-2 text-13 text-muted hover:text-fg">
            <span className="group-open:hidden">{plural(rows.length - 3, "more request")}</span>
            <span className="hidden group-open:inline">Show fewer requests</span>
            {total > rows.length ? ` · Limited to the oldest ${rows.length}` : null}
          </summary>
          <div className="divide-y divide-line bg-warn/5">{rows.slice(3)}</div>
        </details>
      ) : null}
    </section>
  );
}

function Totals({ rows }: { rows: VersionMetrics[] }) {
  const total = rows.reduce((n, r) => n + r.runs, 0);
  const succeeded = rows.reduce((n, r) => n + r.succeeded, 0);
  const finished = rows.reduce((n, r) => n + r.succeeded + r.failed, 0);
  const tokens = rows.reduce((n, r) => n + r.total_tokens, 0);
  const cost = rows.some((r) => r.cost_usd === null) ? null : rows.reduce((n, r) => n + (r.cost_usd ?? 0), 0);
  return (
    <StatStrip
      className="border-t border-line py-5"
      stats={[
        { label: "Runs", hint: "30 days", value: <span title={formatCount(total)}>{formatCompact(total)}</span> },
        { label: "Succeeded", value: finished ? formatRate(succeeded, finished) : "N/A" },
        { label: "Tokens", value: <span title={formatCount(tokens)}>{formatCompact(tokens)}</span> },
        { label: "Cost", value: formatCost(cost) },
      ]}
    />
  );
}

export function WorkspaceHomeSkeleton() {
  return (
    <div aria-hidden="true" className="flex flex-col gap-8">
      <Skeleton className="h-8 w-32" />
      <Skeleton className="h-16 w-full" />
      <div className="grid gap-8 xl:grid-cols-[2fr_3fr]">
        <Skeleton className="h-80 rounded-md" />
        <Skeleton className="h-80 rounded-md" />
      </div>
    </div>
  );
}
