"use client";

import { KeyRound } from "lucide-react";
import { useActionState, useState } from "react";

import {
  clearModelKey,
  saveModelKey,
  type SettingsState,
  verifyModelKey,
  type VerifyState,
} from "@/app/app/settings-actions";
import { StatusDot } from "@/components/app/StatusBadge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { formatDuration, formatTimestamp } from "@/lib/format";
import { type KeyProvider, type KeyScope, type KeySummary, MODEL_ID_HTML_PATTERN, runErrorInfo } from "@/lib/models";
import { cn } from "@/lib/utils";

const SCOPES: { value: KeyScope; label: string; detail: string }[] = [
  {
    value: "workspace",
    label: "Workspace (everyone in this project)",
    detail: "Runs by anyone here use it when they have no key of their own.",
  },
  { value: "personal", label: "Just me", detail: "Only runs you start. Used before the workspace key." },
];

type Props = {
  provider: KeyProvider;
  label: string;
  hint: string;
  verifyModel: string | null;
  keys: Partial<Record<KeyScope, KeySummary>>;
  /** Demo sessions and servers without a secrets key: show, don't edit. */
  readOnly: boolean;
};

/** One provider's two key slots (workspace, personal), with add/replace, verify and clear. */
export function ProviderKeys({ provider, label, hint, verifyModel, keys, readOnly }: Props) {
  const [editing, setEditing] = useState(false);
  const [saved, setSaved] = useState<string | null>(null);
  const [state, action, saving] = useActionState(async (prev: SettingsState, form: FormData) => {
    const next = await saveModelKey(prev, form);
    if (next.done) {
      setEditing(false);
      setSaved(next.message ?? "Saved.");
    }
    return next;
  }, { error: null });
  const [scope, setScope] = useState<KeyScope | null>(null);
  const hasKey = Boolean(keys.workspace || keys.personal);
  const replacing = scope ? keys[scope] : undefined;

  return (
    <article aria-labelledby={`${provider}-keys`} className="rounded-md border border-line-strong">
      <header className="flex flex-col gap-1 border-b border-line p-4">
        <h3 id={`${provider}-keys`} className="flex items-center gap-2 text-sm font-medium text-fg">
          <KeyRound aria-hidden="true" className="size-3.5 text-dim" />
          {label}
        </h3>
        <p className="text-13 text-muted">{hint}</p>
      </header>

      <ul className="divide-y divide-line">
        {SCOPES.map((s) => (
          <KeySlot
            key={s.value}
            provider={provider}
            scope={s.value}
            summary={keys[s.value]}
            verifyModel={verifyModel}
            readOnly={readOnly}
            onCleared={() => setSaved(null)}
          />
        ))}
      </ul>

      {readOnly ? null : (
        <div className="border-t border-line p-4">
          {hasKey ? (
            <p className="mb-3 text-xs text-dim">
              Verify sends one tiny request (a few tokens) to {label}, billed to that key.
            </p>
          ) : null}
          {editing ? (
            <form action={action} className="flex max-w-xl flex-col gap-4">
              <input type="hidden" name="provider" value={provider} />
              <fieldset className="flex flex-col gap-2">
                <legend className="mb-2 text-13 text-fg">Who can use this key</legend>
                {SCOPES.map((s) => (
                  <label
                    key={s.value}
                    className={cn(
                      "flex cursor-pointer items-start gap-3 rounded-sm border bg-surface p-3",
                      scope === s.value ? "border-accent-line" : "border-line hover:border-line-strong",
                    )}
                  >
                    <input
                      type="radio"
                      name="scope"
                      value={s.value}
                      required
                      checked={scope === s.value}
                      onChange={() => setScope(s.value)}
                      className="mt-0.5 accent-[var(--color-accent)]"
                    />
                    <span>
                      <span className="block text-sm text-fg">{s.label}</span>
                      <span className="block text-xs text-muted">{s.detail}</span>
                    </span>
                  </label>
                ))}
              </fieldset>
              <div className="flex flex-col gap-1.5">
                <label htmlFor={`${provider}-key`} className="text-13 text-muted">
                  API key
                  {replacing ? <span className="text-dim"> · replaces the key ending {replacing.last4}</span> : null}
                </label>
                <Input
                  id={`${provider}-key`}
                  name="key"
                  type="password"
                  autoComplete="off"
                  spellCheck={false}
                  required
                  minLength={8}
                  maxLength={1000}
                  className="font-mono"
                />
              </div>
              {provider === "openai" ? (
                <div className="flex flex-col gap-1.5">
                  <label htmlFor="openai-base-url" className="text-13 text-muted">
                    Base URL <span className="text-dim">(optional)</span>
                  </label>
                  <Input
                    id="openai-base-url"
                    name="base_url"
                    type="url"
                    placeholder="https://api.openai.com/v1"
                    defaultValue={replacing?.base_url ?? ""}
                    aria-describedby="openai-base-url-hint"
                    className="font-mono"
                  />
                  <p id="openai-base-url-hint" className="text-xs text-dim">
                    Empty means OpenAI. For OpenRouter, Groq, Together or your own server, paste its OpenAI-compatible
                    base URL.
                  </p>
                </div>
              ) : null}
              <p role="alert" className="text-sm text-danger empty:hidden">
                {state.error}
              </p>
              <div className="flex flex-wrap items-center gap-2">
                <Button type="submit" variant="primary" disabled={saving}>
                  {saving ? <Spinner /> : null}
                  Save key
                </Button>
                <Button type="button" variant="ghost" onClick={() => setEditing(false)}>
                  Cancel
                </Button>
              </div>
            </form>
          ) : (
            <div className="flex flex-wrap items-center gap-3">
              <Button
                onClick={() => {
                  setEditing(true);
                  setSaved(null);
                  setScope(null);
                }}
              >
                {hasKey ? "Add or replace a key" : "Add a key"}
              </Button>
              <p role="status" className="text-xs text-muted empty:hidden">
                {saved}
              </p>
            </div>
          )}
        </div>
      )}
    </article>
  );
}

function KeySlot({
  provider,
  scope,
  summary,
  verifyModel,
  readOnly,
  onCleared,
}: {
  provider: KeyProvider;
  scope: KeyScope;
  summary: KeySummary | undefined;
  verifyModel: string | null;
  readOnly: boolean;
  onCleared: () => void;
}) {
  const [confirming, setConfirming] = useState(false);
  const [clearState, clear, clearing] = useActionState(async (prev: SettingsState, form: FormData) => {
    const next = await clearModelKey(prev, form);
    if (next.done) {
      setConfirming(false);
      onCleared();
    }
    return next;
  }, { error: null });
  const [verifyState, verify, verifying] = useActionState<VerifyState, FormData>(verifyModelKey, { error: null });
  const name = scope === "workspace" ? "Workspace key" : "Your key";
  const result = verifyState.result;
  const failed = result && !result.ok ? runErrorInfo(result.code) : null;

  return (
    <li className="flex flex-col gap-3 p-4 text-13">
      <div className="grid gap-x-4 gap-y-2 sm:grid-cols-[9rem_minmax(0,1fr)_auto] sm:items-center">
        <div>
          <p className="text-fg">{name}</p>
          <p className="text-xs text-dim">{scope === "workspace" ? "Everyone in this project" : "Just me"}</p>
        </div>
        {summary ? (
          <div className="min-w-0 wrap-anywhere">
            <p className="font-mono text-fg">
              <span aria-label={`Key ending in ${summary.last4}`}>••••{summary.last4}</span>
              {summary.base_url ? <span className="ml-3 text-muted">{summary.base_url}</span> : null}
            </p>
            <p className="text-xs text-muted">
              Updated <time dateTime={summary.updated_at}>{formatTimestamp(summary.updated_at)}</time>
              {scope === "workspace" ? (summary.set_by_you ? " by you" : " by a teammate") : null}
            </p>
          </div>
        ) : (
          <p className="text-dim">No key</p>
        )}
        {summary && !readOnly && !confirming ? (
          <div className="flex flex-wrap items-center gap-2">
            <form action={verify} className="flex flex-wrap items-center gap-2">
              <input type="hidden" name="provider" value={provider} />
              <input type="hidden" name="scope" value={scope} />
              {provider === "openai" ? (
                <Input
                  name="model"
                  aria-label="Model to test"
                  placeholder={verifyModel ?? "model id"}
                  pattern={MODEL_ID_HTML_PATTERN}
                  title="The model id this endpoint serves"
                  className="h-7 w-36 font-mono text-xs"
                />
              ) : null}
              <Button type="submit" size="sm" disabled={verifying}>
                {verifying ? <Spinner /> : null}
                {verifying ? "Verifying…" : "Verify"}
              </Button>
            </form>
            <Button size="sm" variant="ghost" onClick={() => setConfirming(true)}>
              Clear
            </Button>
          </div>
        ) : null}
      </div>

      {confirming ? (
        <form action={clear} className="flex flex-wrap items-center justify-between gap-3 rounded-sm border border-line p-3">
          <input type="hidden" name="provider" value={provider} />
          <input type="hidden" name="scope" value={scope} />
          <p className="max-w-md text-xs text-muted">
            {scope === "workspace"
              ? "Clear the workspace key? Runs that rely on it stop at their next model turn with model_key_missing."
              : "Clear your key? Your runs fall back to the workspace key, if there is one."}
          </p>
          <div className="flex items-center gap-2">
            <Button type="button" size="sm" variant="ghost" onClick={() => setConfirming(false)}>
              Keep it
            </Button>
            <Button type="submit" size="sm" variant="danger" disabled={clearing}>
              {clearing ? <Spinner /> : null}
              Clear key
            </Button>
          </div>
        </form>
      ) : null}

      <p role="alert" className="text-xs text-danger empty:hidden">
        {clearState.error ?? verifyState.error}
      </p>
      {result && !verifying ? (
        <div role="status" className="flex flex-col gap-1 text-xs wrap-anywhere">
          {result.ok ? (
            <StatusDot
              dot="pass"
              label={`Works. ${result.model} answered${result.latency_ms === undefined ? "" : ` in ${formatDuration(result.latency_ms)}`}.`}
            />
          ) : (
            <>
              <StatusDot dot="fail" label={failed ? failed.title : `Failed with ${result.code ?? "an unknown error"}`} />
              <p className="text-muted">
                {result.message}
                {result.code ? <code className="ml-2 font-mono text-dim">{result.code}</code> : null}
              </p>
            </>
          )}
        </div>
      ) : null}
    </li>
  );
}
