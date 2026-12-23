import { ArrowLeft, ArrowUpRight, ShieldCheck } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import { Suspense } from "react";

import { HoldPanel } from "@/components/app/conduit/HoldPanel";
import { DownloadJson } from "@/components/app/DownloadJson";
import { PageHeader, Section, StatStrip } from "@/components/app/PageParts";
import { RefreshWhileActive } from "@/components/app/RefreshWhileActive";
import { ReviewControls } from "@/components/app/ReviewControls";
import { RunControls } from "@/components/app/RunControls";
import { SaveCaseForm } from "@/components/app/SaveCaseForm";
import { SpanTree } from "@/components/app/SpanTree";
import { RunStatus, Tag } from "@/components/app/StatusBadge";
import { TimeAgo } from "@/components/app/TimeAgo";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { apiGet } from "@/lib/api";
import { conduitAuditHref } from "@/lib/conduit";
import { formatCount, formatDuration, formatCost, formatTimestamp } from "@/lib/format";
import { displayModel, keyScopeLabel, runErrorInfo, settingsHref } from "@/lib/models";
import { type AgentDetail, CATEGORIES } from "@/lib/release";
import { inputText, inputValue, isActive, type RunDetail } from "@/lib/runs";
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
  const output = run.output;
  const outputCategory =
    output && typeof output === "object" && "category" in output ? (output as { category?: unknown }).category : null;
  const suggested = CATEGORIES.find((c) => c === outputCategory) ?? null;
  const savable = !run.eval_id && !isActive(run.status) && run.status !== "cancelled" && !run.agent_archived;
  // The agent's output contract and tools shape the case form.
  const agentRes = savable && !run.saved_case_id ? await apiGet<AgentDetail>(`/agents/${run.agent_id}`) : null;
  const agent = agentRes?.ok ? agentRes.data : null;
  const input = inputValue(run.input);
  const { from } = await searchParams;
  const source = typeof from === "string" && /^evr_[0-9a-f]{12}$/.test(from) ? from : run.eval_id;
  const conduitHeld = run.approvals.some((a) => a.source === "conduit" && a.decision === "pending");
  const usedConduit = run.spans.some((s) => s.attrs.source === "conduit");
  const auditHref = usedConduit && !run.eval_id ? conduitAuditHref(run.conduit_web_url, run.id) : null;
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
            {run.playground ? <Tag>Try · not traffic</Tag> : null}
            <span className="text-muted">
              <TimeAgo iso={run.created_at} />
            </span>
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
        actions={
          <>
            <RunStatus status={run.status} />
            <RunControls
              runId={run.id}
              status={run.status}
              input={run.input}
              isEvalRun={Boolean(run.eval_id)}
              versionIsLive={Boolean(run.is_live_version)}
              cancelRequested={Boolean(run.cancel_requested_at)}
            />
            <DownloadJson value={run} filename={`${run.id}-trace.json`} label="trace.json" />
          </>
        }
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

      <Section title="Input and result">
        <div className="grid gap-4 lg:grid-cols-2">
          <Card className="gap-3 py-5">
            <CardHeader className="px-5">
              <CardTitle className="text-xs font-normal text-muted">Input</CardTitle>
            </CardHeader>
            <CardContent
              className={cn(
                "max-h-64 overflow-y-auto px-5 text-sm leading-relaxed whitespace-pre-wrap wrap-anywhere text-fg",
                typeof input !== "string" && "font-mono text-xs",
              )}
            >
              {inputText(run.input)}
            </CardContent>
          </Card>
          <Card className={cn("gap-3 py-5", run.status === "failed" && "border-fail/30")}>
            <CardHeader className="px-5">
              <CardTitle className="text-xs font-normal text-muted">{run.status === "failed" ? "Error" : "Result"}</CardTitle>
            </CardHeader>
            <CardContent className="px-5">
              {run.status === "failed" ? (
                <RunError code={run.error_code} message={run.error_message} />
              ) : output !== null && output !== undefined ? (
                <Result output={output} />
              ) : (
                <p className="text-sm text-muted">
                  {run.status === "waiting_approval" && conduitHeld ? "Paused until someone approves the call in Conduit."
                    : run.status === "waiting_approval" ? "Paused until the request is reviewed."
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
          <p className="flex flex-wrap items-center gap-x-3 text-xs text-muted">
            Select a span for timing, inputs and outputs.
            {auditHref ? (
              <a href={auditHref} target="_blank" rel="noreferrer" className="inline-flex items-center gap-0.5 text-accent underline-offset-4 hover:underline">
                Conduit audit for this run <ArrowUpRight className="size-3" />
              </a>
            ) : null}
          </p>
        </div>
        {run.spans.length ? (
          <SpanTree key={run.id} spans={run.spans} auditHref={auditHref} />
        ) : (
          <p className="text-sm text-muted">{isActive(run.status) ? "Waiting for the first span…" : "No spans recorded."}</p>
        )}
      </section>

      {savable ? (
        <Section
          title={<span id="keep">Keep as a test</span>}
          description={
            run.is_live_version === false
              ? `Save this input for future evaluations of ${run.agent_name}.`
              : `Save this input and its recorded tool results for future evaluations of ${run.agent_name}.`
          }
        >
          {run.saved_case_id ? (
            <Link href={`/app/agents/${run.agent_id}#cases`} className="text-sm text-accent hover:underline">
              Saved as a case · View agent cases
            </Link>
          ) : (
            <SaveCaseForm
              agentId={run.agent_id}
              runId={run.id}
              preset={agent?.output_preset ?? (outputCategory !== null || run.output === null ? "triage" : "json")}
              suggested={suggested}
              output={run.output}
              agentTools={agent?.versions.find((v) => v.is_live)?.tools ?? []}
              olderVersion={run.is_live_version === false}
              recordedTools={Array.from(new Set(
                // A held span is "ok" (the hold worked), not a successful call.
                run.spans.filter((s) => s.kind === "tool" && s.status === "ok" && s.attrs.held !== true).map((s) => s.name.slice(5)),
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
        if (request.source === "conduit") {
          return <HoldPanel key={request.id} runId={run.id} request={request} conduitWebUrl={run.conduit_web_url} />;
        }
        const waiting = request.decision === "pending";
        const reset = request.tool === "reset_password";
        return (
          <div key={request.id} className={cn("rounded-md border border-line bg-surface p-4 sm:p-5", waiting && "border-warn/40")}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className={cn("flex items-center gap-2 text-sm font-medium", waiting && "text-warn")}>
                <ShieldCheck className="size-4" />
                {waiting ? "Review high-risk action" : `Request ${request.decision}`}
              </h2>
              <span className="font-mono text-xs text-muted">
                Step {request.step} · {formatTimestamp(request.decided_at ?? request.requested_at)}
                {waiting ? (
                  <>
                    {" · "}
                    <span className="text-warn">
                      Expires <TimeAgo iso={request.expires_at} mode="countdown" />
                    </span>
                  </>
                ) : null}
              </span>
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

/** A run's output: text as text, an object as fields (nested values as JSON). */
function Result({ output }: { output: unknown }) {
  if (typeof output === "string") {
    return <p className="max-h-64 overflow-y-auto text-sm leading-relaxed whitespace-pre-wrap wrap-anywhere text-fg">{output}</p>;
  }
  if (!output || typeof output !== "object" || Array.isArray(output)) {
    return <pre className="max-h-64 overflow-auto font-mono text-xs whitespace-pre-wrap wrap-anywhere text-fg">{JSON.stringify(output, null, 2)}</pre>;
  }
  return (
    <dl className="grid grid-cols-[6.5rem_minmax(0,1fr)] gap-x-3 gap-y-2 text-sm">
      {Object.entries(output as Record<string, unknown>).map(([key, value]) => (
        <div key={key} className="contents">
          <dt className="font-mono text-xs leading-5 wrap-anywhere text-muted">{key}</dt>
          <dd className={cn("min-w-0 break-words text-fg", (key !== "summary" || typeof value !== "string") && "font-mono text-xs leading-5")}>
            {value === null ? (
              <span className="text-dim">null</span>
            ) : typeof value === "object" ? (
              <pre className="whitespace-pre-wrap">{JSON.stringify(value, null, 2)}</pre>
            ) : (
              String(value)
            )}
          </dd>
        </div>
      ))}
    </dl>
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
