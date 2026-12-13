import { ArrowLeft, ChevronRight } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import { Suspense } from "react";

import { PageHeader, Section, StatStrip } from "@/components/app/PageParts";
import { RefreshWhileActive } from "@/components/app/RefreshWhileActive";
import { SaveCaseForm } from "@/components/app/SaveCaseForm";
import { RunStatus, Tag } from "@/components/app/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { apiGet } from "@/lib/api";
import { formatCount, formatDuration, formatCost } from "@/lib/format";
import { CATEGORIES } from "@/lib/release";
import { isActive, type RunDetail, type Span } from "@/lib/runs";
import { requireUser } from "@/lib/session";
import { cn } from "@/lib/utils";

export const metadata: Metadata = { title: "Run", robots: { index: false } };

export default function RunPage({ params }: PageProps<"/app/runs/[id]">) {
  return (
    <Suspense fallback={<PageSkeleton />}>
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
  const suggested = CATEGORIES.find((c) => c === run.output?.category) ?? null;
  const back = run.eval_id
    ? { href: `/app/evals/${run.eval_id}`, label: "Back to eval" }
    : { href: `/app/agents/${run.agent_id}`, label: run.agent_name };

  return (
    <>
      <RefreshWhileActive path={`/api/progress/runs/${run.id}`} active={isActive(run.status)} />
      <PageHeader
        eyebrow={
          <>
            <Button asChild variant="ghost" size="sm" className="-ml-2 text-muted">
              <Link href={back.href}>
                <ArrowLeft />
                {back.label}
              </Link>
            </Button>
            {run.eval_id ? <Tag>Eval run</Tag> : null}
          </>
        }
        title={<span className="font-mono text-lg tracking-tight">{run.id}</span>}
        tone={
          <span className="text-base">
            {run.agent_name} · v{run.version} · <span className="font-mono text-sm">{run.model}</span>
          </span>
        }
        actions={<RunStatus status={run.status} />}
      />

      <StatStrip
        className="border-t border-line py-8"
        stats={[
          { label: "Duration", value: run.duration_ms === null ? "—" : formatDuration(run.duration_ms) },
          { label: "Steps", value: String(run.spans.length) },
          { label: "Tokens", value: formatCount(run.input_tokens + run.output_tokens) },
          { label: "Cost", value: formatCost(run.cost_usd) },
        ]}
      />

      <Section title="Input and answer" description="The ticket the agent saw, and the structured result it returned.">
        <div className="grid gap-4 md:grid-cols-2">
          <Card className="gap-3 py-5">
            <CardHeader className="px-5">
              <CardTitle className="text-xs font-normal text-muted">Ticket</CardTitle>
            </CardHeader>
            <CardContent className="px-5 text-sm leading-relaxed text-fg">{run.input.ticket}</CardContent>
          </Card>
          <Card className={cn("gap-3 py-5", run.status === "failed" && "border-fail/30")}>
            <CardHeader className="px-5">
              <CardTitle className="text-xs font-normal text-muted">{run.status === "failed" ? "Error" : "Result"}</CardTitle>
            </CardHeader>
            <CardContent className="px-5">
              {run.status === "failed" ? (
                <div className="flex flex-col gap-1.5">
                  <code className="font-mono text-xs text-fail">{run.error_code}</code>
                  <span className="text-sm text-muted">{run.error_message}</span>
                </div>
              ) : run.output ? (
                <ResultFields output={run.output} />
              ) : (
                <p className="text-sm text-muted">Running…</p>
              )}
            </CardContent>
          </Card>
        </div>
      </Section>

      {!run.eval_id && !isActive(run.status) ? (
        <Section
          title="Keep as a test"
          description={`Save this ticket and its recorded tool results for future evaluations of ${run.agent_name}.`}
        >
          <SaveCaseForm
            agentId={run.agent_id}
            runId={run.id}
            suggested={suggested}
            recordedTools={Array.from(new Set(
              run.spans.filter((s) => s.kind === "tool" && s.status === "ok").map((s) => s.name.slice(5)),
            ))}
          />
        </Section>
      ) : null}

      <Section title="Trace" description="Every model call and tool call, in order. Open a step to see what went in and out.">
        <Card className="gap-0 overflow-hidden py-0">
          <div className="grid grid-cols-[minmax(0,13rem)_minmax(0,1fr)_4.5rem_4.5rem] gap-3 border-b border-line bg-raised/40 px-4 py-2 text-xs text-muted">
            <span>Step</span>
            <span>Timeline</span>
            <span className="text-right">Time</span>
            <span className="text-right">Tokens</span>
          </div>
          <ol>
            {run.spans.map((span) => (
              <SpanRow key={span.id} span={span} total={total} />
            ))}
          </ol>
        </Card>
      </Section>
    </>
  );
}

function ResultFields({ output }: { output: Record<string, unknown> }) {
  return (
    <dl className="grid grid-cols-[6.5rem_minmax(0,1fr)] gap-x-3 gap-y-2 text-sm">
      {Object.entries(output).map(([key, value]) => (
        <div key={key} className="contents">
          <dt className="font-mono text-xs leading-5 text-muted">{key}</dt>
          <dd className={cn("min-w-0 break-words text-fg", key !== "summary" && "font-mono text-xs leading-5")}>
            {value === null ? <span className="text-dim">null</span> : String(value)}
          </dd>
        </div>
      ))}
    </dl>
  );
}

function SpanRow({ span, total }: { span: Span; total: number }) {
  const left = (span.offset_ms / total) * 100;
  const width = Math.max(0.8, ((span.duration_ms ?? 0) / total) * 100);
  const bar = span.status === "error" ? "bg-fail" : span.kind === "llm" ? "bg-accent" : "bg-muted/70";
  return (
    <li className="border-b border-line last:border-b-0">
      <details className="group">
        <summary className="grid cursor-pointer list-none grid-cols-[minmax(0,13rem)_minmax(0,1fr)_4.5rem_4.5rem] items-center gap-3 px-4 py-2.5 font-mono text-xs transition-colors hover:bg-raised/50 [&::-webkit-details-marker]:hidden">
          <span className={cn("flex min-w-0 items-center gap-1.5", span.parent_id && "pl-4")}>
            <ChevronRight className="size-3 shrink-0 text-dim transition-transform group-open:rotate-90" />
            <span className={cn("truncate", span.status === "error" ? "text-fail" : "text-fg")}>{span.name}</span>
          </span>
          <span className="relative h-1.5 rounded-full bg-raised" aria-hidden="true">
            <span className={cn("absolute inset-y-0 rounded-full", bar)} style={{ left: `${left}%`, width: `${width}%` }} />
          </span>
          <span className="text-right text-muted">{span.duration_ms === null ? "…" : formatDuration(span.duration_ms)}</span>
          <span className="text-right text-muted">
            {span.input_tokens === null ? "—" : formatCount((span.input_tokens ?? 0) + (span.output_tokens ?? 0))}
          </span>
        </summary>
        <div className="grid gap-4 border-t border-line bg-bg/40 px-4 py-4 md:grid-cols-2">
          {typeof span.attrs.ttft_ms === "number" ? (
            <p className="text-xs text-muted md:col-span-2">
              Time to first token <span className="font-mono text-fg">{formatDuration(span.attrs.ttft_ms)}</span>
            </p>
          ) : null}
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
      <p className="mb-1.5 text-xs text-muted">{label}</p>
      <pre className="overflow-x-auto rounded-md border border-line bg-surface p-3 font-mono text-xs leading-relaxed whitespace-pre-wrap text-fg">
        {value === null || value === undefined ? "—" : JSON.stringify(value, null, 2)}
      </pre>
    </div>
  );
}

function PageSkeleton() {
  return (
    <div aria-hidden="true" className="flex flex-col gap-6">
      <Skeleton className="h-6 w-28" />
      <Skeleton className="h-9 w-80" />
      <Skeleton className="h-16 w-full" />
      <Skeleton className="h-48 w-full rounded-xl" />
    </div>
  );
}
