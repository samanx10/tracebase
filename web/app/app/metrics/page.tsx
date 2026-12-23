import { ChartColumn } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import { Suspense } from "react";

import { EmptyState, PageHeader, StatStrip } from "@/components/app/PageParts";
import { LiveStatus } from "@/components/app/StatusBadge";
import { Skeleton } from "@/components/ui/skeleton";
import { apiGet } from "@/lib/api";
import { formatCount, formatDuration, formatCost, formatRate } from "@/lib/format";
import { displayModel, type ProvidersResponse } from "@/lib/models";
import { TimeAgo } from "@/components/app/TimeAgo";
import type { MetricsResponse } from "@/lib/release";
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

  const [result, providers] = await Promise.all([
    apiGet<MetricsResponse>(`/metrics?days=${days}`),
    apiGet<ProvidersResponse>("/models/providers"),
  ]);
  const aliases = providers.ok ? providers.data.legacy_aliases : undefined;
  const rows = result.ok ? result.data.versions : [];
  const runs = rows.reduce((n, r) => n + r.runs, 0);
  const finished = rows.reduce((n, r) => n + r.succeeded + r.failed, 0);
  const succeeded = rows.reduce((n, r) => n + r.succeeded, 0);
  // Known spend plus how many runs had no price, rather than one unknown total.
  const known = rows.reduce((n, r) => n + (r.cost_known_usd ?? r.cost_usd ?? 0), 0);
  const unpriced = rows.reduce((n, r) => n + (r.unpriced_runs ?? (r.cost_usd === null ? 1 : 0)), 0);
  const daily = result.ok ? (result.data.daily ?? []) : [];
  const evals = result.ok ? (result.data.evals ?? []) : [];
  const evalKnown = evals.reduce((n, e) => n + e.cost_known_usd, 0);
  const evalUnpriced = evals.reduce((n, e) => n + e.unpriced_runs, 0);

  const waiting = rows.reduce((n, r) => n + r.waiting, 0);
  const maxLatency = Math.max(1, ...rows.map((r) => r.p95_ms ?? 0));

  return (
    <>
      <PageHeader
        title="Metrics"
        description="Live traffic by version. Evaluation runs are excluded."
        actions={<WindowControl days={days} />}
      />

      {!result.ok ? (
        <p role="alert" className="text-sm text-danger">
          Couldn&apos;t load metrics. <a className="underline" href={`/app/metrics?days=${days}`}>Retry</a>
        </p>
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
            className="border-y border-line py-6"
            stats={[
              { label: "Runs", hint: `${days} days`, value: formatCount(runs) },
              { label: "Succeeded", value: finished ? formatRate(succeeded, finished) : "N/A" },
              { label: "Versions", value: String(rows.length) },
              { label: "Cost", hint: unpriced ? `${formatCount(unpriced)} unpriced runs` : undefined, value: formatCost(known) },
            ]}
          />
          <section className="mt-8" aria-labelledby="version-heading">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h2 id="version-heading" className="text-base font-medium">Version performance</h2>
              {waiting > 0 && (user.isDemo ? (
                <span className="text-sm text-warn">{formatCount(waiting)} awaiting review across demo sessions</span>
              ) : (
                <Link href="/app" className="text-sm text-warn hover:underline">
                  {formatCount(waiting)} awaiting review
                </Link>
              ))}
            </div>
            <p className="mt-2 max-w-2xl text-sm leading-relaxed text-muted">
              Latency includes time spent waiting for review. The solid bar marks the median. The muted segment extends to the 95th percentile.
            </p>
            <ul className="mt-5 divide-y divide-line rounded-md border border-line bg-surface">
              {rows.map((v) => (
                <li key={v.version_id} className="grid min-w-0 items-center gap-5 p-4 wrap-anywhere lg:grid-cols-[1fr_2fr] xl:grid-cols-[1fr_1.2fr_2fr] xl:p-5">
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <Link href={`/app/agents/${v.agent_id}`} className="text-sm font-medium hover:underline">
                        {v.agent_name} v{v.version}
                      </Link>
                      {v.is_live && <LiveStatus />}
                    </div>
                    <p className="mt-1 font-mono text-xs text-muted">{displayModel(v.model, aliases)}</p>
                  </div>
                  <div className="lg:col-span-2 lg:row-start-2 xl:col-span-1 xl:col-start-2 xl:row-start-1">
                    {v.p95_ms === null || v.p50_ms === null ? (
                      <p className="text-xs text-muted">No finished runs yet</p>
                    ) : (
                      <>
                        <div className="flex flex-wrap justify-between gap-2 font-mono text-xs">
                          <span><span className="text-muted">p50 </span>{formatDuration(v.p50_ms)}</span>
                          <span><span className="text-muted">p95 </span>{formatDuration(v.p95_ms)}</span>
                        </div>
                        <div className="relative mt-2 h-1.5 overflow-hidden rounded-full bg-line" aria-hidden="true">
                          <div className="absolute h-full bg-accent/40" style={{ width: `${100 * v.p95_ms / maxLatency}%` }} />
                          <div className="absolute h-full bg-accent" style={{ width: `${100 * v.p50_ms / maxLatency}%` }} />
                        </div>
                      </>
                    )}
                  </div>
                  <dl className="grid grid-cols-2 gap-3 text-xs sm:grid-cols-4 lg:text-right">
                    {[
                      ["Runs", formatCount(v.runs)],
                      ["Succeeded", v.success_rate === null ? "N/A" : formatRate(v.succeeded, v.succeeded + v.failed)],
                      ["Avg tokens", v.p50_ms === null ? "N/A" : formatCount(Math.round(v.avg_tokens))],
                      ["Cost", v.unpriced_runs ? `${formatCost(v.cost_known_usd ?? 0)} + ${formatCount(v.unpriced_runs)} unpriced` : formatCost(v.cost_usd)],
                    ].map(([label, value]) => (
                      <div key={label}>
                        <dt className="text-muted">{label}</dt>
                        <dd className="mt-1 font-mono text-13">{value}</dd>
                      </div>
                    ))}
                  </dl>
                </li>
              ))}
            </ul>
            <p className="mt-4 text-xs leading-relaxed text-muted">
              Success counts completed runs and excludes cancellations. Costs are known spend; runs on a model with no
              price are counted separately. Tries of saved versions are not traffic and are left out.
            </p>
          </section>
          {daily.length ? (
            <section className="mt-10" aria-labelledby="daily-heading">
              <h2 id="daily-heading" className="text-base font-medium">By day (UTC)</h2>
              <div className="mt-4 overflow-x-auto">
                <table className="w-full min-w-96 text-left text-13">
                  <thead className="text-xs text-muted">
                    <tr className="border-b border-line">
                      <th scope="col" className="py-2 font-normal">Day</th>
                      <th scope="col" className="py-2 text-right font-normal">Runs</th>
                      <th scope="col" className="py-2 text-right font-normal">Failed</th>
                      <th scope="col" className="py-2 text-right font-normal">Cost</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-line font-mono text-xs">
                    {[...daily].reverse().map((d) => (
                      <tr key={d.day}>
                        <th scope="row" className="py-2 font-normal">{d.day}</th>
                        <td className="py-2 text-right">{formatCount(d.runs)}</td>
                        <td className={cn("py-2 text-right", d.failed ? "text-fail" : "text-muted")}>{formatCount(d.failed)}</td>
                        <td className="py-2 text-right">
                          {formatCost(d.cost_known_usd)}
                          {d.unpriced_runs ? <span className="text-muted"> + {formatCount(d.unpriced_runs)} unpriced</span> : null}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          ) : null}
        </>
      )}
      {result.ok && evals.length ? (
        <section className="mt-10" aria-labelledby="eval-spend-heading">
          <h2 id="eval-spend-heading" className="text-base font-medium">Eval spend</h2>
          <p className="mt-2 max-w-2xl text-sm text-muted">
            Evals run every case on both versions, so they cost more than one run. {formatCost(evalKnown)} over{" "}
            {formatCount(evals.length)} {evals.length === 1 ? "eval" : "evals"} in {days} days
            {evalUnpriced ? `, plus ${formatCount(evalUnpriced)} unpriced runs` : ""}.
          </p>
          <ul className="mt-4 divide-y divide-line border-y border-line text-13">
            {evals.map((e) => (
              <li key={e.eval_id} className="grid grid-cols-[minmax(0,1fr)_auto_auto] items-center gap-4 py-2">
                <Link href={`/app/evals/${e.eval_id}`} className="truncate hover:text-accent">
                  {e.agent_name} <span className="font-mono text-xs text-muted">{e.eval_id}</span>
                </Link>
                <span className="font-mono text-xs text-muted">
                  {formatCount(e.runs)} runs · <TimeAgo iso={e.created_at} />
                </span>
                <span className="font-mono text-xs">
                  {formatCost(e.cost_known_usd)}
                  {e.unpriced_runs ? <span className="text-muted"> + {formatCount(e.unpriced_runs)} unpriced</span> : null}
                </span>
              </li>
            ))}
          </ul>
        </section>
      ) : null}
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
