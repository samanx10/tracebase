import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { Suspense } from "react";

import { NewAgentForm } from "@/components/app/NewAgentForm";
import { PageHeader } from "@/components/app/PageParts";
import { Skeleton } from "@/components/ui/skeleton";
import { apiGet } from "@/lib/api";
import type { ToolsResponse } from "@/lib/conduit";
import type { ProvidersResponse } from "@/lib/models";
import type { AgentsResponse } from "@/lib/runs";
import { requireUser } from "@/lib/session";
import type { TemplatesResponse } from "@/lib/templates";

export const metadata: Metadata = { title: "New agent", robots: { index: false } };

export default function NewAgentPage({ searchParams }: PageProps<"/app/agents/new">) {
  return (
    <Suspense fallback={<FormSkeleton />}>
      <NewAgent searchParams={searchParams} />
    </Suspense>
  );
}

async function NewAgent({ searchParams }: Pick<PageProps<"/app/agents/new">, "searchParams">) {
  const user = await requireUser("/app/agents/new");
  if (!user.workspaceId) redirect("/onboarding");
  const { provider, template } = await searchParams;
  const [templatesRes, providersRes, toolsRes, agentsRes] = await Promise.all([
    apiGet<TemplatesResponse>("/agents/templates"),
    apiGet<ProvidersResponse>("/models/providers"),
    apiGet<ToolsResponse>("/tools"),
    apiGet<AgentsResponse>("/agents?archived=include"),
  ]);
  return (
    <>
      <PageHeader
        title="New agent"
        description="Pick a starting point, name it, and choose the model. You can run it as soon as it's created."
      />
      {templatesRes.ok ? (
        <NewAgentForm
          templates={templatesRes.data.templates}
          providers={providersRes.ok ? providersRes.data : null}
          tools={toolsRes.ok ? toolsRes.data : null}
          takenSlugs={agentsRes.ok ? agentsRes.data.agents.map((a) => a.slug) : []}
          preferredProvider={typeof provider === "string" ? provider : null}
          initialTemplate={typeof template === "string" ? template : null}
        />
      ) : (
        <p role="alert" className="text-sm text-danger">
          Couldn&apos;t load the templates: {templatesRes.error}. Reload the page to retry.
        </p>
      )}
    </>
  );
}

function FormSkeleton() {
  return (
    <div aria-hidden="true" className="flex flex-col gap-6">
      <Skeleton className="h-9 w-48" />
      <div className="grid gap-3 md:grid-cols-3">
        <Skeleton className="h-32" />
        <Skeleton className="h-32" />
        <Skeleton className="h-32" />
      </div>
      <Skeleton className="h-9 w-96 max-w-full" />
    </div>
  );
}
