import { ChartColumn } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import { Suspense } from "react";

import { EmptyState, PageHeader, Section, StatStrip } from "@/components/app/PageParts";
import { LiveStatus } from "@/components/app/StatusBadge";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { apiGet } from "@/lib/api";
import { formatCount, formatDuration, formatCost } from "@/lib/format";
import type { VersionMetrics } from "@/lib/release";
import { requireUser } from "@/lib/session";
import { cn } from "@/lib/utils";

export const metadata: Metadata = { title: "Metrics", robots: { index: false } };

const WINDOWS = [7, 30, 90] as const;

export default function MetricsPage({ searchParams }: PageProps<"/app/metrics">) {
  return (
    <Suspense fallback={<Skeleton className="h-64 w-full rounded-xl" />}>
      <Metrics searchParams={searchParams} />
    </Suspense>
  );
}

async function Metrics({ searchParams }: Pick<PageProps<"/app/metrics">, "searchParams">) {
  const user = await requireUser("/app/metrics");
  if (!user.workspaceId) redirect("/onboarding");
  const { days: raw } = await searchParams;
  const days = WINDOWS.find((w) => String(w) === raw) ?? 30;

  const result = await apiGet<{ days: number; versions: VersionMetrics[] }>(`/metrics?days=${days}`);
  const rows = result.ok ? result.data.versions : [];
  const runs = rows.reduce((n, r) => n + r.runs, 0);
  const finished = rows.reduce((n, r) => n + r.succeeded + r.failed, 0);
  const succeeded = rows.reduce((n, r) => n + r.succeeded, 0);
  const cost = rows.some((r) => r.cost_usd === null) ? null : rows.reduce((n, r) => n + (r.cost_usd ?? 0), 0);

  return (
    <>
      <PageHeader
        title="Metrics."
        tone="By version, from real traffic."
        description="Eval runs are left out. Cost reads “unknown” when any model in the window has no price, never $0."
        actions={<WindowControl days={days} />}
      />

      {!result.ok ? (
        <p className="text-sm text-danger">Couldn&apos;t load metrics: {result.error}.</p>
      ) : rows.length === 0 ? (
        <EmptyState
          icon={<ChartColumn />}
          title="No runs in this window"
          description="Start a run from the overview and it shows up here."
          action={
            <Link href="/app" className="text-sm text-fg underline underline-offset-4">
              Go to overview
            </Link>
          }
        />
      ) : (
        <>
          <StatStrip
            className="border-t border-line py-8"
            stats={[
              { label: "Runs", hint: `${days} days`, value: formatCount(runs) },
              { label: "Succeeded", value: finished ? `${Math.round((succeeded / finished) * 100)}%` : "—" },
              { label: "Versions", value: String(rows.length) },
              { label: "Cost", value: formatCost(cost) },
            ]}
          />
          <Section title="Per version" description="Latency is over finished runs. Tokens are the mean per run.">
            <Card className="gap-0 overflow-hidden py-0">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Agent</TableHead>
                    <TableHead>Version</TableHead>
                    <TableHead className="text-right">Runs</TableHead>
                    <TableHead className="text-right">Success</TableHead>
                    <TableHead className="text-right">p50</TableHead>
                    <TableHead className="text-right">p95</TableHead>
                    <TableHead className="text-right">Tokens</TableHead>
                    <TableHead className="text-right">Cost</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody className="font-mono text-xs">
                  {rows.map((v) => (
                    <TableRow key={v.version_id}>
                      <TableCell className="text-13">
                        <Link href={`/app/agents/${v.agent_id}`} className="text-fg hover:underline">
                          {v.agent_name}
                        </Link>
                      </TableCell>
                      <TableCell>
                        <span className="flex items-center gap-2 text-fg">
                          v{v.version}
                          {v.is_live ? <LiveStatus /> : null}
                          <span className="text-dim">{v.model}</span>
                        </span>
                      </TableCell>
                      <TableCell className="text-right text-fg">{formatCount(v.runs)}</TableCell>
                      <TableCell className="text-right text-fg">
                        {v.success_rate === null ? "—" : `${Math.round(v.success_rate * 100)}%`}
                      </TableCell>
                      <TableCell className="text-right text-muted">{ms(v.p50_ms)}</TableCell>
                      <TableCell className="text-right text-muted">{ms(v.p95_ms)}</TableCell>
                      <TableCell className="text-right text-muted">{formatCount(Math.round(v.avg_tokens))}</TableCell>
                      <TableCell className="text-right text-muted">
                        {formatCost(v.cost_usd)}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </Card>
          </Section>
        </>
      )}
    </>
  );
}

/** Segmented control (designs.here): a recessed track with the active window as a raised thumb. */
function WindowControl({ days }: { days: number }) {
  return (
    <nav aria-label="Time window" className="inline-flex rounded-[0.7rem] bg-bg p-[3px] shadow-[inset_0_1px_2px_rgb(0_0_0/0.6)]">
      {WINDOWS.map((w) => (
        <Link
          key={w}
          href={`/app/metrics?days=${w}`}
          aria-current={w === days ? "page" : undefined}
          className={cn(
            "inline-flex h-8 items-center rounded-lg px-3.5 font-mono text-xs transition-colors duration-150",
            w === days
              ? "bg-raised text-fg shadow-[0_0_0_0.5px_var(--color-line-strong),0_0.15em_0_var(--color-line-strong)]"
              : "text-muted hover:text-fg",
          )}
        >
          {w}d
        </Link>
      ))}
    </nav>
  );
}

const ms = (value: number | null) => (value === null ? "—" : formatDuration(value));
