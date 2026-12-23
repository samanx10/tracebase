import { ArrowUpRight, Check, Play, Plus, Sparkles } from "lucide-react";
import Link from "next/link";

import { loadSampleAgent } from "@/app/app/run-actions";
import { AutoRefresh } from "@/components/app/AutoRefresh";
import { EmptyState, PageHeader, StatStrip } from "@/components/app/PageParts";
import { ReviewControls } from "@/components/app/ReviewControls";
import { RunsTable } from "@/components/app/RunsTable";
import { LiveStatus, Tag } from "@/components/app/StatusBadge";
import { TimeAgo } from "@/components/app/TimeAgo";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { apiGet } from "@/lib/api";
import { toolLabel } from "@/lib/conduit";
import { formatCompact, formatCost, formatCount, formatRate, plural } from "@/lib/format";
import { displayModel, type ProvidersResponse } from "@/lib/models";
import { product } from "@/lib/product";
import type { MetricsResponse, VersionMetrics } from "@/lib/release";
import { type Agent, type AgentsResponse, isActive, type PendingApproval, type RunsPage } from "@/lib/runs";
import type { CurrentUser } from "@/lib/session";
import { cn } from "@/lib/utils";

type Queue = { total: number; approvals: PendingApproval[] };
type Props = { user: CurrentUser; sampleRequested: boolean; sampleError?: boolean; showArchived?: boolean };

export async function WorkspaceHome({ user, sampleError, showArchived = false }: Props) {
  const [agents, runs, metrics, queue, providers] = await Promise.all([
    apiGet<AgentsResponse>(`/agents${showArchived ? "?archived=include" : ""}`),
    apiGet<RunsPage>("/runs?limit=8"),
    apiGet<MetricsResponse>("/metrics?days=30"),
    apiGet<Queue>("/approvals"),
    apiGet<ProvidersResponse>("/models/providers"),
  ]);
  const aliases = providers.ok ? providers.data.legacy_aliases : undefined;
  const list = agents.ok ? agents.data.agents : [];
  const archivedCount = agents.ok ? (agents.data.archived_count ?? 0) : 0;
  const active = (runs.ok && runs.data.runs.some((r) => isActive(r.status))) || (queue.ok && queue.data.total > 0);

  const header = (
    <PageHeader
      title="Overview"
      actions={
        <>
          {user.isDemo ? <Tag>Demo · sample data only</Tag> : null}
          <Button asChild variant="primary">
            <Link href="/app/agents/new">
              <Plus />
              New agent
            </Link>
          </Button>
        </>
      }
    />
  );

  if (agents.ok && list.length === 0 && archivedCount === 0) {
    return (
      <>
        {header}
        <EmptyState
          icon={<Sparkles />}
          title={product.emptyState.title}
          description={
            <>
              Create an agent from a template, or load the sample IT triage agent to see a run, its trace and its cost.
              {user.isDemo ? " Demo sessions can start 5 runs." : null}
              {sampleError ? <span role="alert" className="block text-danger">Couldn&apos;t load the sample. Try again.</span> : null}
            </>
          }
          action={
            <div className="flex flex-wrap justify-center gap-2">
              <Button asChild variant="primary">
                <Link href="/app/agents/new">
                  <Plus />
                  New agent
                </Link>
              </Button>
              <form action={loadSampleAgent}>
                <Button type="submit">
                  {product.emptyState.action}
                  <ArrowUpRight />
                </Button>
              </form>
            </div>
          }
        />
      </>
    );
  }

  const live = list.filter((a) => !a.archived_at);
  const totalRuns = live.reduce((n, a) => n + a.run_count, 0);
  const totalCases = live.reduce((n, a) => n + (a.case_count ?? 0), 0);
  const hasEval = metrics.ok && (metrics.data.evals?.length ?? 0) > 0;

  return (
    <>
      <AutoRefresh active={Boolean(active)} />
      {header}
      {queue.ok ? <ApprovalQueue {...queue.data} /> : <LoadError label="pending approvals" />}
      {live.length && (!totalRuns || !totalCases || !hasEval) ? (
        <FirstRun agent={live[0]} ran={totalRuns > 0} hasCases={totalCases > 0} evaluated={Boolean(hasEval)} />
      ) : null}
      {metrics.ok ? <Totals rows={metrics.data.versions} /> : <LoadError label="30-day metrics" />}
      <div className="grid gap-8 border-t border-line pt-6 xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <section className="min-w-0 space-y-3" aria-labelledby="agents-heading">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 id="agents-heading" className="text-sm font-medium">
              Agents
            </h2>
            {archivedCount ? (
              <Link href={showArchived ? "/app" : "/app?archived=1"} className="text-xs text-muted hover:text-fg">
                {showArchived ? "Hide archived" : `Show archived (${archivedCount})`}
              </Link>
            ) : null}
          </div>
          {agents.ok ? (
            <ul className="@container divide-y divide-line border-y border-line">
              {list.map((agent) => (
                <AgentRow key={agent.id} agent={agent} aliases={aliases} />
              ))}
            </ul>
          ) : (
            <LoadError label="agents" />
          )}
        </section>

        <section className="min-w-0 space-y-3" aria-labelledby="runs-heading">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 id="runs-heading" className="text-sm font-medium">
              Recent runs
            </h2>
            <Link href="/app/runs" className="inline-flex items-center gap-1 text-xs text-muted hover:text-fg">
              All runs <ArrowUpRight className="size-3" />
            </Link>
          </div>
          {!runs.ok ? (
            <LoadError label="recent runs" />
          ) : runs.data.runs.length > 0 ? (
            <RunsTable runs={runs.data.runs} />
          ) : (
            <p className="rounded-md border border-dashed border-line-strong px-4 py-8 text-center text-sm text-muted">
              No runs yet. Run an agent to see its trace here.
            </p>
          )}
        </section>
      </div>
    </>
  );
}

function AgentRow({ agent, aliases }: { agent: Agent; aliases?: Record<string, string> }) {
  const archived = Boolean(agent.archived_at);
  return (
    <li className="grid items-center gap-3 py-3 @lg:grid-cols-[minmax(0,1fr)_auto]">
      <div className="min-w-0 space-y-1">
        <div className="flex flex-wrap items-center gap-2">
          <Link href={`/app/agents/${agent.id}`} className="font-medium wrap-anywhere text-fg hover:text-accent">
            {agent.name}
          </Link>
          {archived ? <Tag>Archived</Tag> : agent.live_version !== null ? <LiveStatus /> : null}
        </div>
        <p className="font-mono text-xs leading-relaxed wrap-anywhere text-muted">
          {agent.live_version === null
            ? "No live version"
            : `v${agent.live_version} · ${agent.model ? displayModel(agent.model, aliases) : "unknown model"}`}{" "}
          · {plural(agent.run_count, "run")} · {plural(agent.case_count ?? 0, "case")}
          {agent.last_run_at ? (
            <>
              {" · last "}
              <TimeAgo iso={agent.last_run_at} />
            </>
          ) : null}
        </p>
      </div>
      {!archived && agent.live_version !== null ? (
        <Button asChild size="sm" className="justify-self-start @lg:justify-self-end">
          <Link href={`/app/agents/${agent.id}?run=prefill#run`} aria-label={`Run ${agent.name}`}>
            <Play className="fill-current" />
            Run
          </Link>
        </Button>
      ) : null}
    </li>
  );
}

/** The first-run checklist (TUX-13): the release loop in five steps, ticked as they happen. */
function FirstRun({ agent, ran, hasCases, evaluated }: { agent: Agent; ran: boolean; hasCases: boolean; evaluated: boolean }) {
  const base = `/app/agents/${agent.id}`;
  const v = agent.live_version ?? 1;
  const triage = (agent.output_preset ?? "triage") === "triage";
  const steps: { done: boolean; label: string; href: string; hint: string }[] = [
    { done: true, label: "Create an agent", href: base, hint: agent.name },
    { done: ran, label: "Run it", href: `${base}?run=prefill#run`, hint: "Read the trace: every model turn and tool call." },
    {
      done: hasCases,
      label: "Save a case",
      href: `${base}#recent-runs`,
      hint: "Turn a finished run into a test, or add cases in bulk.",
    },
    {
      done: evaluated,
      label: triage ? "Try a bad change" : "Change the prompt",
      href: `${base}/versions/new?base=v${v}${triage ? "&preset=bad-change" : ""}`,
      hint: triage ? "A version that forgets a category. The eval should block it." : "Save a new version, then eval it against live.",
    },
    {
      done: false,
      label: "Add a risky tool",
      href: `${base}/versions/new?base=v${v}&preset=risky-tool`,
      hint: "reset_password pauses each call for a person to approve.",
    },
  ];
  return (
    <section aria-labelledby="first-run" className="mb-6 rounded-md border border-line-strong p-4">
      <h2 id="first-run" className="text-sm font-medium">
        Get started
      </h2>
      <ol className="mt-3 grid gap-2 md:grid-cols-5">
        {steps.map((step, i) => (
          <li key={step.label}>
            <Link
              href={step.href}
              className={cn(
                "flex h-full flex-col gap-1 rounded-sm border border-line p-3 text-13 hover:bg-raised focus-visible:outline-2 focus-visible:outline-accent",
                step.done && "border-line text-muted",
              )}
            >
              <span className="flex items-center gap-2 font-medium text-fg">
                {step.done ? (
                  <Check className="size-3.5 text-pass" aria-label="Done" />
                ) : (
                  <span className="font-mono text-xs text-muted">{i + 1}</span>
                )}
                {step.label}
              </span>
              <span className="text-xs text-muted">{step.hint}</span>
            </Link>
          </li>
        ))}
      </ol>
    </section>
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
    <div key={request.id} className="flex flex-wrap items-center justify-between gap-3 border-l-2 border-warn px-3 py-2.5">
      <Link
        href={`/app/runs/${request.run_id}`}
        className="min-w-0 space-y-1 font-mono wrap-anywhere hover:text-accent focus-visible:outline-2 focus-visible:outline-accent"
      >
        <p className="text-13">
          <span className="text-warn">{toolLabel(request.tool)}</span>{" "}
          <bdi>{typeof request.args.user === "string" ? request.args.user : JSON.stringify(request.args)}</bdi>
        </p>
        <p className="text-xs leading-relaxed text-muted">
          {request.agent_name} · {request.run_id} ·{" "}
          {request.source === "conduit" ? (
            <>
              held <TimeAgo iso={request.requested_at} mode="age" />
            </>
          ) : (
            <>
              expires <TimeAgo iso={request.expires_at} mode="countdown" />
            </>
          )}
        </p>
      </Link>
      {request.source === "conduit" ? (
        <Link href={`/app/runs/${request.run_id}`} className="inline-flex items-center gap-1 text-13 font-medium">
          Awaiting Conduit <ArrowUpRight className="size-3.5" />
        </Link>
      ) : (
        <ReviewControls run={request.run_id} request={request.id} compact />
      )}
    </div>
  ));

  return (
    <section className="mb-5" aria-labelledby="approvals-heading">
      <h2 id="approvals-heading" className="mb-3 text-sm font-medium">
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
  const known = rows.reduce((n, r) => n + (r.cost_known_usd ?? r.cost_usd ?? 0), 0);
  const unpriced = rows.reduce((n, r) => n + (r.unpriced_runs ?? (r.cost_usd === null ? 1 : 0)), 0);
  return (
    <StatStrip
      className="border-t border-line py-5"
      stats={[
        { label: "Runs", hint: "30 days", value: <span title={formatCount(total)}>{formatCompact(total)}</span> },
        { label: "Succeeded", value: finished ? formatRate(succeeded, finished) : "N/A" },
        { label: "Tokens", value: <span title={formatCount(tokens)}>{formatCompact(tokens)}</span> },
        {
          label: "Cost",
          hint: unpriced ? `${formatCount(unpriced)} unpriced` : undefined,
          value: formatCost(known),
        },
      ]}
    />
  );
}

export function WorkspaceHomeSkeleton() {
  return (
    <div aria-hidden="true" className="flex flex-col gap-8">
      <Skeleton className="h-8 w-32" />
      <Skeleton className="h-16 w-full" />
      <div className="grid gap-8 xl:grid-cols-[3fr_2fr]">
        <Skeleton className="h-80 rounded-md" />
        <Skeleton className="h-80 rounded-md" />
      </div>
    </div>
  );
}
