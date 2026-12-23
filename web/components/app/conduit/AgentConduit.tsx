"use client";

import Link from "next/link";
import { useActionState, useEffect, useState } from "react";

import { type ConduitSpecsState, type DriftResult, loadConduitDrift, refreshConduitSpecs } from "@/app/app/conduit-actions";
import { useNow } from "@/components/app/conduit/hooks";
import { ConduitConnection } from "@/components/app/settings/ConduitConnection";
import { StatusDot } from "@/components/app/StatusBadge";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { type AgentConduit as AgentConduitData, healthLine } from "@/lib/conduit";
import { settingsHref } from "@/lib/models";

const CHANGE: Record<string, string> = {
  changed: "changed in Conduit",
  added: "not frozen in this version",
  not_granted: "no longer granted",
};

/**
 * The agent's Conduit identity (XDX-15) and whether its live version's Conduit tools
 * still match Conduit (TPR-07). Admins can give the agent its own Conduit agent;
 * anyone who can make versions can refresh the tools into a new one.
 */
export function AgentConduit({
  agentId,
  data,
  canManage,
  readOnly,
}: {
  agentId: string;
  data: AgentConduitData;
  canManage: boolean;
  readOnly: boolean;
}) {
  const [drift, setDrift] = useState<DriftResult | null>(null);
  const [refreshed, refresh, refreshing] = useActionState<ConduitSpecsState, FormData>(refreshConduitSpecs, { error: null });
  const now = useNow();
  const own = data.own.connected ? data.own : null;
  const workspace = data.workspace && data.workspace.connected ? data.workspace : null;
  const effective = own ?? workspace;
  const hasConnection = Boolean(effective);

  useEffect(() => {
    if (!data.uses_conduit || !hasConnection) return;
    let cancelled = false;
    void loadConduitDrift(agentId).then((out) => {
      if (!cancelled) setDrift(out);
    });
    return () => {
      cancelled = true;
    };
    // Checked once per visit, and again after a refresh made a new version.
  }, [agentId, data.uses_conduit, hasConnection, refreshed.message]);

  if (!data.enabled) return null;
  const health = effective ? healthLine(effective.health, now ?? Date.parse(effective.updated_at)) : null;
  const changed = drift?.ok && drift.drift.changed ? drift.drift : null;

  return (
    <div className="flex flex-col gap-4">
      <p className="text-13 text-muted">
        {own ? (
          <>
            Calls Conduit as <span className="text-fg">its own Conduit agent</span>{" "}
            <code className="font-mono text-xs text-fg">{own.client_id}</code>.
          </>
        ) : workspace ? (
          <>
            Calls Conduit as the <span className="text-fg">workspace&apos;s Conduit agent</span>{" "}
            <code className="font-mono text-xs text-fg">{workspace.client_id}</code>.
          </>
        ) : (
          <>
            No Conduit connection.{" "}
            <Link href={settingsHref("conduit")} className="text-accent underline-offset-4 hover:underline">
              Connect Conduit in Settings
            </Link>
          </>
        )}
        {health ? (
          <span className="ml-2 inline-block align-middle">
            <StatusDot dot={health.tone === "warn" ? "warn" : health.tone === "ok" ? "pass" : "queued"} label={health.text} />
          </span>
        ) : null}
      </p>

      {changed ? (
        <div role="status" className="flex flex-col gap-2 rounded-md border border-warn/40 p-3 text-13">
          <p className="text-fg">Conduit tools changed since v{changed.live_version}.</p>
          <ul className="flex flex-col gap-1 text-xs text-muted">
            {changed.tools
              .filter((t) => t.change !== "same")
              .map((t) => (
                <li key={t.name}>
                  <code className="font-mono text-fg">{t.name}</code> {CHANGE[t.change] ?? t.change}
                  {t.fields?.length ? ` (${t.fields.join(", ")})` : ""}
                </li>
              ))}
          </ul>
          {changed.refreshable && !readOnly ? (
            <form action={refresh} className="flex flex-wrap items-center gap-2">
              <input type="hidden" name="agent_id" value={agentId} />
              <Button type="submit" size="sm" variant="secondary" disabled={refreshing}>
                {refreshing ? <Spinner /> : null}
                Refresh tools into a new version
              </Button>
              <span className="text-xs text-muted">It won&apos;t be live until you evaluate and promote it.</span>
            </form>
          ) : !changed.refreshable ? (
            <p className="text-xs text-muted">Grant the missing tools in Conduit, or save a version without them.</p>
          ) : null}
        </div>
      ) : null}
      {drift && !drift.ok && drift.code !== "conduit_not_connected" ? (
        <p className="text-xs text-muted">Couldn&apos;t compare with Conduit&apos;s tools right now: {drift.error}</p>
      ) : null}
      <p role={refreshed.error ? "alert" : "status"} className={refreshed.error ? "text-sm text-danger" : "text-sm text-fg empty:hidden"}>
        {refreshed.error ?? refreshed.message}
      </p>

      {own ? (
        <ConduitConnection connection={own} readOnly={readOnly} canManage={canManage} agentId={agentId} heldRuns={own.held_runs} />
      ) : canManage && !readOnly ? (
        <details className="group">
          <summary className="w-fit cursor-pointer text-13 text-accent underline-offset-4 hover:underline">
            Use a dedicated Conduit agent
          </summary>
          <div className="mt-3">
            <p className="mb-3 text-xs text-muted">
              In Conduit, create an agent granted only what this one needs and copy its connection string. Calls from
              this agent then go through it; other agents keep the workspace&apos;s.
            </p>
            <ConduitConnection connection={{ connected: false, enabled: true }} readOnly={readOnly} canManage agentId={agentId} />
          </div>
        </details>
      ) : null}
    </div>
  );
}
