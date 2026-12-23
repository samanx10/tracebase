"use client";

import { KeySquare } from "lucide-react";
import { useActionState, useId, useState } from "react";

import {
  createApiToken,
  type CreateTokenState,
  revokeApiToken,
  type RevokeTokenState,
} from "@/app/app/api-token-actions";
import { CopyButton } from "@/components/app/CopyButton";
import { StatusDot } from "@/components/app/StatusBadge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import {
  type ApiToken,
  type CreatedToken,
  curlExample,
  DEFAULT_EXPIRY,
  EXPIRY_CHOICES,
  TOKEN_SCOPES,
} from "@/lib/api-tokens";
import { formatTimestamp } from "@/lib/format";
import { cn } from "@/lib/utils";

const SCOPE_LABEL = Object.fromEntries(TOKEN_SCOPES.map((s) => [s.value, s.label]));

type Props = {
  tokens: ApiToken[];
  /** Where CI reaches the API (API_PUBLIC_URL), for the example command. */
  apiUrl: string;
  /** Link to docs/CI-GATE.md, or null when the docs aren't public. */
  docsUrl: string | null;
  /** user id -> display name, for "created by". */
  people: Record<string, string>;
  /** Why the caller can't create or revoke, or null when they can. */
  lockedReason: string | null;
};

/** Settings → API tokens: create (shown once), list and revoke project tokens for CI. */
export function ApiTokens({ tokens, apiUrl, docsUrl, people, lockedReason }: Props) {
  const [created, setCreated] = useState<CreatedToken | null>(null);
  const [creating, setCreating] = useState(false);
  const [showInactive, setShowInactive] = useState(false);
  const [state, action, pending] = useActionState(async (prev: CreateTokenState, form: FormData) => {
    const next = await createApiToken(prev, form);
    if (next.created) {
      setCreated(next.created);
      setCreating(false);
    }
    return next;
  }, { error: null });

  const active = tokens.filter((t) => t.status === "active");
  const inactive = tokens.filter((t) => t.status !== "active");
  const shown = showInactive ? tokens : active;

  return (
    <div className="flex flex-col gap-5">
      {created ? <NewToken token={created} apiUrl={apiUrl} docsUrl={docsUrl} onDone={() => setCreated(null)} /> : null}

      {shown.length > 0 ? (
        <ul className="divide-y divide-line rounded-md border border-line-strong">
          {shown.map((token) => (
            <TokenRow key={token.id} token={token} people={people} canRevoke={!lockedReason} />
          ))}
        </ul>
      ) : (
        <p className="text-13 text-muted">
          No active tokens. A token lets CI start evals and read the gate&apos;s verdict without a browser.
        </p>
      )}
      {inactive.length > 0 ? (
        <Button variant="link" size="sm" className="self-start" onClick={() => setShowInactive((v) => !v)}>
          {showInactive ? "Hide revoked and expired" : `Show revoked and expired (${inactive.length})`}
        </Button>
      ) : null}

      {lockedReason ? (
        <p className="text-xs text-dim">{lockedReason}</p>
      ) : creating ? (
        <CreateForm action={action} pending={pending} error={state.error} onCancel={() => setCreating(false)} />
      ) : (
        <Button
          className="self-start"
          onClick={() => {
            setCreating(true);
            setCreated(null);
          }}
        >
          <KeySquare aria-hidden="true" />
          Create token
        </Button>
      )}
    </div>
  );
}

function CreateForm({
  action,
  pending,
  error,
  onCancel,
}: {
  action: (form: FormData) => void;
  pending: boolean;
  error: string | null;
  onCancel: () => void;
}) {
  const nameId = useId();
  const expiryId = useId();
  return (
    <form action={action} className="flex max-w-xl flex-col gap-4 rounded-md border border-line p-4">
      <div className="flex flex-col gap-1.5">
        <label htmlFor={nameId} className="text-13 text-muted">
          Name
        </label>
        <Input id={nameId} name="name" required maxLength={80} placeholder="GitHub release gate" autoFocus />
      </div>
      <fieldset className="flex flex-col gap-2">
        <legend className="mb-2 text-13 text-fg">What it can do</legend>
        {TOKEN_SCOPES.map((scope) => (
          <label
            key={scope.value}
            className="flex cursor-pointer items-start gap-3 rounded-sm border border-line bg-surface p-3 hover:border-line-strong has-[:checked]:border-accent-line"
          >
            <input
              type="checkbox"
              name="scopes"
              value={scope.value}
              defaultChecked={scope.value === "read" || scope.value === "evals:write"}
              className="mt-0.5 accent-[var(--color-accent)]"
            />
            <span>
              <span className="block text-sm text-fg">
                {scope.label} <code className="ml-1 font-mono text-xs text-dim">{scope.value}</code>
              </span>
              <span className="block text-xs text-muted">{scope.detail}</span>
            </span>
          </label>
        ))}
        <p className="text-xs text-dim">
          Every scope can read. No token can manage tokens or decide approvals: those stay with people.
        </p>
      </fieldset>
      <div className="flex flex-col gap-1.5">
        <label htmlFor={expiryId} className="text-13 text-muted">
          Expires after
        </label>
        <select
          id={expiryId}
          name="expires"
          defaultValue={DEFAULT_EXPIRY}
          className="h-8 w-40 rounded-sm border border-line-strong bg-bg/60 px-2 text-sm text-fg focus-visible:outline-2 focus-visible:outline-accent"
        >
          {EXPIRY_CHOICES.map((c) => (
            <option key={c.value} value={c.value}>
              {c.label}
            </option>
          ))}
        </select>
      </div>
      <p role="alert" className="text-sm text-danger empty:hidden">
        {error}
      </p>
      <div className="flex flex-wrap items-center gap-2">
        <Button type="submit" variant="primary" disabled={pending}>
          {pending ? <Spinner /> : null}
          Create token
        </Button>
        <Button type="button" variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

function NewToken({
  token,
  apiUrl,
  docsUrl,
  onDone,
}: {
  token: CreatedToken;
  apiUrl: string;
  docsUrl: string | null;
  onDone: () => void;
}) {
  const fieldId = useId();
  const example = curlExample(apiUrl, token.token);
  return (
    <section
      aria-labelledby={`${fieldId}-title`}
      className="flex flex-col gap-4 rounded-md border border-accent-line bg-surface p-4"
    >
      <div>
        <h3 id={`${fieldId}-title`} className="text-sm font-medium text-fg">
          Copy “{token.name}” now
        </h3>
        <p className="mt-1 text-13 text-muted">
          This is the only time Tracebase shows the whole token. Store it as a secret in your CI (for example{" "}
          <code className="font-mono text-xs text-fg">TRACEBASE_TOKEN</code>). If you lose it, revoke it and create
          another.
        </p>
      </div>
      <div className="flex flex-col gap-1.5">
        <label htmlFor={fieldId} className="text-13 text-muted">
          Token
        </label>
        <div className="flex flex-wrap items-center gap-2">
          <Input
            id={fieldId}
            readOnly
            value={token.token}
            onFocus={(event) => event.currentTarget.select()}
            className="min-w-0 flex-1 font-mono text-xs"
          />
          <CopyButton text={token.token} label="token" size="md" />
        </div>
      </div>
      <div className="flex flex-col gap-1.5">
        <div className="flex items-center justify-between gap-2">
          <p className="text-13 text-muted">Try it</p>
          <CopyButton text={example} label="curl command" />
        </div>
        <pre className="overflow-x-auto rounded-sm border border-line bg-bg/60 p-3 font-mono text-xs text-fg">{example}</pre>
        {docsUrl ? (
          <p className="text-xs text-muted">
            To gate pull requests on an eval, follow{" "}
            <a href={docsUrl} target="_blank" rel="noreferrer" className="text-accent underline-offset-4 hover:underline">
              the CI gate guide
            </a>
            .
          </p>
        ) : null}
      </div>
      <Button variant="secondary" className="self-start" onClick={onDone}>
        I&apos;ve stored it
      </Button>
    </section>
  );
}

function TokenRow({ token, people, canRevoke }: { token: ApiToken; people: Record<string, string>; canRevoke: boolean }) {
  const [confirming, setConfirming] = useState(false);
  const [state, action, pending] = useActionState<RevokeTokenState, FormData>(revokeApiToken, { error: null });
  const by = people[token.created_by] ?? "a teammate";
  const dot = token.status === "active" ? "pass" : token.status === "expired" ? "warn" : "fail";
  const label = token.status === "active" ? "Active" : token.status === "expired" ? "Expired" : "Revoked";

  return (
    <li className={cn("flex flex-col gap-3 p-4 text-13", token.status !== "active" && "opacity-70")}>
      <div className="grid gap-x-4 gap-y-2 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-start">
        <div className="min-w-0">
          <p className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <span className="font-medium text-fg">{token.name}</span>
            <code className="font-mono text-xs text-muted">{token.prefix}…</code>
            <StatusDot dot={dot} label={label} />
          </p>
          <p className="mt-1 text-xs text-muted">
            {token.scopes.map((s) => SCOPE_LABEL[s] ?? s).join(", ")}
          </p>
          <p className="mt-1 text-xs text-dim">
            Created <time dateTime={token.created_at}>{formatTimestamp(token.created_at)}</time> by {by}
            {" · "}
            {token.last_used_at ? (
              <>
                last used <time dateTime={token.last_used_at}>{formatTimestamp(token.last_used_at)}</time>
              </>
            ) : (
              "never used"
            )}
            {" · "}
            {token.revoked_at ? (
              <>
                revoked <time dateTime={token.revoked_at}>{formatTimestamp(token.revoked_at)}</time>
              </>
            ) : token.expires_at ? (
              <>
                {token.status === "expired" ? "expired" : "expires"}{" "}
                <time dateTime={token.expires_at}>{formatTimestamp(token.expires_at)}</time>
              </>
            ) : (
              "never expires"
            )}
          </p>
        </div>
        {canRevoke && token.status === "active" && !confirming ? (
          <Button size="sm" variant="ghost" onClick={() => setConfirming(true)}>
            Revoke
          </Button>
        ) : null}
      </div>
      {confirming ? (
        <form action={action} className="flex flex-wrap items-center justify-between gap-3 rounded-sm border border-line p-3">
          <input type="hidden" name="id" value={token.id} />
          <p className="max-w-md text-xs text-muted">
            Revoke “{token.name}”? Anything using it gets 401 from its next request. This can&apos;t be undone.
          </p>
          <div className="flex items-center gap-2">
            <Button type="button" size="sm" variant="ghost" onClick={() => setConfirming(false)}>
              Keep it
            </Button>
            <Button type="submit" size="sm" variant="danger" disabled={pending}>
              {pending ? <Spinner /> : null}
              Revoke token
            </Button>
          </div>
        </form>
      ) : null}
      <p role="alert" className="text-xs text-danger empty:hidden">
        {state.error}
      </p>
    </li>
  );
}
