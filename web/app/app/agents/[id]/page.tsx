import { ArrowUpRight, Download, FilePen, FlaskConical } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import { Suspense } from "react";

import { AgentManage, ReleasePolicyForm } from "@/components/app/AgentSettings";
import { CaseImport } from "@/components/app/CaseImport";
import { CaseList } from "@/components/app/CaseList";
import { AgentConduit } from "@/components/app/conduit/AgentConduit";
import { EmptyState, PageHeader, Section } from "@/components/app/PageParts";
import { RunForm } from "@/components/app/RunForm";
import { EvalStatus, LiveStatus, RunStatus, Tag } from "@/components/app/StatusBadge";
import { TimeAgo } from "@/components/app/TimeAgo";
import { VersionComparison } from "@/components/app/VersionComparison";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { apiGet } from "@/lib/api";
import type { AgentConduit as AgentConduitData } from "@/lib/conduit";
import { plural } from "@/lib/format";
import type { ProvidersResponse } from "@/lib/models";
import type { AgentDetail, EvalCase, EvalSummary, Promotion } from "@/lib/release";
import { type ReleaseAccess, roleAtLeast } from "@/lib/roles";
import { inputPreview, type OutputPreset, type RunsPage } from "@/lib/runs";
import { requireUser } from "@/lib/session";

export const metadata: Metadata = { title: "Agent", robots: { index: false } };

export default function AgentPage({ params, searchParams }: PageProps<"/app/agents/[id]">) {
  return (
    <Suspense fallback={<PageSkeleton />}>
      <Agent params={params} searchParams={searchParams} />
    </Suspense>
  );
}

const CURSOR = /^[0-9T:.+\-Z ]+\|evr_[0-9a-f]{12}$/;

async function Agent({ params, searchParams }: PageProps<"/app/agents/[id]">) {
  const { id } = await params;
  const query = await searchParams;
  const user = await requireUser(`/app/agents/${id}`);
  if (!user.workspaceId) redirect("/onboarding");

  const path = `/agents/${encodeURIComponent(id)}`;
  const evalsBefore = typeof query.evals_before === "string" && CURSOR.test(query.evals_before) ? query.evals_before : null;
  const [agentRes, casesRes, evalsRes, historyRes, providersRes, accessRes, runsRes, conduitRes] = await Promise.all([
    apiGet<AgentDetail>(path),
    apiGet<{ cases: EvalCase[] }>(`${path}/cases`),
    apiGet<{ evals: EvalSummary[]; next_cursor?: string | null }>(
      `${path}/evals${evalsBefore ? `?before=${encodeURIComponent(evalsBefore)}` : ""}`,
    ),
    apiGet<{ promotions: Promotion[] }>(`${path}/promotions`),
    apiGet<ProvidersResponse>("/models/providers"),
    apiGet<ReleaseAccess>("/settings/release-access"),
    apiGet<RunsPage>(`/runs?agent_id=${encodeURIComponent(id)}&limit=8`),
    apiGet<AgentConduitData>(`${path}/conduit`),
  ]);
  const providers = providersRes.ok ? providersRes.data : null;
  if (!agentRes.ok) {
    if (agentRes.status === 404 || agentRes.status === 422) notFound();
    return <p className="text-sm text-danger">Couldn&apos;t load this agent: {agentRes.error}.</p>;
  }
  const agent = agentRes.data;
  const archived = Boolean(agent.archived_at);
  const live = agent.versions.find((v) => v.is_live);
  const preset: OutputPreset = agent.output_preset ?? "triage";
  const liveSchema = live?.output_schema?.preset === "json" ? (live.output_schema.schema ?? null) : null;
  const cases = casesRes.ok ? casesRes.data.cases : [];
  const evals = evalsRes.ok ? evalsRes.data.evals : [];
  const history = historyRes.ok ? historyRes.data.promotions : [];
  const runs = runsRes.ok ? runsRes.data.runs : [];
  // If access can't be loaded, the API still refuses: the button shows its error.
  const promoteDenied = accessRes.ok ? accessRes.data.promote_denied_reason : null;
  const versionParam = typeof query.version === "string" ? query.version : null;
  const tryVersion = agent.versions.find((v) => v.id === versionParam)?.id ?? null;
  const focusRun = query.run === "prefill" || Boolean(tryVersion);
  const agentTools = live?.tools ?? agent.tools ?? [];
  // Which Conduit identity this agent's calls use, and whether its tools drifted.
  const conduit = conduitRes.ok ? conduitRes.data : null;
  const showConduit = conduit?.enabled && (conduit.uses_conduit || conduit.own.connected);

  return (
    <>
      <PageHeader
        eyebrow={
          <>
            {live ? (
              <>
                <LiveStatus /> <span className="font-mono">v{live.number}</span>
              </>
            ) : null}
            {archived ? <Tag>Archived</Tag> : null}
            <span className="font-mono text-dim">{agent.slug}</span>
          </>
        }
        title={<span className="wrap-anywhere">{agent.name}</span>}
        description={user.isDemo ? "This demo belongs to your anonymous identity. Use sample data only." : null}
        actions={
          <>
            <AgentManage agentId={agent.id} name={agent.name} archived={archived} />
            {live && !archived ? (
              <Button asChild variant="primary">
                <Link href={`/app/agents/${agent.id}/versions/new?base=v${live.number}`}>
                  <FilePen />
                  New version
                </Link>
              </Button>
            ) : null}
          </>
        }
      />

      {archived ? (
        <p role="status" className="mb-6 rounded-sm border border-line-strong p-3 text-13 text-muted">
          Archived <TimeAgo iso={agent.archived_at as string} />. It takes no new runs, versions or evals, and stays out
          of metrics. Its history is below.
        </p>
      ) : null}
      {query.promoted === "1" && live ? (
        <p role="status" className="mb-6 rounded-sm border border-pass/40 p-3 text-13">
          Promoted. v{live.number} is live; new runs use it. Roll back from the comparison below if anything looks wrong.
        </p>
      ) : null}
      {query.created === "1" ? (
        <p role="status" className="mb-6 rounded-sm border border-accent/40 p-3 text-13">
          {agent.name} is ready. Run it on its sample input below, then save good and bad runs as cases.
        </p>
      ) : null}

      {live && !archived ? (
        <Section title={<span id="run">Run</span>} description="Run the live version, or try a saved one on one input.">
          <div className="max-w-3xl">
            <RunForm
              key={tryVersion ?? "live"}
              agentId={agent.id}
              sample={agent.sample_input}
              examples={agent.examples}
              versions={agent.versions.map((v) => ({ id: v.id, number: v.number, is_live: v.is_live }))}
              defaultVersionId={tryVersion}
              autoFocus={focusRun}
            />
          </div>
        </Section>
      ) : null}

      <Section
        title={<span id="recent-runs">Recent runs</span>}
        description="Traffic and tries, newest first. Save failed ones as cases so evals catch them."
        aside={
          <Link href={`/app/runs?agent=${agent.id}`} className="inline-flex items-center gap-1 text-13 text-muted hover:text-fg">
            All runs <ArrowUpRight className="size-3.5" />
          </Link>
        }
      >
        {!runsRes.ok ? (
          <LoadError message={runsRes.error} />
        ) : runs.length === 0 ? (
          <p className="text-sm text-muted">No runs yet.</p>
        ) : (
          <ul className="@container divide-y divide-line border-y border-line">
            {runs.map((run) => (
              <li key={run.id} className="grid items-center gap-2 py-2.5 text-13 @xl:grid-cols-[minmax(0,1fr)_auto_auto]">
                <Link href={`/app/runs/${run.id}`} className="min-w-0 truncate text-fg hover:text-accent">
                  {inputPreview(run.input, 140)}
                </Link>
                <span className="flex flex-wrap items-center gap-2 font-mono text-xs text-muted">
                  <RunStatus status={run.status} />
                  v{run.version}
                  {run.playground ? <Tag>Try</Tag> : null}
                  <TimeAgo iso={run.created_at} />
                </span>
                {run.status === "failed" && !archived ? (
                  <Link
                    href={`/app/runs/${run.id}#save-case`}
                    className="justify-self-end text-xs text-accent underline-offset-4 hover:underline"
                  >
                    Save as case
                  </Link>
                ) : (
                  <span />
                )}
              </li>
            ))}
          </ul>
        )}
      </Section>

      {live ? (
        <VersionComparison
          key={agent.versions.length}
          agentId={agent.id}
          live={live}
          saved={agent.versions.filter((v) => !v.is_live)}
          caseCount={agent.case_count}
          rollbackVersion={agent.rollback_version}
          rollbackDeniedReason={promoteDenied}
          providers={providers}
          archived={archived}
        />
      ) : (
        <p className="text-sm text-warn">No live version. Comparison and evals need a live baseline.</p>
      )}

      {showConduit && conduit ? (
        <Section className="mt-8" title="Conduit" description="Governed tools this agent calls through Conduit.">
          <AgentConduit
            agentId={agent.id}
            data={conduit}
            canManage={roleAtLeast(user.workspaceRole, "admin") && !archived}
            readOnly={user.isDemo}
          />
        </Section>
      ) : null}

      <Section
        className="mt-8"
        title="Evals"
        description={`${plural(agent.release_policy?.trials ?? 3, "trial")} per version on each case. Matching trials reuse earlier results.`}
      >
        {!evalsRes.ok ? (
          <LoadError message={evalsRes.error} />
        ) : evals.length === 0 ? (
          <EmptyState
            icon={<FlaskConical />}
            title={evalsBefore ? "No older evals" : "No evals yet"}
            description={
              !agent.case_count
                ? "Save a finished run as a case, or add cases, to start an eval."
                : agent.versions.length < 2
                  ? "Save a new version to eval it against live."
                  : "Select a saved version to eval it against live."
            }
          />
        ) : (
          <>
            <ul className="@container divide-y divide-line rounded-md border border-line-strong">
              {evals.map((e) => (
                <li key={e.id}>
                  <Link
                    href={`/app/evals/${e.id}`}
                    className="grid items-center gap-2 p-4 text-13 wrap-anywhere hover:bg-raised @xl:grid-cols-[5rem_1fr_1fr_auto]"
                  >
                    <span>
                      <EvalStatus status={e.status} verdict={e.verdict} />
                    </span>
                    <span>
                      v{e.candidate_version} <span className="text-muted">vs baseline</span> v{e.baseline_version}
                    </span>
                    <span className="font-mono text-xs text-muted">{scoreLine(e)}</span>
                    <span className="flex items-center gap-1 font-mono text-xs text-muted">
                      <TimeAgo iso={e.created_at} /> <ArrowUpRight className="size-3" />
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
            <div className="mt-3 flex gap-4 text-13">
              {evalsBefore ? (
                <Link href={`/app/agents/${agent.id}`} className="text-muted hover:text-fg">
                  Newest evals
                </Link>
              ) : null}
              {evalsRes.data.next_cursor ? (
                <Link
                  href={`/app/agents/${agent.id}?evals_before=${encodeURIComponent(evalsRes.data.next_cursor)}`}
                  className="text-muted hover:text-fg"
                >
                  Older evals
                </Link>
              ) : null}
            </div>
          </>
        )}
      </Section>

      <Section
        title={<span id="cases">{casesRes.ok ? `Cases (${cases.length})` : "Cases"}</span>}
        description={
          preset === "triage"
            ? "Each case checks an input against an expected category and tool rules."
            : "Each case checks an input against JSON-path checks on the output and tool rules."
        }
        aside={
          <div className="flex flex-wrap items-center gap-2">
            <CaseImport agentId={agent.id} agentSlug={agent.slug} preset={preset} schema={liveSchema} mode="lines" disabled={archived} />
            <CaseImport agentId={agent.id} agentSlug={agent.slug} preset={preset} schema={liveSchema} mode="file" disabled={archived} />
            {cases.length ? (
              <Button asChild size="sm" variant="ghost">
                <a href={`/api/cases/${agent.id}`} download={`${agent.slug}-cases.jsonl`}>
                  <Download />
                  Export
                </a>
              </Button>
            ) : null}
          </div>
        }
      >
        {!casesRes.ok ? (
          <LoadError message={casesRes.error} />
        ) : cases.length === 0 ? (
          <p className="text-sm text-muted">
            No cases. Add inputs above, or open a run in{" "}
            <Link className="underline" href="#recent-runs">
              Recent runs
            </Link>{" "}
            and save it as a case.
          </p>
        ) : (
          <CaseList agentId={agent.id} cases={cases} preset={preset} agentTools={agentTools} readOnly={archived} />
        )}
      </Section>

      <Section
        title="Release policy"
        description="How strict the gate is before a version can be promoted over live."
      >
        <ReleasePolicyForm
          agentId={agent.id}
          policy={agent.release_policy}
          serverTolerance={evals[0]?.tolerance ?? null}
          serverCostLimit={evals[0]?.max_cost_increase ?? null}
          deniedReason={archived ? "Restore the agent to change its policy." : promoteDenied}
        />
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
                  <TimeAgo iso={p.created_at} />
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
