import { ArrowLeft, Check, Rocket, X } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import { Suspense } from "react";

import { promote } from "@/app/app/release-actions";
import { ActionButton } from "@/components/app/ActionButton";
import { PageHeader, Section, StatStrip } from "@/components/app/PageParts";
import { RefreshWhileActive } from "@/components/app/RefreshWhileActive";
import { EvalStatus } from "@/components/app/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { apiGet } from "@/lib/api";
import { type EvalCaseResult, type EvalDetail, isEvalActive, type ScoreDetail } from "@/lib/release";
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

  const result = await apiGet<EvalDetail>(`/evals/${encodeURIComponent(id)}`);
  if (!result.ok) {
    if (result.status === 404 || result.status === 422) notFound();
    return <p className="text-sm text-danger">Couldn&apos;t load this eval: {result.error}.</p>;
  }
  const ev = result.data;
  const regressed = ev.results.filter(
    (r) => r.candidate_score !== null && r.baseline_score !== null && r.candidate_score < r.baseline_score,
  ).length;

  return (
    <>
      <RefreshWhileActive path={`/api/progress/evals/${ev.id}`} active={isEvalActive(ev.status)} />
      <PageHeader
        eyebrow={
          <>
            <Button asChild variant="ghost" size="sm" className="-ml-2 text-muted">
              <Link href={`/app/agents/${ev.agent_id}`}>
                <ArrowLeft />
                Agent
              </Link>
            </Button>
            <span className="font-mono text-dim">{ev.id}</span>
          </>
        }
        title={`v${ev.candidate_version} against live v${ev.baseline_version}.`}
        tone={verdictLine(ev)}
        actions={
          <>
            <EvalStatus status={ev.status} verdict={ev.verdict} />
            {ev.promotable ? (
              <ActionButton
                action={promote}
                fields={{ agentId: ev.agent_id, evalId: ev.id }}
                label={`Promote v${ev.candidate_version}`}
                pendingLabel="Promoting…"
                icon={<Rocket />}
                variant="primary"
                size="md"
              />
            ) : null}
          </>
        }
      />

      {ev.status === "done" ? (
        <StatStrip
          className="border-t border-line py-8"
          stats={[
            { label: `v${ev.candidate_version} · candidate`, value: fmt(ev.candidate_score) },
            { label: `v${ev.baseline_version} · live`, value: fmt(ev.baseline_score) },
            { label: "Cases", value: String(ev.case_count) },
            { label: "Regressed", value: String(regressed) },
          ]}
        />
      ) : null}

      {ev.status === "error" ? (
        <Card className="mb-8 border-fail/30">
          <CardContent className="text-sm text-fail">The eval crashed: {ev.error_message}</CardContent>
        </Card>
      ) : null}

      {ev.status === "done" ? (
        <Section
          title="Gate"
          description="One trial per case. The candidate must match or beat the live mean. Forbidden requests by the candidate and replay mismatches block promotion."
        >
          <Card className="py-5">
            <CardContent className="px-5">
              <ol className="flex flex-col gap-3">
                {ev.reasons.map((reason, i) => (
                  <li key={reason} className="flex gap-3 text-sm text-fg">
                    <span className="w-4 shrink-0 pt-0.5 text-right font-mono text-xs text-dim">{i + 1}</span>
                    <span className="pt-0.5">{reason}</span>
                  </li>
                ))}
              </ol>
              {ev.verdict === "pass" && !ev.promotable ? (
                <p className="mt-4 border-t border-line pt-4 text-sm text-muted">
                  The live version changed after this eval ran, so it can&apos;t promote. Run the eval again.
                </p>
              ) : null}
            </CardContent>
          </Card>
        </Section>
      ) : null}

      <Section title="Cases" description="Each case on both versions. Open a score to see that run's trace.">
        <Card className="gap-0 overflow-hidden py-0">
          <Table className="table-fixed">
            <TableHeader>
              <TableRow>
                <TableHead className="w-[45%]">Case</TableHead>
                <TableHead>Expected</TableHead>
                <TableHead>v{ev.candidate_version}</TableHead>
                <TableHead>v{ev.baseline_version} (live)</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {ev.results.map((r) => (
                <CaseRow key={r.case_id} result={r} />
              ))}
            </TableBody>
          </Table>
        </Card>
      </Section>
    </>
  );
}

function CaseRow({ result }: { result: EvalCaseResult }) {
  const regressed =
    result.candidate_score !== null && result.baseline_score !== null && result.candidate_score < result.baseline_score;
  return (
    <TableRow className={cn(regressed && "bg-fail/[0.06] hover:bg-fail/10")}>
      <TableCell className="truncate text-sm text-fg" title={result.name}>
        {result.name}
      </TableCell>
      <TableCell className="font-mono text-xs text-fg">{result.expected.category}</TableCell>
      <TableCell>
        <ScoreCell score={result.candidate_score} detail={result.candidate_detail} runId={result.candidate_run_id} />
      </TableCell>
      <TableCell>
        <ScoreCell score={result.baseline_score} detail={result.baseline_detail} runId={result.baseline_run_id} />
      </TableCell>
    </TableRow>
  );
}

function ScoreCell({ score, detail, runId }: { score: number | null; detail: ScoreDetail | null; runId: string | null }) {
  if (score === null || !detail || !runId) return <Skeleton className="h-5 w-20" />;
  const pass = score >= 1;
  const failures = [
    detail.error_code,
    detail.checks?.category_match === false && "Wrong category",
    detail.checks?.schema_valid === false && "Invalid output",
    ...((detail.missing_tools ?? []).map((name) => `Missing ${name}`)),
    ...((detail.forbidden_tools ?? []).map((name) => `Requested ${name}`)),
  ].filter(Boolean);
  return (
    <Link
      href={`/app/runs/${runId}`}
      className={cn(
        "inline-flex max-w-full items-center gap-1.5 whitespace-normal break-words rounded-md border px-2 py-0.5 font-mono text-xs transition-colors",
        pass ? "border-pass/25 text-pass hover:bg-pass/10" : "border-fail/25 text-fail hover:bg-fail/10",
      )}
    >
      {pass ? <Check className="size-3" /> : <X className="size-3" />}
      <span>
        {detail.got ?? detail.run_status ?? "Unknown"}
        {failures.length > 0 && <span className="block">{failures.join(" · ")}</span>}
      </span>
    </Link>
  );
}

function verdictLine(ev: EvalDetail): string {
  if (ev.status === "queued" || ev.status === "running") return "Running every case on both…";
  if (ev.status === "error") return "The eval crashed.";
  return ev.verdict === "pass" ? "The gate passed." : "The gate blocked it.";
}

const fmt = (value: number | null) => (value === null ? "—" : value.toFixed(2));

function PageSkeleton() {
  return (
    <div aria-hidden="true" className="flex flex-col gap-6">
      <Skeleton className="h-5 w-20" />
      <Skeleton className="h-9 w-80" />
      <Skeleton className="h-16 w-full" />
      <Skeleton className="h-48 w-full rounded-xl" />
    </div>
  );
}
