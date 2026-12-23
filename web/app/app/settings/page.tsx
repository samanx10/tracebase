import { TriangleAlert } from "lucide-react";
import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { type ReactNode, Suspense } from "react";

import { PageHeader, Section } from "@/components/app/PageParts";
import { Activity } from "@/components/app/settings/Activity";
import { ApiTokens } from "@/components/app/settings/ApiTokens";
import { Members } from "@/components/app/settings/Members";
import { Project } from "@/components/app/settings/Project";
import { ConduitConnection } from "@/components/app/settings/ConduitConnection";
import { ProviderKeys } from "@/components/app/settings/ProviderKeys";
import { ReleaseAccess } from "@/components/app/settings/ReleaseAccess";
import { SpendCap } from "@/components/app/settings/SpendCap";
import { Webhooks } from "@/components/app/settings/Webhooks";
import { Tag } from "@/components/app/StatusBadge";
import { Skeleton } from "@/components/ui/skeleton";
import { apiGet } from "@/lib/api";
import type { ApiTokensResponse } from "@/lib/api-tokens";
import { personLabel } from "@/lib/members";
import { loadMembers } from "@/lib/members-data";
import type { ConduitConnection as ConduitResponse } from "@/lib/conduit";
import {
  type KeyScope,
  type KeySummary,
  type ModelKeysResponse,
  PROVIDER_HINT,
  PROVIDER_LABEL,
  type ProvidersResponse,
  type SpendResponse,
} from "@/lib/models";
import { type ReleaseAccess as ReleaseAccessResponse, ROLE_LABEL, roleAtLeast } from "@/lib/roles";
import { requireUser } from "@/lib/session";
import type { SettingsEventsResponse } from "@/lib/settings-events";
import { shellAgents } from "@/lib/shell-data";
import { site } from "@/lib/site";
import { cn } from "@/lib/utils";
import type { WebhooksResponse } from "@/lib/webhooks";

export const metadata: Metadata = { title: "Settings", robots: { index: false } };

export default function SettingsPage() {
  return (
    <Suspense fallback={<PageSkeleton />}>
      <Settings />
    </Suspense>
  );
}

async function Settings() {
  const user = await requireUser("/app/settings");
  if (!user.workspaceId) redirect("/onboarding");

  // Members see workspace settings but change only their own keys (the API enforces it too).
  const admin = roleAtLeast(user.workspaceRole, "admin");
  const [keysRes, providersRes, spendRes, conduitRes, accessRes, tokensRes, eventsRes, webhooksRes] = await Promise.all([
    apiGet<ModelKeysResponse>("/settings/model-keys"),
    apiGet<ProvidersResponse>("/models/providers"),
    apiGet<SpendResponse>("/settings/spend"),
    apiGet<ConduitResponse>("/settings/conduit"),
    apiGet<ReleaseAccessResponse>("/settings/release-access"),
    admin ? apiGet<ApiTokensResponse>("/settings/api-tokens") : null,
    admin ? apiGet<SettingsEventsResponse>("/settings/events?limit=20") : null,
    admin && !user.isDemo ? apiGet<WebhooksResponse>("/settings/webhooks") : null,
  ]);
  const team = user.isDemo ? null : await loadMembers(user.workspaceId, admin);
  // "Try it" after a key works opens a new version of the first agent.
  const tryAgentId = (await shellAgents())[0]?.id ?? null;
  // user id -> who, for "created by" and "set by" lines.
  const people: Record<string, string> = Object.fromEntries(
    (team?.members ?? []).map((m) => [m.userId, m.userId === user.id ? "you" : personLabel(m)]),
  );
  people[user.id] = "you";
  // Where CI reaches the API; API_URL is often an internal address (compose, Cloud Run).
  const apiPublicUrl = process.env.API_PUBLIC_URL ?? process.env.API_URL ?? "http://localhost:8000";
  const ciGateDocs = site.links.github ? `${site.links.github}/blob/main/docs/CI-GATE.md` : null;
  const byok = keysRes.ok ? keysRes.data.byok_enabled : providersRes.ok ? providersRes.data.byok_enabled : true;
  const readOnly = user.isDemo || !byok || !keysRes.ok;
  const providers = providersRes.ok ? providersRes.data.providers : [];
  const vertex = providers.find((p) => p.id === "vertex" && p.available);
  const fake = providers.find((p) => p.id === "fake");

  const byProvider = new Map<string, Partial<Record<KeyScope, KeySummary>>>();
  for (const key of keysRes.ok ? keysRes.data.keys : []) {
    byProvider.set(key.provider, { ...byProvider.get(key.provider), [key.scope]: key });
  }
  const keyProviders = (["anthropic", "openai", "gemini"] as const).map((id) => {
    const info = providers.find((p) => p.id === id);
    return { id, label: info?.label ?? PROVIDER_LABEL[id], verifyModel: info?.verify_model ?? null };
  });

  return (
    <>
      <PageHeader
        title="Settings"
        tone="People, model keys, spending and Conduit"
        description="Tracebase is free to use: paid models run on a key you bring and bill your own provider account. With no key, the offline models run everything, including runs, traces, evals and the release gate."
        actions={user.isDemo ? <Tag>Demo · read-only</Tag> : <Tag>{ROLE_LABEL[user.workspaceRole]}</Tag>}
      />

      <div className="flex flex-col gap-3 pb-8 empty:hidden">
        {user.isDemo ? (
          <Notice title="Demo sessions can't store keys">
            Demo runs use the offline models only. Sign in with an account to add a key for this workspace or for
            yourself.
          </Notice>
        ) : null}
        {!user.isDemo && !admin ? (
          <Notice title="Some settings need an admin">
            Workspace keys, the spend cap, the Conduit connection and release access are managed by this
            workspace&apos;s admins. You can still add a key just for yourself.
          </Notice>
        ) : null}
        {!byok ? (
          <Notice title="This server can't store model keys" tone="warn">
            Whoever runs this server needs to set <code className="font-mono text-xs text-fg">TRACEBASE_SECRETS_KEY</code>{" "}
            (32 random bytes, base64) on the API. Until then only the offline models run here.
          </Notice>
        ) : null}
        {keysRes.ok && keysRes.data.insecure_dev_key ? (
          <Notice title="Development sealing key" tone="warn">
            Keys on this server are encrypted with a public development key (
            <code className="font-mono text-xs text-fg">TRACEBASE_INSECURE_DEV_SECRETS</code>). Store test keys only, and
            never run a shared server this way.
          </Notice>
        ) : null}
        {!keysRes.ok ? (
          <p role="alert" className="text-sm text-danger">
            Couldn&apos;t load model keys: {keysRes.error}. Reload the page to retry.
          </p>
        ) : null}
      </div>

      {user.isDemo ? null : (
        <>
          <div id="project" className="scroll-mt-16">
            <Section layout="settings" title="Project" description="Everyone in a project shares its agents, runs, cases, evals and workspace keys.">
              <Project
                id={user.workspaceId}
                name={user.workspaceName ?? ""}
                role={user.workspaceRole}
                memberCount={team?.members.length ?? 1}
              />
            </Section>
          </div>

          <div id="members" className="scroll-mt-16">
            <Section
              layout="settings"
              title="Members"
              description="Members run, build and evaluate. Admins also manage people, workspace keys, the spend cap, Conduit, API tokens and release access. The owner can do everything."
            >
              {team ? (
                <Members
                  members={team.members}
                  invitations={team.invitations}
                  me={{ userId: user.id, role: user.workspaceRole }}
                />
              ) : (
                <p role="alert" className="text-sm text-danger">
                  Couldn&apos;t load members. Reload the page to retry.
                </p>
              )}
            </Section>
          </div>
        </>
      )}

      <div id="keys" className="scroll-mt-16">
        <Section
          layout="settings"
          title="Model keys"
          description="A run uses its creator's own key for the provider, else the workspace key. Evals use the key of whoever starts them. After saving, only a key's last four characters are ever shown."
        >
          <div className="flex flex-col gap-4">
            <div className="flex flex-col gap-1 rounded-md border border-line p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-sm font-medium text-fg">{fake?.label ?? PROVIDER_LABEL.fake}</h3>
                <Tag>Offline · free · no key</Tag>
              </div>
              <p className="text-13 text-muted">
                {PROVIDER_HINT.fake} Use <code className="font-mono text-xs text-fg">fake:triage</code> in a version.
              </p>
            </div>
            {keyProviders.map((p) => (
              <ProviderKeys
                key={p.id}
                provider={p.id}
                label={p.label}
                hint={PROVIDER_HINT[p.id]}
                verifyModel={p.verifyModel}
                keys={byProvider.get(p.id) ?? {}}
                readOnly={readOnly}
                workspaceLocked={!admin}
                tryAgentId={tryAgentId}
              />
            ))}
            {vertex ? (
              <div className="flex flex-col gap-1 rounded-md border border-line p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-sm font-medium text-fg">{vertex.label}</h3>
                  <Tag>Server credentials</Tag>
                </div>
                <p className="text-13 text-muted">{PROVIDER_HINT.vertex}</p>
              </div>
            ) : null}
          </div>
        </Section>
      </div>

      <div id="conduit" className="scroll-mt-16">
        <Section
          layout="settings"
          title="Conduit"
          description="Give versions governed tools from a Conduit gateway. Calls run as one Conduit agent for the whole workspace, and Conduit decides who may do what: high-risk calls wait there for a person to approve, never here."
        >
          {!conduitRes.ok ? (
            <p role="alert" className="text-sm text-danger">
              Couldn&apos;t load the Conduit connection: {conduitRes.error}. Reload the page to retry.
            </p>
          ) : !conduitRes.data.enabled ? (
            <Notice title="This server can't store Conduit credentials" tone="warn">
              Whoever runs this server needs to set <code className="font-mono text-xs text-fg">TRACEBASE_SECRETS_KEY</code>{" "}
              on the API first.
            </Notice>
          ) : (
            <ConduitConnection connection={conduitRes.data} readOnly={user.isDemo} canManage={admin} />
          )}
        </Section>
      </div>

      <div id="spend" className="scroll-mt-16">
        <Section
          layout="settings"
          title="Daily spend cap"
          description="An optional limit on what this project's paid model turns can cost per UTC day. It covers every key in the project."
        >
          {spendRes.ok ? (
            <SpendCap spend={spendRes.data} readOnly={user.isDemo || !admin} />
          ) : (
            <p role="alert" className="text-sm text-danger">
              Couldn&apos;t load spending: {spendRes.error}. Reload the page to retry.
            </p>
          )}
        </Section>
      </div>

      <div id="release" className="scroll-mt-16">
        <Section
          layout="settings"
          title="Release access"
          description="Who can move an agent's live version. A promotion always needs a passing eval against live; a rollback undoes the last promotion."
        >
          {accessRes.ok ? (
            <ReleaseAccess access={accessRes.data} readOnly={user.isDemo} />
          ) : (
            <p role="alert" className="text-sm text-danger">
              Couldn&apos;t load release access: {accessRes.error}. Reload the page to retry.
            </p>
          )}
        </Section>
      </div>

      <div id="api-tokens" className="scroll-mt-16">
        <Section
          layout="settings"
          title="API tokens"
          description="For CI and scripts: a token calls the Tracebase API as this project, limited to the scopes you pick. Each one is shown once."
        >
          {user.isDemo ? (
            <p className="text-13 text-muted">Demo sessions can&apos;t create API tokens. Sign in to use your own workspace.</p>
          ) : !tokensRes ? (
            <p className="text-13 text-muted">Workspace admins create and revoke API tokens. Ask one if your CI needs a token.</p>
          ) : tokensRes.ok ? (
            <ApiTokens
              tokens={tokensRes.data.tokens}
              apiUrl={apiPublicUrl}
              docsUrl={ciGateDocs}
              people={people}
              lockedReason={null}
            />
          ) : (
            <p role="alert" className="text-sm text-danger">
              Couldn&apos;t load API tokens: {tokensRes.error}. Reload the page to retry.
            </p>
          )}
        </Section>
      </div>

      {user.isDemo ? null : (
        <div id="webhooks" className="scroll-mt-16">
          <Section
            layout="settings"
            title="Webhooks"
            description="Send eval verdicts, approval requests and failed runs to a URL you choose, signed with a per-endpoint secret."
          >
            <Webhooks
              data={webhooksRes?.ok ? webhooksRes.data : null}
              canManage={admin}
              loadError={webhooksRes && !webhooksRes.ok ? webhooksRes.error : null}
            />
          </Section>
        </div>
      )}

      {eventsRes ? (
        <div id="activity" className="scroll-mt-16">
          <Section
            layout="settings"
            title="Activity"
            description="Recent changes to keys, spending, Conduit, release access, API tokens and webhooks, and who made them."
          >
            {eventsRes.ok ? (
              <Activity events={eventsRes.data.events} people={people} />
            ) : (
              <p role="alert" className="text-sm text-danger">
                Couldn&apos;t load activity: {eventsRes.error}. Reload the page to retry.
              </p>
            )}
          </Section>
        </div>
      ) : null}
    </>
  );
}

function Notice({ title, tone, children }: { title: string; tone?: "warn"; children: ReactNode }) {
  return (
    <div className={cn("flex gap-3 rounded-md border p-4 text-sm", tone === "warn" ? "border-warn/40" : "border-line-strong")}>
      <TriangleAlert aria-hidden="true" className={cn("mt-0.5 size-4 shrink-0", tone === "warn" ? "text-warn" : "text-dim")} />
      <div>
        <p className={tone === "warn" ? "font-medium text-warn" : "font-medium text-fg"}>{title}</p>
        <p className="mt-1 text-muted">{children}</p>
      </div>
    </div>
  );
}

function PageSkeleton() {
  return (
    <div aria-hidden="true" className="flex flex-col gap-6">
      <Skeleton className="h-9 w-48" />
      <Skeleton className="h-5 w-96 max-w-full" />
      <Skeleton className="h-64 w-full rounded-xl" />
    </div>
  );
}
