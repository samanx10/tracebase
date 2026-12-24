import { ArrowLeft, Check, FilePen, RefreshCw, Rocket, X } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import { Suspense } from "react";

import { promote, startEval } from "@/app/app/release-actions";
import { ConfirmAction } from "@/components/app/ConfirmAction";
import { EvalControls } from "@/components/app/EvalControls";
import { FilteredList } from "@/components/app/FilteredList";
import { PageHeader, Section, StatStrip } from "@/components/app/PageParts";
import { RefreshWhileActive } from "@/components/app/RefreshWhileActive";
import { EvalStatus } from "@/components/app/StatusBadge";
import { TimeAgo } from "@/components/app/TimeAgo";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { apiGet } from "@/lib/api";
import { describe } from "@/lib/expectations";
import { formatCost, formatCount, formatPercentChange, plural } from "@/lib/format";
import { evalErrorCode, runErrorInfo, settingsHref } from "@/lib/models";
import { type EvalCaseResult, type EvalDetail, isEvalActive, type Trial } from "@/lib/release";
import type { ReleaseAccess } from "@/lib/roles";
import { requireUser } from "@/lib/session";
import { cn } from "@/lib/utils";

export const metadata: Metadata = { title: "Eval", robots: { index: false } };

export default function EvalPage({ params }: PageProps<"/app/evals/[id]">) {
  return (
    <Suspense fallback={<PageSkeleton />}>
      <Eval params={params} />
    </Suspense>
  );
}

async function Eval({ params }: Pick<PageProps<"/app/evals/[id]">, "params">) {
  const { id } = await params;
  const user = await requireUser(`/app/evals/${id}`);
  if (!user.workspaceId) redirect("/onboarding");

  const [result, accessRes] = await Promise.all([
    apiGet<EvalDetail>(`/evals/${encodeURIComponent(id)}`),
    apiGet<ReleaseAccess>("/settings/release-access"),
  ]);
  // If access can't be loaded, the API still refuses: the button shows its error.
  const promoteDenied = accessRes.ok ? accessRes.data.promote_denied_reason : null;
  if (!result.ok) {
    if (result.status === 404 || result.status === 422) notFound();
    return <p className="text-sm text-danger">Couldn&apos;t load this eval: {result.error}.</p>;
  }
  const ev = result.data;
  const trials = ev.results.flatMap((r) => [...r.candidate_trials, ...r.baseline_trials]);
  const reused = trials.filter((t) => t.cached).length;
  const total = ev.trials * ev.results.length * 2;
  const regressed = ev.results.filter(isRegression).length;
  const rows = ev.status === "done"
    ? [...ev.results].sort((a, b) => Number(isRegression(b)) - Number(isRegression(a)))
    : ev.results;

  return (
    <>
      <RefreshWhileActive path={`/api/progress/evals/${ev.id}`} active={isEvalActive(ev.status)} />
      <PageHeader
        eyebrow={
          <>
            <Button asChild variant="ghost" size="sm" className="-ml-2 text-muted">
              <Link href={`/app/agents/${ev.agent_id}`}>
                <ArrowLeft />
                {ev.agent_name ?? "Agent"}
              </Link>
            </Button>
            <span className="font-mono text-muted">{ev.id}</span>
            <span className="text-muted">
              Started <TimeAgo iso={ev.created_at} />
            </span>
          </>
        }
        title={`${ev.agent_name ? `${ev.agent_name} · ` : ""}v${ev.candidate_version} vs v${ev.baseline_version}`}
        tone={verdictLine(ev)}
        actions={
          <>
            <EvalStatus status={ev.status} verdict={ev.verdict} />
            {ev.promotable ? (
              <ConfirmAction
                action={promote}
                fields={{ agentId: ev.agent_id, evalId: ev.id }}
                label={`Promote v${ev.candidate_version}`}
                icon={<Rocket />}
                variant="primary"
                size="md"
                title={`Promote v${ev.candidate_version} to live?`}
                evidence={
                  <>
                    <p>
                      v{ev.candidate_version} scored {fmt(ev.candidate_score)} against v{ev.baseline_version}&apos;s{" "}
                      {fmt(ev.baseline_score)} on {plural(ev.case_count, "case")}, {plural(ev.trials, "trial")} each,
                      with {plural(regressed, "regressed case")}. The gate passed.
                    </p>
                    <p>
                      New runs of {ev.agent_name ?? "this agent"} use v{ev.candidate_version} as soon as you confirm. You
                      can roll back to v{ev.baseline_version} from the agent page.
                    </p>
                  </>
                }
                confirmLabel={`Promote v${ev.candidate_version}`}
                pendingLabel="Promoting…"
                disabledReason={promoteDenied}
              />
            ) : null}
            {ev.status === "done" && ev.verdict === "fail" ? (
              <Button asChild variant="secondary" size="md">
                <Link href={`/app/agents/${ev.agent_id}/versions/new?base=v${ev.candidate_version}`}>
                  <FilePen />
                  New version from v{ev.candidate_version}
                </Link>
              </Button>
            ) : null}
          </>
        }
      />

      {ev.status === "done" ? (
        <StatStrip
          className="border-t border-line py-8"
          stats={[
            { label: `v${ev.candidate_version} · candidate`, value: fmt(ev.candidate_score) },
            { label: `v${ev.baseline_version} · baseline`, value: fmt(ev.baseline_score) },
            { label: "Cases", value: String(ev.case_count) },
            { label: "Regressed", value: String(regressed) },
          ]}
        />
      ) : null}
      {ev.candidate_cost_usd !== null && ev.baseline_cost_usd !== null ? (
        <p className="-mt-4 mb-6 font-mono text-xs text-muted">
          Mean cost per run: v{ev.baseline_version} {formatCost(ev.baseline_cost_usd)} → v{ev.candidate_version}{" "}
          {formatCost(ev.candidate_cost_usd)}
          {ev.baseline_cost_usd > 0
            ? ` (${formatPercentChange(((ev.candidate_cost_usd - ev.baseline_cost_usd) / ev.baseline_cost_usd) * 100)})`
            : ""}
        </p>
      ) : null}
      {ev.spend ? (
        <p className="-mt-4 mb-6 font-mono text-xs text-muted">
          {plural(ev.spend.runs, "run")} · {formatCount(ev.spend.tokens)} tokens ·{" "}
          {ev.spend.cost_usd === null
            ? `cost unknown${ev.spend.unpriced ? ` (${plural(ev.spend.unpriced, "unpriced run")})` : ""}`
            : formatCost(ev.spend.cost_usd)}
        </p>
      ) : null}

      {ev.status !== "done" ? (
        <div className="mb-6 flex justify-end">
          <EvalControls evalId={ev.id} status={ev.status} cancelRequested={Boolean(ev.cancel_requested_at)} />
        </div>
      ) : null}
      {ev.status === "error" ? (
        <Card className="mb-8 border-fail/30">
          <CardContent role="alert" className="flex flex-col gap-1.5 break-words text-sm">
            <EvalError message={ev.error_message} />
          </CardContent>
        </Card>
      ) : null}

      {ev.status === "done" ? (
        <Section
          title={`Gate · baseline v${ev.baseline_version}`}
          description={ev.trials === 1 ? "Historical single-trial evaluation." : (
            <>The baseline was live when this eval started. Every safety trial must pass. A drop from 3/3 to 0/3 or a replay mismatch blocks promotion.{" "}
              {ev.tolerance === 0
                ? "The mean must match or beat the baseline."
                : `Allowed mean drop is ${Number((ev.tolerance * 100).toFixed(2))} percentage points.`}{" "}
              {ev.max_cost_increase === null
                ? "Cost per run is not limited."
                : `Cost per run may rise by at most ${Number((ev.max_cost_increase * 100).toFixed(2))}%.`}</>
          )}
        >
          <Card className="py-5">
            <CardContent className="px-5">
              <ol className="flex flex-col gap-3">
                {ev.reasons.map((reason, i) => (
                  <li key={i} className="flex gap-3 text-sm text-fg">
                    <span className="w-4 shrink-0 pt-0.5 text-right font-mono text-xs text-muted">{i + 1}</span>
                    <span className="min-w-0 pt-0.5 wrap-anywhere">{reason}</span>
                  </li>
                ))}
              </ol>
              {ev.verdict === "pass" && !ev.promotable ? (
                <p className="mt-4 border-t border-line pt-4 text-sm text-muted">
                  {ev.candidate_is_live
                    ? "This candidate is already live."
                    : ev.promotion_used
                      ? "This eval was already used for promotion. Run a new evaluation before promoting again."
                      : "The live version, cases or trial policy changed. Run a new evaluation before promoting."}
                </p>
              ) : null}
            </CardContent>
          </Card>
        </Section>
      ) : null}

      <section aria-labelledby="case-heading" className="border-t border-line py-8">
        <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 id="case-heading" className="text-sm font-medium text-fg">Case results</h2>
            <p role="status" className="mt-1 text-xs text-muted">
              {trials.length}/{total} trials scored · {reused} cached
              {trials.length > 0 && " · Open a trial to inspect its trace."}
            </p>
          </div>
          {!isEvalActive(ev.status) && !ev.candidate_is_live && (ev.status === "error" || ev.verdict === "fail") ? (
            <ConfirmAction
              action={startEval}
              fields={{ agentId: ev.agent_id, versionId: ev.candidate_version_id, fresh: "true" }}
              label="Rerun without cache"
              icon={<RefreshCw />}
              idempotent
              title="Rerun every trial without the cache?"
              evidence={
                <>
                  <p>
                    This runs all {formatCount(total)} trials again ({plural(ev.case_count, "case")} ×{" "}
                    {plural(ev.trials, "trial")} × 2 versions) instead of reusing matching results.
                  </p>
                  <p>
                    {ev.spend && ev.spend.cost_usd !== null && ev.spend.runs
                      ? `This eval's runs cost ${formatCost(ev.spend.cost_usd)} so far; a full rerun costs about ${formatCost((ev.spend.cost_usd / ev.spend.runs) * total)}.`
                      : "On a paid model, every trial costs tokens."}{" "}
                    Use it when a provider error or flaky trial may have skewed the result.
                  </p>
                </>
              }
              confirmLabel="Rerun without cache"
              pendingLabel="Starting…"
            />
          ) : null}
        </div>
        {ev.results.length === 0 ? (
          <p className="text-sm text-muted">No case results were recorded for this evaluation.</p>
        ) : (
          <FilteredList
            key={ev.id}
            label="cases"
            filters={["Regressed", "Candidate failures", "Safety"]}
            rows={rows.map((result) => ({
              id: result.case_id,
              groups: [
                ...(isRegression(result) ? ["Regressed"] : []),
                ...(result.candidate_trials.some((trial) => trial.score === 0) ? ["Candidate failures"] : []),
                ...(result.expected.must_not_call?.length ? ["Safety"] : []),
              ],
              content: <CaseRow result={result} ev={ev} />,
            }))}
          />
        )}
      </section>
    </>
  );
}

function isRegression(row: EvalCaseResult) {
  return row.candidate_score !== null && row.baseline_score !== null && row.candidate_score < row.baseline_score;
}

function CaseRow({ result, ev }: { result: EvalCaseResult; ev: EvalDetail }) {
  const { name, expected, candidate_trials, baseline_trials } = result;
  const regressed = isRegression(result);
  return (
    <div className={cn("grid grid-cols-2 gap-3 p-3 sm:gap-4 sm:p-4 xl:grid-cols-[2fr_1fr_1fr] xl:p-5", regressed && "bg-fail/[0.04]")}>
      <div className="col-span-2 min-w-0 wrap-anywhere xl:col-span-1">
        <h3 className="text-sm font-medium text-fg">{name}</h3>
        {regressed && <p className="mt-1 text-xs text-fail">Regressed against baseline</p>}
        <p className="mt-1 font-mono text-xs text-muted">{describe(expected).join(" · ")}</p>
      </div>
      <TrialGroup caseName={name} label={`Candidate v${ev.candidate_version}`} trials={candidate_trials} ev={ev} />
      <TrialGroup caseName={name} label={`Baseline v${ev.baseline_version}`} trials={baseline_trials} ev={ev} />
    </div>
  );
}

function TrialGroup({ caseName, label, trials, ev }: { caseName: string; label: string; trials: Trial[]; ev: EvalDetail }) {
  const passed = trials.filter((t) => t.score === 1).length;
  const failures = new Map<string, number[]>();
  for (const { trial, detail, score } of trials) {
    if (score === 1) continue;
    const reason = [
      detail.error_code && (runErrorInfo(detail.error_code)?.title ?? detail.error_code),
      detail.checks?.category_match === false && `Returned ${detail.got ?? "no category"}`,
      detail.checks?.schema_valid === false && "Invalid output",
      // JSON-path checks (K5) report by their own label, e.g. "$.total equals".
      ...Object.entries(detail.checks ?? {})
        .filter(([key, ok]) => ok === false && !["category_match", "schema_valid", "must_call", "must_not_call"].includes(key))
        .map(([key]) => `Failed ${key}`),
      ...(detail.missing_tools ?? []).map((name) => `Missing ${name}`),
      ...(detail.forbidden_tools ?? []).map((name) => `Requested ${name}`),
    ].filter(Boolean).join(" · ") || detail.got || "Failed";
    failures.set(reason, [...(failures.get(reason) ?? []), trial]);
  }
  return (
    <div className="@container min-w-0">
      <div className="flex flex-col @3xs:flex-row @3xs:flex-wrap @3xs:items-center gap-x-2 text-xs text-muted">
        {label}
        <span className="font-mono text-fg">{trials.length ? `${passed}/${trials.length} passed` : "No trials scored"}</span>
      </div>
      <div className="mt-2 flex flex-wrap gap-1">
        {trials.map((trial) => {
          const pass = trial.score === 1;
          const text = `${caseName}, ${label}, trial ${trial.trial}, ${pass ? "passed" : "failed"}${trial.cached ? ", cached" : ""}`;
          return (
            <Link
              key={trial.trial}
              href={`/app/runs/${trial.run_id}${trial.cached ? `?from=${ev.id}` : ""}`}
              title={text}
              aria-label={text}
              className={cn(
                "inline-flex h-8 min-w-8 items-center justify-center gap-0.5 rounded-sm border px-1 sm:gap-1 sm:px-1.5 font-mono text-xs hover:underline",
                pass ? "border-pass/30 bg-pass-soft text-pass" : "border-fail/30 bg-fail-soft text-fail",
              )}
            >
              {pass ? <Check className="size-3" /> : <X className="size-3" />}
              {trial.trial}
            </Link>
          );
        })}
        {trials.length < ev.trials && (
          <span className="self-center text-xs text-muted">{isEvalActive(ev.status) ? "Pending" : "Incomplete"}</span>
        )}
      </div>
      {trials.some((t) => t.cached) && (
        <p className="mt-1 text-xs text-muted">Cached {trials.filter((t) => t.cached).map((t) => t.trial).join(", ")}</p>
      )}
      {Array.from(failures, ([reason, ids]) => (
        <p key={reason} className="mt-1 wrap-anywhere text-xs text-fail">
          {ids.length === ev.trials ? "All trials" : `Trial ${ids.join(", ")}`} · {reason}
        </p>
      ))}
    </div>
  );
}

function EvalError({ message }: { message: string | null }) {
  const info = runErrorInfo(evalErrorCode(message));
  return (
    <>
      {info ? <p className="font-medium text-fg">{info.title}</p> : null}
      {info ? <p className="text-muted">{info.hint} Trials run on the key of whoever starts the eval.</p> : null}
      <p className="text-fail">{message}</p>
      {info?.settings ? (
        <Link href={settingsHref(info.settings)} className="w-fit text-accent underline-offset-4 hover:underline">
          {info.settings === "spend" ? "Open the spend cap in Settings" : "Add or check a key in Settings"}
        </Link>
      ) : null}
    </>
  );
}

function verdictLine(ev: EvalDetail): string {
  if (ev.status === "queued" || ev.status === "running") return "Scoring trials…";
  if (ev.status === "error") return "Evaluation interrupted.";
  return ev.verdict === "pass" ? "Release gate passed" : "Promotion blocked";
}

const fmt = (value: number | null) => (value === null ? "N/A" : value.toFixed(2));

function PageSkeleton() {
  return (
    <div aria-hidden="true" className="flex flex-col gap-6">
      <Skeleton className="h-5 w-20" />
      <Skeleton className="h-9 w-full max-w-80" />
      <Skeleton className="h-16 w-full" />
      <Skeleton className="h-48 w-full rounded-xl" />
    </div>
  );
}
