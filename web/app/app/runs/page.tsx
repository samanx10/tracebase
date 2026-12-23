import { Search } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import { Suspense } from "react";

import { AutoRefresh } from "@/components/app/AutoRefresh";
import { LoadMoreRuns } from "@/components/app/LoadMoreRuns";
import { PageHeader } from "@/components/app/PageParts";
import { RunsTable } from "@/components/app/RunsTable";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { apiGet } from "@/lib/api";
import { formatCount } from "@/lib/format";
import type { AgentDetail } from "@/lib/release";
import { apiQuery, pageHref, parseFilters, STATUS_FILTERS, toggleStatus } from "@/lib/run-filters";
import { type AgentsResponse, isActive, type RunsPage } from "@/lib/runs";
import { requireUser } from "@/lib/session";
import { cn } from "@/lib/utils";

export const metadata: Metadata = { title: "Runs", robots: { index: false } };

export default function RunsPageRoute({ searchParams }: PageProps<"/app/runs">) {
  return (
    <Suspense fallback={<ListSkeleton />}>
      <Runs searchParams={searchParams} />
    </Suspense>
  );
}

const chip =
  "inline-flex h-7 items-center rounded-sm border border-line-strong px-2 text-13 text-muted hover:text-fg focus-visible:outline-2 focus-visible:outline-accent";
const chipOn = "border-accent bg-raised text-fg";

async function Runs({ searchParams }: Pick<PageProps<"/app/runs">, "searchParams">) {
  const user = await requireUser("/app/runs");
  if (!user.workspaceId) redirect("/onboarding");
  const params = await searchParams;
  const filters = parseFilters(params);
  const [runsRes, agentsRes, agentRes] = await Promise.all([
    apiGet<RunsPage>(apiQuery(filters)),
    apiGet<AgentsResponse>("/agents?archived=include"),
    filters.agent ? apiGet<AgentDetail>(`/agents/${filters.agent}`) : Promise.resolve(null),
  ]);
  const agents = agentsRes.ok ? agentsRes.data.agents : [];
  const versions = agentRes?.ok ? agentRes.data.versions : [];
  const plain: Record<string, string> = {};
  for (const [key, value] of Object.entries(params)) if (typeof value === "string") plain[key] = value;
  const runs = runsRes.ok ? runsRes.data.runs : [];
  const filtered = Boolean(filters.agent || filters.status.length || filters.q);

  return (
    <>
      <AutoRefresh active={runs.some((r) => isActive(r.status))} everyMs={8000} />
      <PageHeader
        title="Runs"
        description="Every traffic run and try, newest first. Eval runs are on their eval's page."
      />
      <div className="flex flex-col gap-4 border-t border-line pt-6">
        <form action="/app/runs" className="flex max-w-xl items-center gap-2" role="search">
          {filters.agent ? <input type="hidden" name="agent" value={filters.agent} /> : null}
          {filters.status.length ? <input type="hidden" name="status" value={filters.status.join(",")} /> : null}
          {filters.version ? <input type="hidden" name="version" value={filters.version} /> : null}
          <label htmlFor="runs-q" className="sr-only">
            Search inputs and outputs
          </label>
          <Input
            id="runs-q"
            name="q"
            type="search"
            defaultValue={filters.q ?? ""}
            maxLength={200}
            placeholder="Search inputs and outputs"
            className="border-line-strong bg-bg/60"
          />
          <button type="submit" className={chip} aria-label="Search">
            <Search className="size-3.5" />
          </button>
        </form>

        <div role="group" aria-label="Agent" className="flex flex-wrap items-center gap-1.5">
          <span className="mr-1 text-xs text-muted">Agent</span>
          <Link href={pageHref(filters, { agent: null })} className={cn(chip, !filters.agent && chipOn)} aria-current={!filters.agent ? "true" : undefined}>
            All
          </Link>
          {agents.map((a) => (
            <Link
              key={a.id}
              href={pageHref(filters, { agent: a.id })}
              className={cn(chip, filters.agent === a.id && chipOn)}
              aria-current={filters.agent === a.id ? "true" : undefined}
            >
              {a.name}
              {a.archived_at ? <span className="ml-1 text-dim">(archived)</span> : null}
            </Link>
          ))}
        </div>

        <div role="group" aria-label="Status" className="flex flex-wrap items-center gap-1.5">
          <span className="mr-1 text-xs text-muted">Status</span>
          {STATUS_FILTERS.map((s) => {
            const on = filters.status.includes(s.value);
            return (
              <Link
                key={s.value}
                href={pageHref(filters, { status: toggleStatus(filters.status, s.value) })}
                className={cn(chip, on && chipOn)}
                aria-pressed={on}
              >
                {s.label}
              </Link>
            );
          })}
        </div>

        {versions.length > 1 ? (
          <div role="group" aria-label="Version" className="flex flex-wrap items-center gap-1.5">
            <span className="mr-1 text-xs text-muted">Version</span>
            <Link href={pageHref(filters, { version: null })} className={cn(chip, !filters.version && chipOn)}>
              All
            </Link>
            {versions.map((v) => (
              <Link
                key={v.id}
                href={pageHref(filters, { version: v.id })}
                className={cn(chip, "font-mono", filters.version === v.id && chipOn)}
              >
                v{v.number}
                {v.is_live ? " · live" : ""}
              </Link>
            ))}
          </div>
        ) : null}

        <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted">
          <span role="status">
            {runsRes.ok && typeof runsRes.data.total === "number"
              ? `${formatCount(runsRes.data.total)} ${runsRes.data.total === 1 ? "run" : "runs"}${filtered ? " match" : ""}`
              : null}
          </span>
          {filtered ? (
            <Link href="/app/runs" className="hover:text-fg">
              Clear filters
            </Link>
          ) : null}
        </div>

        {!runsRes.ok ? (
          <p role="alert" className="text-sm text-danger">
            Couldn&apos;t load runs: {runsRes.error}. Reload the page to retry.
          </p>
        ) : runs.length ? (
          <>
            <RunsTable runs={runs} />
            <LoadMoreRuns key={JSON.stringify(plain)} params={plain} cursor={runsRes.data.next_cursor ?? null} />
          </>
        ) : (
          <p className="rounded-md border border-dashed border-line-strong px-4 py-8 text-center text-sm text-muted">
            {filtered ? "No runs match these filters." : "No runs yet. Run an agent to see its trace here."}
          </p>
        )}
      </div>
    </>
  );
}

function ListSkeleton() {
  return (
    <div aria-hidden="true" className="flex flex-col gap-4">
      <Skeleton className="h-9 w-32" />
      <Skeleton className="h-9 w-96 max-w-full" />
      <Skeleton className="h-64 w-full" />
    </div>
  );
}
