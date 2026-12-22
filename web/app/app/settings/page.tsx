import { TriangleAlert } from "lucide-react";
import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { type ReactNode, Suspense } from "react";

import { PageHeader, Section } from "@/components/app/PageParts";
import { ConduitConnection } from "@/components/app/settings/ConduitConnection";
import { ProviderKeys } from "@/components/app/settings/ProviderKeys";
import { SpendCap } from "@/components/app/settings/SpendCap";
import { Tag } from "@/components/app/StatusBadge";
import { Skeleton } from "@/components/ui/skeleton";
import { apiGet } from "@/lib/api";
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
import { requireUser } from "@/lib/session";
import { cn } from "@/lib/utils";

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

  const [keysRes, providersRes, spendRes, conduitRes] = await Promise.all([
    apiGet<ModelKeysResponse>("/settings/model-keys"),
    apiGet<ProvidersResponse>("/models/providers"),
    apiGet<SpendResponse>("/settings/spend"),
    apiGet<ConduitResponse>("/settings/conduit"),
  ]);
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
        tone="Model keys, spending and Conduit"
        description="Tracebase is free to use: paid models run on a key you bring and bill your own provider account. With no key, the offline models run everything, including runs, traces, evals and the release gate."
        actions={user.isDemo ? <Tag>Demo · read-only</Tag> : null}
      />

      <div className="flex flex-col gap-3 pb-8 empty:hidden">
        {user.isDemo ? (
          <Notice title="Demo sessions can't store keys">
            Demo runs use the offline models only. Sign in with an account to add a key for this workspace or for
            yourself.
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

      <div id="keys" className="scroll-mt-16">
        <Section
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
            <ConduitConnection connection={conduitRes.data} readOnly={user.isDemo} />
          )}
        </Section>
      </div>

      <div id="spend" className="scroll-mt-16">
        <Section
          title="Daily spend cap"
          description="An optional limit on what this project's paid model turns can cost per UTC day. It covers every key in the project."
        >
          {spendRes.ok ? (
            <SpendCap spend={spendRes.data} readOnly={user.isDemo} />
          ) : (
            <p role="alert" className="text-sm text-danger">
              Couldn&apos;t load spending: {spendRes.error}. Reload the page to retry.
            </p>
          )}
        </Section>
      </div>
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
