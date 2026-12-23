import type { Metadata } from "next";
import { notFound, redirect } from "next/navigation";
import { Suspense } from "react";

import { PageHeader } from "@/components/app/PageParts";
import { VersionEditor } from "@/components/app/VersionEditor";
import { Skeleton } from "@/components/ui/skeleton";
import { apiGet } from "@/lib/api";
import type { ToolsResponse } from "@/lib/conduit";
import { type ProvidersResponse } from "@/lib/models";
import type { AgentDetail } from "@/lib/release";
import { requireUser } from "@/lib/session";
import { defaultModel } from "@/lib/templates";

export const metadata: Metadata = { title: "New version", robots: { index: false } };

export default function NewVersionPage({ params, searchParams }: PageProps<"/app/agents/[id]/versions/new">) {
  return (
    <Suspense fallback={<EditorSkeleton />}>
      <NewVersion params={params} searchParams={searchParams} />
    </Suspense>
  );
}

async function NewVersion({ params, searchParams }: PageProps<"/app/agents/[id]/versions/new">) {
  const { id } = await params;
  const user = await requireUser(`/app/agents/${id}/versions/new`);
  if (!user.workspaceId) redirect("/onboarding");
  const { base: baseParam, provider, preset } = await searchParams;
  const [agentRes, providersRes, toolsRes] = await Promise.all([
    apiGet<AgentDetail>(`/agents/${encodeURIComponent(id)}`),
    apiGet<ProvidersResponse>("/models/providers"),
    // The agent's own Conduit identity's grants, if it has one.
    apiGet<ToolsResponse>(`/tools?agent_id=${encodeURIComponent(id)}`),
  ]);
  if (!agentRes.ok) {
    if (agentRes.status === 404 || agentRes.status === 422) notFound();
    return <p className="text-sm text-danger">Couldn&apos;t load this agent: {agentRes.error}.</p>;
  }
  const agent = agentRes.data;
  if (agent.archived_at) redirect(`/app/agents/${agent.id}`);
  const wanted = typeof baseParam === "string" ? Number(baseParam.replace(/^v/, "")) : NaN;
  const base = agent.versions.find((v) => v.number === wanted) ?? agent.versions.find((v) => v.is_live) ?? agent.versions[0];
  if (!base) notFound();
  const nextNumber = Math.max(0, ...agent.versions.map((v) => v.number)) + 1;
  const providers = providersRes.ok ? providersRes.data : null;
  const preferred = typeof provider === "string" ? provider : null;
  // The first-run checklist's suggested changes (TUX-13).
  const badChange =
    preset === "bad-change" && base.system_prompt.includes("security|")
      ? base.system_prompt.replace("security|", "")
      : null;
  const riskyTools =
    preset === "risky-tool" && !base.tools.includes("reset_password") ? [...base.tools, "reset_password"] : null;

  return (
    <>
      <PageHeader
        title={`New version of ${agent.name}`}
        description={
          badChange
            ? `This change drops "security" from the categories v${base.number} may answer. Save and eval it: the gate should block it.`
            : riskyTools
              ? "This change adds reset_password, a high-risk tool: each call waits for a person to approve it."
              : `Starting from v${base.number}${base.is_live ? " (live)" : ""}. Your changes are kept in this browser until you save.`
        }
      />
      <VersionEditor
        agentId={agent.id}
        agentName={agent.name}
        base={{
          id: base.id,
          number: base.number,
          systemPrompt: base.system_prompt,
          model: base.model,
          tools: base.tools,
          maxSteps: base.max_steps,
          outputSchema: base.output_schema ?? null,
        }}
        nextNumber={nextNumber}
        providers={providers}
        tools={toolsRes.ok ? toolsRes.data : null}
        canEval={agent.case_count > 0 && agent.live_version_id !== null}
        initialModel={preferred ? defaultModel({ model: base.model }, providers, preferred) : null}
        initialPrompt={badChange}
        initialTools={riskyTools}
      />
    </>
  );
}

function EditorSkeleton() {
  return (
    <div aria-hidden="true" className="flex flex-col gap-6">
      <Skeleton className="h-9 w-72" />
      <Skeleton className="h-96 w-full rounded-md" />
    </div>
  );
}
