import { ArrowUpRight, FlaskConical } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import { Suspense } from "react";

import { removeCase } from "@/app/app/release-actions";
import { ActionButton } from "@/components/app/ActionButton";
import { EmptyState, PageHeader, Section } from "@/components/app/PageParts";
import { EvalStatus, LiveStatus } from "@/components/app/StatusBadge";
import { VersionComparison } from "@/components/app/VersionComparison";
import { NewVersionDialog } from "@/components/app/VersionForm";
import { Skeleton } from "@/components/ui/skeleton";
import { apiGet } from "@/lib/api";
import type { ToolsResponse } from "@/lib/conduit";
import type { ProvidersResponse } from "@/lib/models";
import type { AgentDetail, EvalCase, EvalSummary, Promotion } from "@/lib/release";
import { requireUser } from "@/lib/session";

export const metadata: Metadata = { title: "Agent", robots: { index: false } };

export default function AgentPage({ params }: PageProps<"/app/agents/[id]">) {
  return (
    <Suspense fallback={<PageSkeleton />}>
      <Agent params={params} />
    </Suspense>
  );
}

async function Agent({ params }: Pick<PageProps<"/app/agents/[id]">, "params">) {
  const { id } = await params;
  const user = await requireUser(`/app/agents/${id}`);
  if (!user.workspaceId) redirect("/onboarding");

  const path = `/agents/${encodeURIComponent(id)}`;
  const [agentRes, casesRes, evalsRes, historyRes, providersRes, toolsRes] = await Promise.all([
    apiGet<AgentDetail>(path),
    apiGet<{ cases: EvalCase[] }>(`${path}/cases`),
    apiGet<{ evals: EvalSummary[] }>(`${path}/evals`),
    apiGet<{ promotions: Promotion[] }>(`${path}/promotions`),
    apiGet<ProvidersResponse>("/models/providers"),
    apiGet<ToolsResponse>("/tools"),
  ]);
  const providers = providersRes.ok ? providersRes.data : null;
  const tools = toolsRes.ok ? toolsRes.data : null;
  if (!agentRes.ok) {
    if (agentRes.status === 404 || agentRes.status === 422) notFound();
    return <p className="text-sm text-danger">Couldn&apos;t load this agent: {agentRes.error}.</p>;
  }
  const agent = agentRes.data;
  const live = agent.versions.find((v) => v.is_live);
  const nextNumber = Math.max(0, ...agent.versions.map((v) => v.number)) + 1;
  const cases = casesRes.ok ? casesRes.data.cases : [];
  const evals = evalsRes.ok ? evalsRes.data.evals : [];
  const history = historyRes.ok ? historyRes.data.promotions : [];
  return (
    <>
      <PageHeader
        eyebrow={live ? <><LiveStatus /> <span className="font-mono">v{live.number}</span></> : null}
        title={<span className="wrap-anywhere">{agent.name}</span>}
        description={user.isDemo ? "This demo belongs to your anonymous identity. Use sample data only." : null}
        actions={
          live ? (
            <NewVersionDialog
              agentId={agent.id}
              nextNumber={nextNumber}
              providers={providers}
              tools={tools}
              base={{
                number: live.number,
                systemPrompt: live.system_prompt,
                model: live.model,
                tools: live.tools,
                maxSteps: live.max_steps,
              }}
            />
          ) : null
        }
      />

      {live ? (
        <VersionComparison
          key={nextNumber}
          agentId={agent.id}
          live={live}
          saved={agent.versions.filter((v) => !v.is_live)}
          caseCount={agent.case_count}
          rollbackVersion={agent.rollback_version}
          providers={providers}
        />
      ) : (
        <p className="text-sm text-warn">No live version. Comparison and evals need a live baseline.</p>
      )}

      <Section className="mt-8" title="Evals" description="Three trials per version on each case. Matching trials reuse earlier results.">
        {!evalsRes.ok ? (
          <LoadError message={evalsRes.error} />
        ) : evals.length === 0 ? (
          <EmptyState
            icon={<FlaskConical />}
            title="No evals yet"
            description={
              !agent.case_count
                ? "Save a finished run as a case to start an eval."
                : agent.versions.length < 2
                  ? "Save a new version to eval it against live."
                  : "Select a saved version to eval it against live."
            }
          />
        ) : (
          <ul className="@container divide-y divide-line rounded-md border border-line-strong">
            {evals.map((e) => (
              <li key={e.id}>
                <Link
                  href={`/app/evals/${e.id}`}
                  className="grid items-center gap-2 p-4 text-13 wrap-anywhere hover:bg-raised @xl:grid-cols-[5rem_1fr_1fr_auto]"
                >
                  <span><EvalStatus status={e.status} verdict={e.verdict} /></span>
                  <span>v{e.candidate_version} <span className="text-muted">vs baseline</span> v{e.baseline_version}</span>
                  <span className="font-mono text-xs text-muted">{scoreLine(e)}</span>
                  <span className="flex items-center gap-1 font-mono text-xs text-muted">
                    {e.id} <ArrowUpRight className="size-3" />
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </Section>

      <Section
        title={<span id="cases">{casesRes.ok ? `Cases (${cases.length})` : "Cases"}</span>}
        description="Each case checks a ticket against an expected category and tool rules."
      >
        {!casesRes.ok ? (
          <LoadError message={casesRes.error} />
        ) : cases.length === 0 ? (
          <p className="text-sm text-muted">No cases. Open a <Link className="underline" href="/app">finished run</Link> and save it as a case.</p>
        ) : (
          <ul className="@container divide-y divide-line rounded-md border border-line-strong">
            {cases.map((c) => (
              <li key={c.id} className="grid items-start gap-3 p-4 text-13 wrap-anywhere @xl:grid-cols-[2fr_1fr_auto]">
                <details>
                  <summary className="cursor-pointer text-fg">{c.name}</summary>
                  <p className="mt-2 whitespace-pre-wrap text-muted">{c.input.ticket}</p>
                </details>
                <div className="text-xs text-muted">
                  Expect <span className="font-mono text-fg">{c.expected.category}</span>
                  {c.expected.must_call?.map((name) => <div key={name}>Require <span className="font-mono">{name}</span></div>)}
                  {c.expected.must_not_call?.map((name) => <div key={name}>Forbid <span className="font-mono">{name}</span></div>)}
                </div>
                {c.source_run_id ? (
                  <Link href={`/app/runs/${c.source_run_id}`} className="flex items-center gap-1 font-mono text-xs text-muted hover:text-fg">
                    {c.source_run_id} <ArrowUpRight className="size-3" />
                  </Link>
                ) : (
                  <span className="text-xs text-muted">Seeded</span>
                )}
                <details className="min-w-0 @xl:col-span-3">
                  <summary className="w-fit cursor-pointer text-xs text-muted hover:text-fg">Remove case</summary>
                  <div className="mt-2 flex flex-wrap items-center justify-between gap-3 rounded-sm border border-line p-3">
                    <p className="max-w-xl text-xs text-muted">
                      Remove this case from future evals? Existing eval evidence stays available.
                      Passing evals containing this case will require a new evaluation before promotion.
                    </p>
                    <ActionButton action={removeCase} fields={{ agentId: agent.id, caseId: c.id }}
                      label="Confirm removal" pendingLabel="Removing…" variant="danger" />
                  </div>
                </details>
              </li>
            ))}
          </ul>
        )}
      </Section>

      <Section title="Live history" description="Recent promotions and rollbacks, newest first.">
        {!historyRes.ok ? (
          <LoadError message={historyRes.error} />
        ) : history.length === 0 ? (
          <p className="text-sm text-muted">No promotions or rollbacks yet.</p>
        ) : (
          <ol className="relative flex flex-col gap-4 border-l border-line pl-5">
            {history.map((p) => (
              <li key={p.id} className="relative">
                <span
                  aria-hidden="true"
                  className={`absolute top-1.5 -left-[1.4rem] size-2 rounded-full ring-4 ring-surface ${
                    p.kind === "promote" ? "bg-accent" : "bg-muted"
                  }`}
                />
                <p className="text-sm text-fg">
                  {p.kind === "promote" ? "Promoted" : "Rolled back"}{" "}
                  <span className="font-mono">
                    v{p.from_version} → v{p.to_version}
                  </span>
                </p>
                <p className="mt-0.5 font-mono text-xs wrap-anywhere text-muted">
                  {p.created_at.slice(0, 16).replace("T", " ")} UTC
                  {p.eval_id ? (
                    <>
                      {" · "}
                      <Link href={`/app/evals/${p.eval_id}`} className="hover:text-fg">
                        {p.eval_id}
                      </Link>
                    </>
                  ) : null}
                </p>
              </li>
            ))}
          </ol>
        )}
      </Section>
    </>
  );
}

function LoadError({ message }: { message: string }) {
  return <p role="alert" className="text-sm wrap-anywhere text-danger">{message}. Reload the page to retry.</p>;
}

function scoreLine(e: EvalSummary): string {
  if (e.status === "error") return e.error_message ?? "error";
  if (e.candidate_score === null || e.baseline_score === null) return "running…";
  return `${e.candidate_score.toFixed(2)} vs ${e.baseline_score.toFixed(2)} · ${e.case_count} cases`;
}

function PageSkeleton() {
  return (
    <div aria-hidden="true" className="flex flex-col gap-6">
      <Skeleton className="h-5 w-14" />
      <Skeleton className="h-9 w-64" />
      <Skeleton className="h-9 w-40" />
      <Skeleton className="h-48 w-full rounded-xl" />
    </div>
  );
}
