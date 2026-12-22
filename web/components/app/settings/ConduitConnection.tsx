"use client";

import { useActionState } from "react";

import {
  clearConduit,
  type ConduitTestState,
  loadConduitSample,
  saveConduit,
  type SettingsState,
  testConduit,
} from "@/app/app/settings-actions";
import { Tag } from "@/components/app/StatusBadge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Spinner } from "@/components/ui/spinner";
import type { ConduitConnection as Connection } from "@/lib/conduit";
import { formatTimestamp } from "@/lib/format";

/**
 * The project's Conduit agent: gateway URL, web URL for links, client id and secret.
 * The secret is write-only; Test fetches a token and lists the tools it is granted.
 */
export function ConduitConnection({ connection, readOnly }: { connection: Connection; readOnly: boolean }) {
  const [saved, save, saving] = useActionState<SettingsState, FormData>(saveConduit, { error: null });
  const [cleared, clear, clearing] = useActionState<SettingsState>(clearConduit, { error: null });
  const [tested, test, testing] = useActionState<ConduitTestState>(testConduit, { error: null });
  const [sampled, sample, sampling] = useActionState<SettingsState>(loadConduitSample, { error: null });
  const connected = connection.connected;

  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-col gap-2 rounded-md border border-line p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-medium text-fg">{connected ? "Connected" : "Not connected"}</h3>
          {connected ? <Tag>Workspace · secret ••••{connection.secret_last4}</Tag> : <Tag>No Conduit tools</Tag>}
        </div>
        {connected ? (
          <dl className="grid grid-cols-[7rem_minmax(0,1fr)] gap-x-3 gap-y-1.5 text-13">
            <dt className="text-muted">Gateway</dt>
            <dd className="font-mono text-xs leading-5 wrap-anywhere text-fg">{connection.url}</dd>
            <dt className="text-muted">Web</dt>
            <dd className="font-mono text-xs leading-5 wrap-anywhere text-fg">{connection.web_url ?? "—"}</dd>
            <dt className="text-muted">Client ID</dt>
            <dd className="font-mono text-xs leading-5 wrap-anywhere text-fg">{connection.client_id}</dd>
            <dt className="text-muted">Updated</dt>
            <dd className="text-xs leading-5 text-muted">
              {formatTimestamp(connection.updated_at)}
              {connection.set_by_you ? " · by you" : ""}
            </dd>
          </dl>
        ) : (
          <p className="text-13 text-muted">
            Create an agent in Conduit (Agents, then Grants), or run{" "}
            <code className="font-mono text-xs text-fg">go run ./cmd/seed-agent</code> in Conduit&apos;s gateway for
            a local one, then paste its credentials here.
          </p>
        )}
        {connected && !readOnly ? (
          <div className="mt-1 flex flex-wrap items-center gap-2">
            <form action={test}>
              <Button type="submit" variant="secondary" disabled={testing}>
                {testing ? <Spinner /> : null}
                Test connection
              </Button>
            </form>
            <form action={sample}>
              <Button type="submit" variant="secondary" disabled={sampling}>
                {sampling ? <Spinner /> : null}
                Load Conduit sample agent
              </Button>
            </form>
            <form action={clear}>
              <Button type="submit" variant="ghost" disabled={clearing}>
                Disconnect
              </Button>
            </form>
          </div>
        ) : null}
        <p role={tested.error || cleared.error || sampled.error ? "alert" : "status"} className={tested.error || cleared.error || sampled.error ? "text-sm text-danger" : "empty:hidden"}>
          {tested.error ?? cleared.error ?? sampled.error}
        </p>
        {tested.result ? (
          <div role="status" className="mt-1 flex flex-col gap-2">
            <p className="text-13 text-fg">Token OK. This agent is granted {tested.result.tools.length} tool{tested.result.tools.length === 1 ? "" : "s"}:</p>
            <ul className="flex flex-col gap-1.5">
              {tested.result.tools.map((tool) => (
                <li key={tool.name} className="flex flex-wrap items-center gap-2 text-13">
                  <code className="font-mono text-xs text-fg">{tool.name}</code>
                  <Tag className={tool.risk === "high" ? "text-warn" : undefined}>
                    {tool.risk === "high" ? "High risk · approved in Conduit" : "Low risk"}
                  </Tag>
                </li>
              ))}
            </ul>
          </div>
        ) : null}
      </div>

      {readOnly ? null : (
        <form action={save} className="flex flex-col gap-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <Field id="conduit-url" label="Gateway URL" name="url" placeholder="http://localhost:8001" defaultValue={connected ? connection.url : ""} required />
            <Field
              id="conduit-web"
              label="Web URL (for links)"
              name="web_url"
              placeholder="http://localhost:3001"
              defaultValue={connected ? (connection.web_url ?? "") : ""}
            />
            <Field id="conduit-client" label="Client ID" name="client_id" placeholder="agt_…" defaultValue={connected ? connection.client_id : ""} required />
            <Field
              id="conduit-secret"
              label={connected ? "Client secret (enter again to change anything)" : "Client secret"}
              name="client_secret"
              type="password"
              placeholder="cs_…"
              required
            />
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Button type="submit" variant="primary" disabled={saving}>
              {saving ? <Spinner /> : null}
              {connected ? "Update connection" : "Connect Conduit"}
            </Button>
          </div>
          <p role={saved.error ? "alert" : "status"} className={saved.error ? "text-sm text-danger" : "text-xs text-muted empty:hidden"}>
            {saved.error ?? (saved.done ? saved.message : null)}
          </p>
        </form>
      )}
    </div>
  );
}

function Field({
  id,
  label,
  ...props
}: { id: string; label: string } & React.ComponentProps<typeof Input>) {
  return (
    <div className="flex flex-col gap-2">
      <Label htmlFor={id}>{label}</Label>
      <Input id={id} autoComplete="off" spellCheck={false} className="border-line-strong bg-bg/60 font-mono" {...props} />
    </div>
  );
}
