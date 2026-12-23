"use client";

import { Copy, Plus, RefreshCw, Send, Trash2 } from "lucide-react";
import { useActionState, useId, useState } from "react";

import {
  createWebhook,
  deleteWebhook,
  rotateWebhookSecret,
  saveWebhook,
  testWebhook,
  type WebhookState,
} from "@/app/app/webhook-actions";
import { StatusDot, Tag } from "@/components/app/StatusBadge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Spinner } from "@/components/ui/spinner";
import { ADMIN_ONLY } from "@/lib/roles";
import {
  EVENT_LABEL,
  lastDelivery,
  SIGNATURE_HELP,
  WEBHOOK_EVENTS,
  type WebhookEndpoint,
  type WebhooksResponse,
} from "@/lib/webhooks";

const IDLE: WebhookState = { error: null };
const MAX_ENDPOINTS = 10;

type Props = {
  /** null when the caller can't read webhooks (not an admin) or the API failed. */
  data: WebhooksResponse | null;
  /** Workspace admins and the owner; never demo sessions. */
  canManage: boolean;
  loadError?: string | null;
};

/**
 * Settings section: webhook endpoints that receive eval verdicts, approval requests
 * and failed runs (TPR-19). Admin only.
 */
export function Webhooks({ data, canManage, loadError = null }: Props) {
  if (!canManage) {
    return <p className="text-sm text-muted">{ADMIN_ONLY} Webhooks send run and eval events to a URL you choose.</p>;
  }
  if (!data) {
    return <p className="text-sm text-danger">Couldn&apos;t load webhooks{loadError ? `: ${loadError}` : ""}.</p>;
  }
  if (!data.enabled) {
    return (
      <p className="text-sm text-muted">
        Webhooks are off on this server: signing secrets need <code className="font-mono text-xs text-fg">TRACEBASE_SECRETS_KEY</code>.
        Ask the operator to set it.
      </p>
    );
  }
  return (
    <div className="flex flex-col gap-6">
      <p className="max-w-2xl text-13 text-muted">
        Tracebase POSTs a signed JSON event to each URL when something you picked happens, and retries with a growing
        delay when the endpoint is down. {SIGNATURE_HELP}
      </p>
      {data.endpoints.length ? (
        <ul className="flex flex-col divide-y divide-line rounded-md border border-line">
          {data.endpoints.map((endpoint) => (
            <EndpointRow key={endpoint.id} endpoint={endpoint} />
          ))}
        </ul>
      ) : (
        <p className="text-sm text-muted">No webhooks yet.</p>
      )}
      {data.endpoints.length < MAX_ENDPOINTS ? (
        <AddEndpoint />
      ) : (
        <p className="text-xs text-dim">A workspace can have up to {MAX_ENDPOINTS} webhooks.</p>
      )}
    </div>
  );
}

function SecretOnce({ secret }: { secret: string }) {
  const [copied, setCopied] = useState(false);
  const id = useId();
  return (
    <div className="flex flex-col gap-1.5 rounded-sm border border-line-strong bg-raised p-3">
      <Label htmlFor={id}>Signing secret · shown once, store it in your receiver now</Label>
      <div className="flex items-center gap-2">
        <Input id={id} readOnly value={secret} className="font-mono text-xs" onFocus={(e) => e.currentTarget.select()} />
        <Button
          type="button"
          size="sm"
          onClick={async () => {
            await navigator.clipboard.writeText(secret);
            setCopied(true);
          }}
        >
          <Copy />
          {copied ? "Copied" : "Copy"}
        </Button>
      </div>
      <span role="status" className="sr-only">
        {copied ? "Secret copied to the clipboard" : ""}
      </span>
    </div>
  );
}

function EventChoices({ selected, idPrefix }: { selected: readonly string[]; idPrefix: string }) {
  return (
    <fieldset className="flex flex-col gap-2">
      <legend className="mb-1 text-xs font-medium text-muted">Events</legend>
      {WEBHOOK_EVENTS.map((event) => (
        <label key={event} htmlFor={`${idPrefix}-${event}`} className="flex items-start gap-2 text-13">
          <input
            id={`${idPrefix}-${event}`}
            type="checkbox"
            name="events"
            value={event}
            defaultChecked={selected.includes(event)}
            className="mt-0.5 size-4 accent-fg"
          />
          <span>
            <span className="text-fg">{EVENT_LABEL[event].title}</span>{" "}
            <code className="font-mono text-xs text-dim">{event}</code>
            <span className="block text-xs text-muted">{EVENT_LABEL[event].hint}</span>
          </span>
        </label>
      ))}
    </fieldset>
  );
}

function AddEndpoint() {
  const [state, action, pending] = useActionState(createWebhook, IDLE);
  const [open, setOpen] = useState(false);
  const prefix = useId();
  if (state.secret) {
    return (
      <div className="flex flex-col gap-3">
        <p role="status" className="text-sm text-fg">
          Webhook added.
        </p>
        <SecretOnce secret={state.secret} />
      </div>
    );
  }
  if (!open) {
    return (
      <div>
        <Button type="button" onClick={() => setOpen(true)}>
          <Plus />
          Add webhook
        </Button>
      </div>
    );
  }
  return (
    <form action={action} className="flex max-w-xl flex-col gap-4 rounded-md border border-line p-4">
      <div className="flex flex-col gap-1.5">
        <Label htmlFor={`${prefix}-url`}>Endpoint URL</Label>
        <Input
          id={`${prefix}-url`}
          name="url"
          type="url"
          required
          maxLength={500}
          placeholder="https://hooks.example.com/tracebase"
          className="font-mono text-xs"
          autoFocus
        />
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor={`${prefix}-description`}>Description (optional)</Label>
        <Input id={`${prefix}-description`} name="description" maxLength={200} placeholder="CI alerts" />
      </div>
      <EventChoices selected={WEBHOOK_EVENTS} idPrefix={prefix} />
      <p role="alert" className="text-sm text-danger empty:hidden">
        {state.error}
      </p>
      <div className="flex gap-2">
        <Button type="submit" variant="primary" disabled={pending}>
          {pending ? <Spinner /> : null}
          Add webhook
        </Button>
        <Button type="button" variant="ghost" disabled={pending} onClick={() => setOpen(false)}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

function EndpointRow({ endpoint }: { endpoint: WebhookEndpoint }) {
  const [saved, save, saving] = useActionState(saveWebhook, IDLE);
  const [tested, test, testing] = useActionState(testWebhook, IDLE);
  const [rotated, rotate, rotating] = useActionState(rotateWebhookSecret, IDLE);
  const [removed, remove, removing] = useActionState(deleteWebhook, IDLE);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [editing, setEditing] = useState(false);
  const prefix = useId();
  const last = lastDelivery(endpoint);
  const busy = saving || testing || rotating || removing;
  const hidden = (
    <>
      <input type="hidden" name="id" value={endpoint.id} />
      <input type="hidden" name="url" value={endpoint.url} />
      <input type="hidden" name="description" value={endpoint.description ?? ""} />
      {endpoint.events.map((event) => (
        <input key={event} type="hidden" name="events" value={event} />
      ))}
    </>
  );
  const message = tested.error ?? saved.error ?? rotated.error ?? removed.error;
  const info = tested.message ?? saved.message;

  return (
    <li className="flex flex-col gap-3 p-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex min-w-0 flex-col gap-1">
          <span className="font-mono text-xs break-all text-fg">{endpoint.url}</span>
          {endpoint.description ? <span className="text-13 text-muted">{endpoint.description}</span> : null}
          <span className="flex flex-wrap gap-1.5">
            {endpoint.events.map((event) => (
              <Tag key={event}>{event}</Tag>
            ))}
          </span>
        </div>
        <div className="flex flex-col items-end gap-1">
          <StatusDot dot={endpoint.enabled ? "live" : "queued"} label={endpoint.enabled ? "Sending" : "Paused"} />
          <StatusDot
            dot={last.tone === "pass" ? "pass" : last.tone === "fail" ? "fail" : "queued"}
            label={last.text}
            className="max-w-xs whitespace-normal text-right"
          />
          <span className="font-mono text-2xs text-dim">secret …{endpoint.secret_last4}</span>
        </div>
      </div>

      {editing ? (
        <form action={save} className="flex max-w-xl flex-col gap-3">
          <input type="hidden" name="id" value={endpoint.id} />
          <input type="hidden" name="enabled" value={String(endpoint.enabled)} />
          <div className="flex flex-col gap-1.5">
            <Label htmlFor={`${prefix}-url`}>Endpoint URL</Label>
            <Input id={`${prefix}-url`} name="url" type="url" required maxLength={500} defaultValue={endpoint.url} className="font-mono text-xs" />
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor={`${prefix}-description`}>Description (optional)</Label>
            <Input id={`${prefix}-description`} name="description" maxLength={200} defaultValue={endpoint.description ?? ""} />
          </div>
          <EventChoices selected={endpoint.events} idPrefix={prefix} />
          <div className="flex gap-2">
            <Button type="submit" variant="primary" size="sm" disabled={busy}>
              {saving ? <Spinner /> : null}
              Save
            </Button>
            <Button type="button" variant="ghost" size="sm" onClick={() => setEditing(false)}>
              Done
            </Button>
          </div>
        </form>
      ) : null}

      {rotated.secret ? <SecretOnce secret={rotated.secret} /> : null}

      <div className="flex flex-wrap items-center gap-2">
        <form action={test}>
          <input type="hidden" name="id" value={endpoint.id} />
          <Button type="submit" size="sm" disabled={busy || !endpoint.enabled}>
            {testing ? <Spinner /> : <Send />}
            Send test
          </Button>
        </form>
        <form action={save}>
          {hidden}
          <input type="hidden" name="enabled" value={String(!endpoint.enabled)} />
          <Button type="submit" size="sm" variant="ghost" disabled={busy}>
            {endpoint.enabled ? "Pause" : "Resume"}
          </Button>
        </form>
        {!editing ? (
          <Button type="button" size="sm" variant="ghost" disabled={busy} onClick={() => setEditing(true)}>
            Edit
          </Button>
        ) : null}
        <form action={rotate}>
          <input type="hidden" name="id" value={endpoint.id} />
          <Button type="submit" size="sm" variant="ghost" disabled={busy}>
            {rotating ? <Spinner /> : <RefreshCw />}
            New secret
          </Button>
        </form>
        <form action={remove} className="flex items-center gap-2">
          <input type="hidden" name="id" value={endpoint.id} />
          {confirmDelete ? (
            <>
              <span className="text-13 text-fg">Remove this webhook? Undelivered events are dropped.</span>
              <Button type="submit" size="sm" variant="danger" disabled={busy} autoFocus>
                {removing ? <Spinner /> : <Trash2 />}
                Remove
              </Button>
              <Button type="button" size="sm" variant="ghost" onClick={() => setConfirmDelete(false)}>
                Keep
              </Button>
            </>
          ) : (
            <Button type="button" size="sm" variant="ghost" disabled={busy} onClick={() => setConfirmDelete(true)}>
              <Trash2 />
              Remove
            </Button>
          )}
        </form>
      </div>
      <p
        role={message ? "alert" : "status"}
        className={message ? "text-sm text-danger" : "text-xs text-muted empty:hidden"}
      >
        {message ?? info ?? null}
      </p>
    </li>
  );
}
