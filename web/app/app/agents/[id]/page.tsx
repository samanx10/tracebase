import { ArrowUpRight, FlaskConical, Undo2 } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import { Suspense } from "react";

import { rollback, startEval } from "@/app/app/release-actions";
import { ActionButton } from "@/components/app/ActionButton";
import { EmptyState, PageHeader, Section } from "@/components/app/PageParts";
import { EvalStatus, LiveStatus } from "@/components/app/StatusBadge";
import { NewVersionDialog } from "@/components/app/VersionForm";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { apiGet } from "@/lib/api";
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
  const [agentRes, casesRes, evalsRes, historyRes] = await Promise.all([
    apiGet<AgentDetail>(path),
    apiGet<{ cases: EvalCase[] }>(`${path}/cases`),
    apiGet<{ evals: EvalSummary[] }>(`${path}/evals`),
    apiGet<{ promotions: Promotion[] }>(`${path}/promotions`),
  ]);
  if (!agentRes.ok) {
    if (agentRes.status === 404 || agentRes.status === 422) notFound();
    return <p className="text-sm text-danger">Couldn&apos;t load this agent: {agentRes.error}.</p>;
  }
  const agent = agentRes.data;
  const live = agent.versions.find((v) => v.is_live) ?? agent.versions[agent.versions.length - 1];
  const nextNumber = Math.max(0, ...agent.versions.map((v) => v.number)) + 1;
  const cases = casesRes.ok ? casesRes.data.cases : [];
  const evals = evalsRes.ok ? evalsRes.data.evals : [];
  const history = historyRes.ok ? historyRes.data.promotions : [];
  // The live version can be rolled back when a promotion put it there.
  const canRollBack = history.length > 0 && history[0].kind === "promote";

  return (
    <>
      <PageHeader
        eyebrow={<LiveStatus />}
        title={agent.name}
        tone={`v${agent.live_version} is live.`}
        description="Change the agent by saving a new version, eval it against the live one on the cases below, and promote it only if the gate passes. Runs always use the live version."
        actions={
          live ? (
            <NewVersionDialog
              agentId={agent.id}
              nextNumber={nextNumber}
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

      <Section
        title="Versions"
        description="Immutable. Eval a candidate against the live version; roll back undoes the last promotion."
      >
        <Card className="gap-0 overflow-hidden py-0">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Version</TableHead>
                <TableHead>Model and tools</TableHead>
                <TableHead>Hash</TableHead>
                <TableHead className="text-right">Action</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {agent.versions.map((v) => (
                <TableRow key={v.id}>
                  <TableCell>
                    <span className="flex items-center gap-2 font-mono text-sm text-fg">
                      v{v.number}
                      {v.is_live ? <LiveStatus /> : null}
                    </span>
                  </TableCell>
                  <TableCell className="font-mono text-xs text-muted">
                    {v.model} · {v.tools.join(", ") || "no tools"} · {v.max_steps} steps
                  </TableCell>
                  <TableCell className="font-mono text-xs text-dim">{v.content_hash.slice(0, 8)}</TableCell>
                  <TableCell className="text-right">
                    {v.is_live ? (
                      canRollBack ? (
                        <ActionButton
                          action={rollback}
                          fields={{ agentId: agent.id }}
                          label="Roll back"
                          pendingLabel="Rolling back…"
                          icon={<Undo2 />}
                        />
                      ) : (
                        <span className="text-xs text-dim">Serving traffic</span>
                      )
                    ) : (
                      <ActionButton
                        action={startEval}
                        fields={{ agentId: agent.id, versionId: v.id }}
                        label="Eval against live"
                        pendingLabel="Starting…"
                        icon={<FlaskConical />}
                      />
                    )}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </Card>
      </Section>

      <Section title="Evals" description="Each eval runs every case on the candidate and on the live version, then gates.">
        {evals.length === 0 ? (
          <EmptyState
            icon={<FlaskConical />}
            title="No evals yet"
            description="Save a new version, then eval it against the live one."
          />
        ) : (
          <Card className="gap-0 overflow-hidden py-0">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Verdict</TableHead>
                  <TableHead>Comparison</TableHead>
                  <TableHead className="text-right">Score</TableHead>
                  <TableHead className="text-right">Eval</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {evals.map((e) => (
                  <TableRow key={e.id} className="relative cursor-pointer">
                    <TableCell>
                      <EvalStatus status={e.status} verdict={e.verdict} />
                    </TableCell>
                    <TableCell className="text-sm text-fg">
                      <Link href={`/app/evals/${e.id}`} className="after:absolute after:inset-0">
                        v{e.candidate_version} <span className="text-muted">vs live</span> v{e.baseline_version}
                      </Link>
                    </TableCell>
                    <TableCell className="text-right font-mono text-xs text-muted">{scoreLine(e)}</TableCell>
                    <TableCell className="text-right font-mono text-xs text-dim">
                      <span className="inline-flex items-center gap-1">
                        {e.id}
                        <ArrowUpRight className="size-3" />
                      </span>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </Card>
        )}
      </Section>

      <Section
        title={`Cases (${cases.length})`}
        description="Save a finished run with its expected category and tool rules."
      >
        {cases.length === 0 ? (
          <p className="text-sm text-muted">No cases. Open a run and save it as a case.</p>
        ) : (
          <Card className="gap-0 overflow-hidden py-0">
            <Table className="table-fixed">
              <TableHeader>
                <TableRow>
                  <TableHead className="w-[55%]">Ticket</TableHead>
                  <TableHead>Expected</TableHead>
                  <TableHead className="text-right">Source</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {cases.map((c) => (
                  <TableRow key={c.id}>
                    <TableCell className="truncate text-sm text-fg" title={c.input.ticket}>
                      {c.name}
                    </TableCell>
                    <TableCell className="whitespace-normal break-words font-mono text-xs text-fg">
                      {c.expected.category}
                      {c.expected.must_call?.map((name) => <div key={name}>Require {name}</div>)}
                      {c.expected.must_not_call?.map((name) => <div key={name}>Forbid {name}</div>)}
                    </TableCell>
                    <TableCell className="text-right font-mono text-xs text-muted">
                      {c.source_run_id ? (
                        <Link href={`/app/runs/${c.source_run_id}`} className="hover:text-fg">
                          {c.source_run_id}
                        </Link>
                      ) : (
                        "seeded"
                      )}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </Card>
        )}
      </Section>

      {history.length > 0 ? (
        <Section title="Live history" description="Every move of the live pointer, newest first.">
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
                <p className="mt-0.5 font-mono text-xs text-muted">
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
        </Section>
      ) : null}
    </>
  );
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
