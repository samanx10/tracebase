"use client";

import { ArrowUpRight } from "lucide-react";
import Link from "next/link";
import { useActionState, useId, useState } from "react";

import {
  type ConduitSampleState,
  type ConduitSaveState,
  type ConduitTestState,
  disconnectConduit,
  loadConduitSampleAgent,
  saveConduitConnection,
  testConduitConnection,
} from "@/app/app/conduit-actions";
import { consumeConduitPrefill, useConduitPrefill, useNow } from "@/components/app/conduit/hooks";
import { PasteConnection } from "@/components/app/conduit/PasteConnection";
import { StatusDot, Tag } from "@/components/app/StatusBadge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Spinner } from "@/components/ui/spinner";
import {
  type ConduitConnection as Connection,
  type ConduitField,
  type ConnectionFields,
  healthLine,
  repeatsHealth,
} from "@/lib/conduit";
import { formatTimestamp, plural } from "@/lib/format";
import { cn } from "@/lib/utils";

type Draft = { url: string; web_url: string; client_id: string; client_secret: string };

function fromFields(fields: ConnectionFields): Draft {
  return { url: fields.gateway_url, web_url: fields.web_url ?? "", client_id: fields.client_id, client_secret: fields.client_secret };
}

function draftOf(connection: Connection): Draft {
  return connection.connected
    ? { url: connection.url, web_url: connection.web_url ?? "", client_id: connection.client_id, client_secret: "" }
    : { url: "", web_url: "", client_id: "", client_secret: "" };
}

/**
 * A Conduit connection: the workspace's (Settings), or one agent's own (agentId set).
 * Paste Conduit's connection string, or fill the fields; Save tests the credentials
 * first and names the field that's wrong, with "Save anyway" when Conduit is merely
 * down. The secret is write-only and may be left empty to keep it. The health line
 * says whether the credentials worked the last time anything used them.
 */
export function ConduitConnection({
  connection,
  readOnly,
  canManage = true,
  agentId,
  heldRuns,
}: {
  connection: Connection;
  /** Demo sessions: show, don't touch. */
  readOnly: boolean;
  /** Members can load the sample agent; changing or testing a connection is for admins. */
  canManage?: boolean;
  /** One agent's own Conduit identity instead of the workspace's. */
  agentId?: string;
  /** Runs waiting on Conduit through this connection (named in the disconnect confirm). */
  heldRuns?: number;
}) {
  const manage = canManage && !readOnly;
  const formId = useId();
  const [saved, save, saving] = useActionState<ConduitSaveState, FormData>(saveConduitConnection, { error: null });
  const [cleared, clear, clearing] = useActionState<ConduitSaveState, FormData>(disconnectConduit, { error: null });
  const [tested, test, testing] = useActionState<ConduitTestState, FormData>(testConduitConnection, { error: null });
  const [sampled, sample, sampling] = useActionState<ConduitSampleState, FormData>(loadConduitSampleAgent, { error: null });
  // Conduit's "Open in Tracebase" link (/app/settings#conduit=<connection string>) fills
  // the workspace form; the fragment never reaches a server.
  const prefill = useConduitPrefill(!agentId && manage);
  // null: nothing typed yet, so the form shows the prefill or the saved connection.
  const [draft, setDraft] = useState<Draft | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [seen, setSeen] = useState(saved);
  const now = useNow();
  const connected = connection.connected;
  const scope = agentId ? "this agent's own Conduit agent" : "the workspace's Conduit agent";
  const shown = draft ?? (prefill ? fromFields(prefill) : draftOf(connection));
  const edited = draft !== null || prefill !== null;
  const prefilled = draft === null && prefill !== null;

  // A successful save shows the saved values again, with an empty secret field.
  if (saved !== seen) {
    setSeen(saved);
    if (saved.done) {
      setDraft(null);
      consumeConduitPrefill();
    }
  }

  function fill(fields: ConnectionFields) {
    setDraft(fromFields(fields));
  }

  function change(name: keyof Draft, value: string) {
    setDraft({ ...shown, [name]: value });
  }

  const health = connected ? healthLine(connection.health, now ?? Date.parse(connection.updated_at)) : null;
  const fieldError = (name: ConduitField) => (saving ? null : saved.field === name ? saved.error : null);
  // A stale test result is worse than none: hide it once anything changes.
  const showTest = tested.result && !edited;
  const affected = connected && !agentId ? connection.affected : undefined;
  const held = heldRuns ?? affected?.held_runs ?? 0;
  // A failed test also turns the health line red with the same message: say it once
  // on screen, and still announce it to screen readers.
  const testRepeated = !testing && repeatsHealth(tested.error, connected ? connection.health : null);
  const statusError = (testRepeated ? null : tested.error) ?? cleared.error;

  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-col gap-2 rounded-md border border-line p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-medium text-fg">{connected ? "Connected" : "Not connected"}</h3>
          {connected ? (
            <Tag>
              {agentId ? "This agent" : "Workspace"} · secret ••••{connection.secret_last4}
            </Tag>
          ) : (
            <Tag>{agentId ? "Uses the workspace's" : "No Conduit tools"}</Tag>
          )}
        </div>
        {connected && health ? (
          <p className={cn("text-13", health.tone === "warn" ? "text-warn" : health.tone === "ok" ? "text-fg" : "text-muted")}>
            <StatusDot dot={health.tone === "warn" ? "warn" : health.tone === "ok" ? "pass" : "queued"} label={health.text} />
            {connection.health.state === "failing" && connection.health.error ? (
              <span className="mt-1 block text-xs wrap-anywhere text-muted">{connection.health.error.message}</span>
            ) : null}
          </p>
        ) : null}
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
            {agentId
              ? "Calls go through the workspace's Conduit agent. Give this agent its own (granted only what it needs) by pasting a connection string from Conduit."
              : "In Conduit, open Agents, create an agent from the Tracebase preset and copy its connection string. Paste it below."}
          </p>
        )}
        {connected && !readOnly ? (
          <div className="mt-1 flex flex-wrap items-center gap-2">
            {manage ? (
              <form action={test}>
                {agentId ? <input type="hidden" name="agent_id" value={agentId} /> : null}
                <Button type="submit" variant="secondary" disabled={testing}>
                  {testing ? <Spinner /> : null}
                  Test connection
                </Button>
              </form>
            ) : null}
            {!agentId ? (
              <form action={sample}>
                <Button type="submit" variant="secondary" disabled={sampling}>
                  {sampling ? <Spinner /> : null}
                  Load Conduit sample agent
                </Button>
              </form>
            ) : null}
            {manage && !confirming ? (
              <Button type="button" variant="ghost" onClick={() => setConfirming(true)}>
                Disconnect
              </Button>
            ) : null}
          </div>
        ) : null}
        {confirming ? (
          <form action={clear} className="mt-1 flex flex-col gap-3 rounded-sm border border-line p-3" onSubmit={() => setConfirming(false)}>
            {agentId ? <input type="hidden" name="agent_id" value={agentId} /> : null}
            <div className="text-xs leading-relaxed text-muted">
              <p className="text-13 text-fg">Disconnect {scope}?</p>
              {agentId ? (
                <p className="mt-1">This agent goes back to the workspace&apos;s Conduit agent.</p>
              ) : affected && affected.agents.length ? (
                <p className="mt-1">
                  {plural(affected.agents.length, "agent")} use its tools and will fail on them: {affected.agents.join(", ")}.
                </p>
              ) : (
                <p className="mt-1">No agent&apos;s live version uses its tools.</p>
              )}
              {held > 0 ? (
                <p className="mt-1 text-warn">
                  {plural(held, "run")} waiting for approval in Conduit will resume with a &quot;Conduit
                  disconnected&quot; tool error, and their calls are withdrawn in Conduit.
                </p>
              ) : null}
            </div>
            <div className="flex items-center gap-2">
              <Button type="button" size="sm" variant="ghost" onClick={() => setConfirming(false)}>
                Keep it
              </Button>
              <Button type="submit" size="sm" variant="danger" disabled={clearing}>
                {clearing ? <Spinner /> : null}
                Disconnect
              </Button>
            </div>
          </form>
        ) : null}
        <p role={statusError ? "alert" : "status"} className={statusError ? "text-sm text-danger" : "text-sm text-muted empty:hidden"}>
          {statusError ?? (cleared.done ? cleared.message : null)}
        </p>
        {testRepeated ? (
          <p role="alert" className="sr-only">
            Test failed: {tested.error}
          </p>
        ) : null}
        <SampleResult state={sampled} pending={sampling} />
        {showTest && tested.result ? (
          <div role="status" className="mt-1 flex flex-col gap-2">
            <p className="text-13 text-fg">
              Token OK. This agent is granted {plural(tested.result.tools.length, "tool")}:
            </p>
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

      {!manage ? null : (
        <form id={formId} action={save} className="flex flex-col gap-4" noValidate>
          {agentId ? <input type="hidden" name="agent_id" value={agentId} /> : null}
          <PasteConnection onParsed={fill} disabled={saving} />
          {prefilled ? (
            <p role="status" className="text-xs text-accent">
              Filled in from Conduit&apos;s link. Check the fields, then save: Tracebase tests the connection first.
            </p>
          ) : null}
          <div className="grid gap-4 sm:grid-cols-2">
            <Field
              id={`${formId}-url`}
              label="Gateway URL"
              name="url"
              placeholder="https://conduit.example.com"
              value={shown.url}
              onChange={(e) => change("url", e.target.value)}
              error={fieldError("url")}
              hint="Just the address. Tracebase adds /mcp and /oauth/token itself."
              required
            />
            <Field
              id={`${formId}-web`}
              label="Web URL (for links)"
              name="web_url"
              placeholder="https://app.conduit.example.com"
              value={shown.web_url}
              onChange={(e) => change("web_url", e.target.value)}
              error={fieldError("web_url")}
              hint="Where approvers open held calls. Optional."
            />
            <Field
              id={`${formId}-client`}
              label="Client ID"
              name="client_id"
              placeholder="agt_…"
              value={shown.client_id}
              onChange={(e) => change("client_id", e.target.value)}
              error={fieldError("client_id")}
              required
            />
            <Field
              id={`${formId}-secret`}
              label="Client secret"
              name="client_secret"
              type="password"
              placeholder={connected ? `•••• ${connection.secret_last4} (leave empty to keep)` : "cs_…"}
              value={shown.client_secret}
              onChange={(e) => change("client_secret", e.target.value)}
              error={fieldError("client_secret")}
              hint={connected ? "Leave empty to keep the stored secret." : undefined}
              required={!connected}
            />
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Button type="submit" variant="primary" disabled={saving}>
              {saving ? <Spinner /> : null}
              {connected ? "Test and save" : "Test and connect"}
            </Button>
            {saved.canSaveAnyway && !saving ? (
              <Button type="submit" name="save_anyway" value="1" variant="secondary">
                Save anyway
              </Button>
            ) : null}
          </div>
          <p
            role={saved.error ? "alert" : "status"}
            className={saved.error ? "text-sm text-danger" : "text-xs text-muted empty:hidden"}
          >
            {saved.error && !saved.field
              ? saved.error
              : saved.error && saved.field
                ? "Fix the highlighted field, then save again."
                : saved.done
                  ? saved.message
                  : null}
          </p>
          {saved.notice ? <p className="text-xs text-muted">{saved.notice}</p> : null}
          {saved.canSaveAnyway ? (
            <p className="text-xs text-muted">
              Save anyway keeps these settings even though the test failed, for a Conduit that is down right now. Runs
              fail on Conduit tools until it answers.
            </p>
          ) : null}
        </form>
      )}
    </div>
  );
}

function SampleResult({ state, pending }: { state: ConduitSampleState; pending: boolean }) {
  if (pending || !state.error) return null;
  if (state.missing?.length) {
    return (
      <div role="alert" className="flex flex-col gap-2 rounded-sm border border-warn/40 p-3 text-13">
        <p className="text-fg">
          The Conduit agent isn&apos;t granted {state.missing.map((m) => m.replace(/^conduit\./, "")).join(" and ")}.
        </p>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          {state.grantsUrl ? (
            <a href={state.grantsUrl} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-accent underline-offset-4 hover:underline">
              Grant these in Conduit <ArrowUpRight className="size-3.5" />
            </a>
          ) : null}
          {state.missing.every((m) => m === "conduit.reset_password") ? <SearchOnlySample /> : null}
        </div>
      </div>
    );
  }
  if (state.agentHref) {
    return (
      <div role="alert" className="flex flex-col gap-2 rounded-sm border border-warn/40 p-3 text-13">
        <p className="text-fg">{state.error}</p>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          {state.documentsUrl ? (
            <a href={state.documentsUrl} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-accent underline-offset-4 hover:underline">
              Load Conduit&apos;s sample documents <ArrowUpRight className="size-3.5" />
            </a>
          ) : null}
          <Link href={state.agentHref} className="text-muted underline-offset-4 hover:text-fg hover:underline">
            Open the agent anyway
          </Link>
        </div>
      </div>
    );
  }
  return (
    <p role="alert" className="text-sm text-danger">
      {state.error}
    </p>
  );
}

/** The sample without reset_password, for a Conduit agent granted only search. */
function SearchOnlySample() {
  const [state, action, pending] = useActionState<ConduitSampleState, FormData>(loadConduitSampleAgent, { error: null });
  return (
    <form action={action} className="inline-flex flex-col gap-1">
      <input type="hidden" name="variant" value="search" />
      <Button type="submit" size="sm" variant="secondary" disabled={pending}>
        {pending ? <Spinner /> : null}
        Load the search-only sample instead
      </Button>
      {state.error ? <span className="text-xs text-danger">{state.error}</span> : null}
    </form>
  );
}

function Field({
  id,
  label,
  error,
  hint,
  ...props
}: { id: string; label: string; error?: string | null; hint?: string } & React.ComponentProps<typeof Input>) {
  const describedBy = [error ? `${id}-error` : null, hint ? `${id}-hint` : null].filter(Boolean).join(" ") || undefined;
  return (
    <div className="flex flex-col gap-2">
      <Label htmlFor={id}>{label}</Label>
      <Input
        id={id}
        autoComplete="off"
        spellCheck={false}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy}
        className={cn("border-line-strong bg-bg/60 font-mono", error && "border-fail/60")}
        {...props}
      />
      {error ? (
        <p id={`${id}-error`} role="alert" className="text-xs text-danger">
          {error}
        </p>
      ) : null}
      {hint ? (
        <p id={`${id}-hint`} className="text-xs text-dim">
          {hint}
        </p>
      ) : null}
    </div>
  );
}
