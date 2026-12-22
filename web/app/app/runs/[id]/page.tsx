import { ArrowLeft, ChevronRight, ShieldCheck } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import { Suspense } from "react";

import { FilteredList } from "@/components/app/FilteredList";
import { PageHeader, Section, StatStrip } from "@/components/app/PageParts";
import { RefreshWhileActive } from "@/components/app/RefreshWhileActive";
import { ReviewControls } from "@/components/app/ReviewControls";
import { SaveCaseForm } from "@/components/app/SaveCaseForm";
import { RunStatus, Tag } from "@/components/app/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { apiGet } from "@/lib/api";
import { formatCount, formatDuration, formatCost, formatTimestamp } from "@/lib/format";
import { displayModel, keyScopeLabel, runErrorInfo, settingsHref } from "@/lib/models";
import { CATEGORIES } from "@/lib/release";
import { isActive, type RunDetail, type Span } from "@/lib/runs";
import { requireUser } from "@/lib/session";
import { cn } from "@/lib/utils";

export const metadata: Metadata = { title: "Run", robots: { index: false } };

export default function RunPage({ params, searchParams }: PageProps<"/app/runs/[id]">) {
  return (
    <Suspense fallback={<PageSkeleton />}>
      <Run params={params} searchParams={searchParams} />
    </Suspense>
  );
}

async function Run({ params, searchParams }: PageProps<"/app/runs/[id]">) {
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
  const { from } = await searchParams;
  const source = typeof from === "string" && /^evr_[0-9a-f]{12}$/.test(from) ? from : run.eval_id;
  const back = run.eval_id
    ? { href: `/app/evals/${source}`, label: "Back to eval" }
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
            {run.eval_id && <Tag>Eval run</Tag>}
            {run.eval_id && source !== run.eval_id && (
              <Link className="text-accent hover:underline" href={`/app/evals/${run.eval_id}`}>
                Original eval · {run.eval_id}
              </Link>
            )}
          </>
        }
        title={<span className="font-mono text-lg tracking-tight">{run.id}</span>}
        tone={
          <span className="text-base">
            {run.agent_name} · v{run.version} ·{" "}
            <span className="font-mono text-sm" title={displayModel(run.model, undefined, run.provider) === run.model ? undefined : `Stored as ${run.model}`}>
              {displayModel(run.model, undefined, run.provider)}
            </span>
            {keyScopeLabel(run.key_scope, run.provider) ? <> · {keyScopeLabel(run.key_scope, run.provider)}</> : null}
          </span>
        }
        actions={<RunStatus status={run.status} />}
      />

      <Reviews run={run} />
      <StatStrip
        className="border-t border-line py-8"
        stats={[
          { label: "Duration", value: run.duration_ms === null ? "—" : formatDuration(run.duration_ms) },
          { label: "Spans", value: String(run.spans.length) },
          { label: "Tokens", value: formatCount(run.input_tokens + run.output_tokens) },
          { label: "Cost", value: formatCost(run.cost_usd) },
        ]}
      />

      <Section title="Ticket and result">
        <div className="grid gap-4 lg:grid-cols-2">
          <Card className="gap-3 py-5">
            <CardHeader className="px-5">
              <CardTitle className="text-xs font-normal text-muted">Ticket</CardTitle>
            </CardHeader>
            <CardContent className="max-h-64 overflow-y-auto px-5 text-sm leading-relaxed whitespace-pre-wrap wrap-anywhere text-fg">{run.input.ticket}</CardContent>
          </Card>
          <Card className={cn("gap-3 py-5", run.status === "failed" && "border-fail/30")}>
            <CardHeader className="px-5">
              <CardTitle className="text-xs font-normal text-muted">{run.status === "failed" ? "Error" : "Result"}</CardTitle>
            </CardHeader>
            <CardContent className="px-5">
              {run.status === "failed" ? (
                <RunError code={run.error_code} message={run.error_message} />
              ) : run.output ? (
                <ResultFields output={run.output} />
              ) : (
                <p className="text-sm text-muted">
                  {run.status === "waiting_approval" ? "Paused until the request is reviewed."
                    : run.status === "cancelled" ? "Run cancelled before an answer was generated."
                    : run.status === "queued" ? "Waiting for a worker…" : "Running…"}
                </p>
              )}
            </CardContent>
          </Card>
        </div>
      </Section>

      <section aria-labelledby="trace-heading" className="border-t border-line py-6">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
          <h2 id="trace-heading" className="text-base font-medium">Trace</h2>
          <p className="text-xs text-muted">Expand a span for timing, inputs and outputs.</p>
        </div>
        {run.spans.length ? (
          <FilteredList
            key={run.id}
            label="spans"
            filters={["Model", "Tool", "Errors"]}
            header={
              <div className="grid grid-cols-[minmax(0,1fr)_auto] gap-3 border-b border-line bg-raised/40 px-4 py-2 text-xs text-muted @xl:grid-cols-[13rem_minmax(0,1fr)_5rem_4rem]">
                <span>Span</span>
                <span className="hidden @xl:block">Timeline</span>
                <span className="text-right">Duration</span>
                <span className="hidden text-right @xl:block">Tokens</span>
              </div>
            }
            rows={run.spans.map((span) => ({
              id: span.id,
              groups: [
                ...(span.kind === "llm" ? ["Model"] : []),
                ...(span.kind === "tool" ? ["Tool"] : []),
                ...(span.status === "error" ? ["Errors"] : []),
              ],
              content: <SpanRow span={span} total={total} />,
            }))}
          />
        ) : (
          <p className="text-sm text-muted">{isActive(run.status) ? "Waiting for the first span…" : "No spans recorded."}</p>
        )}
      </section>

      {!run.eval_id && !isActive(run.status) && run.status !== "cancelled" ? (
        <Section
          title="Keep as a test"
          description={`Save this ticket and its recorded tool results for future evaluations of ${run.agent_name}.`}
        >
          {run.saved_case_id ? (
            <Link href={`/app/agents/${run.agent_id}#cases`} className="text-sm text-accent hover:underline">
              Saved as a case · View agent cases
            </Link>
          ) : (
            <SaveCaseForm
              agentId={run.agent_id}
              runId={run.id}
              suggested={suggested}
              recordedTools={Array.from(new Set(
                run.spans.filter((s) => s.kind === "tool" && s.status === "ok").map((s) => s.name.slice(5)),
              ))}
            />
          )}
        </Section>
      ) : null}
    </>
  );
}

function Reviews({ run }: { run: RunDetail }) {
  if (!run.approvals.length) return null;
  return (
    <section aria-label="Tool reviews" className="mb-6 flex flex-col gap-3">
      {[...run.approvals].reverse().map((request) => {
        const waiting = request.decision === "pending";
        const reset = request.tool === "reset_password";
        return (
          <div key={request.id} className={cn("rounded-md border border-line bg-surface p-4 sm:p-5", waiting && "border-warn/40")}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className={cn("flex items-center gap-2 text-sm font-medium", waiting && "text-warn")}>
                <ShieldCheck className="size-4" />
                {waiting ? "Review high-risk action" : `Request ${request.decision}`}
              </h2>
              <span className="font-mono text-xs text-muted">Step {request.step} · {formatTimestamp(request.decided_at ?? request.requested_at)}</span>
            </div>
            <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-sm wrap-anywhere">
              <span>{request.tool}</span>
              <span className="text-muted">{reset ? String(request.args.user) : JSON.stringify(request.args)}</span>
            </div>
            {waiting ? (
              <>
                <p className="mt-2 text-sm leading-relaxed text-muted">
                  {reset && "This is a simulation. No real account will change. "}
                  {run.can_review
                    ? "Approve to run the tool once, or deny to skip it. Both decisions resume this run."
                    : "Only the demo session that started this run can decide."}
                </p>
                {run.can_review && <ReviewControls run={run.id} request={request.id} />}
              </>
            ) : (
              <p className="mt-2 text-xs wrap-anywhere text-muted">
                {reset && "Simulation · "}Reviewed by {request.decided_by}
              </p>
            )}
          </div>
        );
      })}
    </section>
  );
}

function RunError({ code, message }: { code: string | null; message: string | null }) {
  const info = runErrorInfo(code);
  return (
    <div className="flex flex-col gap-1.5">
      {info ? <p className="text-sm font-medium text-fg">{info.title}</p> : null}
      {info ? <p className="text-sm text-muted">{info.hint}</p> : null}
      <code className="mt-1 font-mono text-xs text-fail">{code}</code>
      <span className="text-sm wrap-anywhere text-muted">{message}</span>
      {info?.settings ? (
        <Link href={settingsHref(info.settings)} className="mt-1 w-fit text-sm text-accent underline-offset-4 hover:underline">
          {info.settings === "spend" ? "Open the spend cap in Settings" : "Add or check a key in Settings"}
        </Link>
      ) : null}
    </div>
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
    <details className="group">
      <summary className="grid cursor-pointer list-none grid-cols-[minmax(0,1fr)_auto] @xl:grid-cols-[13rem_minmax(0,1fr)_5rem_4rem] items-center gap-3 px-4 py-3 font-mono text-xs transition-colors hover:bg-raised/50 group-open:bg-raised focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent [&::-webkit-details-marker]:hidden">
        <span className={cn("flex min-w-0 items-center gap-1.5", span.parent_id && "pl-4")}>
          <ChevronRight className="size-3 shrink-0 text-dim transition-transform group-open:rotate-90" />
          <span className={cn("wrap-anywhere", span.status === "error" ? "text-fail" : "text-fg")}>
            {span.name}{span.status === "error" && " · Error"}
          </span>
        </span>
        <span className="relative col-span-2 row-start-2 h-1.5 rounded-full bg-raised @xl:col-span-1 @xl:row-auto" aria-hidden="true">
          <span className={cn("absolute inset-y-0 rounded-full", bar)} style={{ left: `${Math.min(100 - width, left)}%`, width: `${width}%` }} />
        </span>
        <span className="text-right text-muted">{span.duration_ms === null ? "…" : formatDuration(span.duration_ms)}</span>
        <span className="hidden text-right text-muted @xl:block">
          {span.input_tokens === null ? "—" : formatCount((span.input_tokens ?? 0) + (span.output_tokens ?? 0))}
        </span>
      </summary>
      <div className="grid grid-cols-1 gap-4 border-t border-line bg-bg/40 px-4 py-4 @xl:grid-cols-2">
        <div className="flex flex-wrap gap-x-5 gap-y-2 text-xs text-muted @xl:col-span-2">
          <span>Status <code className="text-fg">{span.status}</code></span>
          <span>Start <code className="text-fg">+{formatDuration(span.offset_ms)}</code></span>
          {span.kind === "llm" && <span>Cost <code className="text-fg">{formatCost(span.cost_usd)}</code></span>}
          {span.input_tokens !== null && <span>{formatCount(span.input_tokens)} input tokens · {formatCount(span.output_tokens ?? 0)} output tokens</span>}
          {typeof span.attrs.approval === "string" && <span>Approval <code className="text-fg">{span.attrs.approval}</code></span>}
          {typeof span.attrs.model_ref === "string" && <span>Model <code className="text-fg">{span.attrs.model_ref}</code></span>}
          {typeof span.attrs.key_scope === "string" && (
            <span>Key <code className="text-fg">{keyScopeLabel(span.attrs.key_scope) ?? span.attrs.key_scope}</code></span>
          )}
          {typeof span.attrs.error_code === "string" && (
            <span>Error <code className="text-fail">{span.attrs.error_code}</code>{runErrorInfo(span.attrs.error_code) ? ` · ${runErrorInfo(span.attrs.error_code)?.title}` : ""}</span>
          )}
          {typeof span.attrs.ttft_ms === "number" && (
            <span>First token <code className="text-fg">{formatDuration(span.attrs.ttft_ms)}</code></span>
          )}
        </div>
        <Payload label="Input" value={span.input} />
        <Payload label="Output" value={span.output} />
        {Object.keys(span.attrs).length > 0 ? <Payload label="Attributes" value={span.attrs} /> : null}
      </div>
    </details>
  );
}

function Payload({ label, value }: { label: string; value: unknown }) {
  return (
    <div className="min-w-0">
      <p className="mb-1.5 text-xs text-muted">{label}</p>
      <pre className="overflow-x-auto rounded-md border border-line bg-surface p-3 font-mono text-xs leading-relaxed whitespace-pre-wrap wrap-anywhere text-fg">
        {value === null || value === undefined ? "—" : JSON.stringify(value, null, 2)}
      </pre>
    </div>
  );
}

function PageSkeleton() {
  return (
    <div aria-hidden="true" className="flex flex-col gap-6">
      <Skeleton className="h-6 w-28" />
      <Skeleton className="h-9 w-80 max-w-full" />
      <Skeleton className="h-16 w-full" />
      <Skeleton className="h-48 w-full rounded-xl" />
    </div>
  );
}
