import type { Metadata } from "next";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import { Suspense } from "react";

import { RefreshWhileActive } from "@/components/app/RefreshWhileActive";
import { StatusChip } from "@/components/app/StatusChip";
import { apiGet } from "@/lib/api";
import { formatCount, formatDuration, formatUsd } from "@/lib/format";
import { isActive, type RunDetail, type Span } from "@/lib/runs";
import { requireUser } from "@/lib/session";

export const metadata: Metadata = { title: "Run", robots: { index: false } };

export default function RunPage({ params }: PageProps<"/app/runs/[id]">) {
  return (
    <Suspense fallback={<p className="text-sm text-muted">Loading run…</p>}>
      <Run params={params} />
    </Suspense>
  );
}

async function Run({ params }: Pick<PageProps<"/app/runs/[id]">, "params">) {
  const { id } = await params;
  const user = await requireUser(`/app/runs/${id}`);
  if (!user.workspaceId) redirect("/onboarding");

  const result = await apiGet<RunDetail>(`/runs/${encodeURIComponent(id)}`);
  if (!result.ok) {
    if (result.status === 404 || result.status === 422) notFound();
    return <p className="text-sm text-danger">Couldn&apos;t load this run: {result.error}.</p>;
  }
  const run = result.data;
  const total = Math.max(1, ...run.spans.map((s) => s.offset_ms + (s.duration_ms ?? 0)));

  return (
    <div className="flex flex-col gap-8">
      <RefreshWhileActive active={isActive(run.status)} />
      <div>
        <Link href="/app" className="text-sm text-muted underline-offset-4 hover:text-fg hover:underline">
          ← Runs
        </Link>
        <div className="mt-3 flex flex-wrap items-center gap-3">
          <h1 className="font-mono text-lg text-fg">{run.id}</h1>
          <StatusChip status={run.status} />
          <span className="font-mono text-xs text-muted">
            {run.agent_name} v{run.version} · {run.model}
          </span>
        </div>
      </div>

      <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-md border border-line bg-line sm:grid-cols-4">
        <Stat label="Duration" value={run.duration_ms === null ? "—" : formatDuration(run.duration_ms)} />
        <Stat label="Spans" value={String(run.spans.length)} />
        <Stat label="Tokens" value={formatCount(run.input_tokens + run.output_tokens)} />
        <Stat label="Cost" value={run.cost_usd === null ? "unknown" : formatUsd(run.cost_usd)} />
      </dl>

      <section aria-labelledby="ticket-title" className="grid gap-4 md:grid-cols-2">
        <div>
          <h2 id="ticket-title" className="mb-2 text-sm font-medium text-fg">
            Ticket
          </h2>
          <p className="rounded-md border border-line bg-surface p-4 text-sm text-fg">{run.input.ticket}</p>
        </div>
        <div>
          <h2 className="mb-2 text-sm font-medium text-fg">{run.status === "failed" ? "Error" : "Result"}</h2>
          {run.status === "failed" ? (
            <p className="rounded-md border border-fail/40 p-4 text-sm text-fg">
              <code className="font-mono text-xs text-fail">{run.error_code}</code>
              <span className="mt-1 block text-muted">{run.error_message}</span>
            </p>
          ) : run.output ? (
            <pre className="rounded-md border border-line bg-surface p-4 font-mono text-xs break-words whitespace-pre-wrap text-fg">
              {JSON.stringify(run.output, null, 2)}
            </pre>
          ) : (
            <p className="rounded-md border border-line p-4 text-sm text-muted">Running…</p>
          )}
        </div>
      </section>

      <section aria-labelledby="trace-title">
        <h2 id="trace-title" className="mb-3 text-sm font-medium text-fg">
          Trace
        </h2>
        <ol className="overflow-hidden rounded-md border border-line">
          {run.spans.map((span) => (
            <SpanRow key={span.id} span={span} total={total} />
          ))}
        </ol>
      </section>
    </div>
  );
}

function SpanRow({ span, total }: { span: Span; total: number }) {
  const left = (span.offset_ms / total) * 100;
  const width = Math.max(0.8, ((span.duration_ms ?? 0) / total) * 100);
  const bar = span.status === "error" ? "bg-fail" : span.kind === "llm" ? "bg-accent" : "bg-muted";
  return (
    <li className="border-b border-line last:border-b-0">
      <details>
        <summary className="grid cursor-pointer grid-cols-[minmax(0,14rem)_minmax(0,1fr)_5rem_5rem] items-center gap-3 px-4 py-2.5 font-mono text-xs hover:bg-surface">
          <span className={`truncate ${span.parent_id ? "pl-4" : ""} ${span.status === "error" ? "text-fail" : "text-fg"}`}>
            {span.name}
          </span>
          <span className="relative h-2" aria-hidden="true">
            <span className={`absolute inset-y-0 rounded-xs ${bar}`} style={{ left: `${left}%`, width: `${width}%` }} />
          </span>
          <span className="text-right text-muted">{span.duration_ms === null ? "…" : formatDuration(span.duration_ms)}</span>
          <span className="text-right text-muted">
            {span.input_tokens === null ? "—" : formatCount((span.input_tokens ?? 0) + (span.output_tokens ?? 0))}
          </span>
        </summary>
        <div className="grid gap-4 border-t border-line bg-surface px-4 py-3 md:grid-cols-2">
          <Payload label="Input" value={span.input} />
          <Payload label="Output" value={span.output} />
          {Object.keys(span.attrs).length > 0 ? <Payload label="Attributes" value={span.attrs} /> : null}
        </div>
      </details>
    </li>
  );
}

function Payload({ label, value }: { label: string; value: unknown }) {
  return (
    <div className="min-w-0">
      <p className="mb-1 text-xs text-muted">{label}</p>
      <pre className="overflow-x-auto font-mono text-xs whitespace-pre-wrap text-fg">
        {value === null || value === undefined ? "—" : JSON.stringify(value, null, 2)}
      </pre>
    </div>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="bg-bg px-4 py-3">
      <dt className="text-xs text-muted">{label}</dt>
      <dd className="mt-1 font-mono text-sm text-fg">{value}</dd>
    </div>
  );
}
