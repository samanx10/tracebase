"use client";

import { ArrowRight, KeyRound } from "lucide-react";
import Link from "next/link";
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
import { keyPrefixWarning, tryItHref } from "@/lib/key-hints";
import {
  type KeyProvider,
  type KeyScope,
  type KeySummary,
  MODEL_ID_HTML_PATTERN,
  runErrorInfo,
  type VerifyResult,
} from "@/lib/models";
import { ADMIN_ONLY } from "@/lib/roles";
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
  /** Members: the workspace key is shown but only admins change it. Personal keys stay editable. */
  workspaceLocked?: boolean;
  /** An agent to try a working key on (the first one), or null to start a new agent. */
  tryAgentId?: string | null;
};

/** One provider's two key slots (workspace, personal), with add/replace, verify and clear. */
export function ProviderKeys({
  provider,
  label,
  hint,
  verifyModel,
  keys,
  readOnly,
  workspaceLocked = false,
  tryAgentId = null,
}: Props) {
  // Most keys are for the whole project; members can only add their own.
  const defaultScope: KeyScope = workspaceLocked ? "personal" : "workspace";
  const [editing, setEditing] = useState(false);
  const [saved, setSaved] = useState<string | null>(null);
  const [check, setCheck] = useState<VerifyResult | null>(null);
  const [keyText, setKeyText] = useState("");
  const [baseUrl, setBaseUrl] = useState("");
  const [state, action, saving] = useActionState(async (prev: SettingsState, form: FormData) => {
    const next = await saveModelKey(prev, form);
    if (next.done) {
      setEditing(false);
      setSaved(next.message ?? "Saved.");
      setCheck(next.verify ?? null);
      setKeyText("");
    }
    return next;
  }, { error: null });
  const [scope, setScope] = useState<KeyScope | null>(defaultScope);
  const warning = keyPrefixWarning(provider, keyText, Boolean(baseUrl.trim()));
  const hasKey = Boolean(keys.workspace || keys.personal);
  const choices = workspaceLocked ? SCOPES.filter((s) => s.value !== "workspace") : SCOPES;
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
            readOnly={readOnly || (workspaceLocked && s.value === "workspace")}
            lockedReason={!readOnly && workspaceLocked && s.value === "workspace" ? ADMIN_ONLY : null}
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
                {choices.map((s) => (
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
                  value={keyText}
                  onChange={(event) => setKeyText(event.target.value)}
                  aria-describedby={warning ? `${provider}-key-warning` : undefined}
                  className="font-mono"
                />
                {warning ? (
                  <p id={`${provider}-key-warning`} className="text-xs text-warn">
                    {warning}
                  </p>
                ) : null}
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
                    value={baseUrl}
                    onChange={(event) => setBaseUrl(event.target.value)}
                    aria-describedby="openai-base-url-hint"
                    className="font-mono"
                  />
                  <p id="openai-base-url-hint" className="text-xs text-dim">
                    Empty means OpenAI. For OpenRouter, Groq, Together or your own server, paste its OpenAI-compatible
                    base URL.
                  </p>
                </div>
              ) : null}
              {provider === "openai" && baseUrl.trim() ? (
                <div className="flex flex-col gap-1.5">
                  <label htmlFor="openai-verify-model" className="text-13 text-muted">
                    Model to check with <span className="text-dim">(optional)</span>
                  </label>
                  <Input
                    id="openai-verify-model"
                    name="model"
                    placeholder="a model id this endpoint serves"
                    pattern={MODEL_ID_HTML_PATTERN}
                    title="The model id this endpoint serves"
                    className="font-mono"
                  />
                </div>
              ) : null}
              <p className="text-xs text-dim">
                Saving checks the key with one tiny request (a few tokens) to {label}, billed to that key.
              </p>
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
                  setCheck(null);
                  setScope(defaultScope);
                  setBaseUrl(keys[defaultScope]?.base_url ?? "");
                }}
              >
                {hasKey ? "Add or replace a key" : "Add a key"}
              </Button>
              <p role="status" className="text-xs text-muted empty:hidden">
                {saved}
              </p>
            </div>
          )}
          {!editing && check ? <SavedCheck provider={provider} result={check} tryAgentId={tryAgentId} /> : null}
        </div>
      )}
    </article>
  );
}

/** The check run right after saving, and where to go next when the key works. */
function SavedCheck({
  provider,
  result,
  tryAgentId,
}: {
  provider: KeyProvider;
  result: VerifyResult;
  tryAgentId: string | null;
}) {
  const failed = result.ok ? null : runErrorInfo(result.code);
  return (
    <div role="status" className="mt-3 flex flex-col gap-2 text-xs wrap-anywhere">
      {result.ok ? (
        <>
          <StatusDot
            dot="pass"
            label={`Works. ${result.model} answered${result.latency_ms === undefined ? "" : ` in ${formatDuration(result.latency_ms)}`}.`}
          />
          <Button asChild size="sm" variant="secondary" className="self-start">
            <Link href={tryItHref(provider, tryAgentId)}>
              Try it in a new version
              <ArrowRight aria-hidden="true" />
            </Link>
          </Button>
        </>
      ) : (
        <>
          <StatusDot dot="fail" label={failed ? `Saved, but ${failed.title.toLowerCase()}` : "Saved, but the check failed"} />
          <p className="text-muted">
            {result.message}
            {result.code ? <code className="ml-2 font-mono text-dim">{result.code}</code> : null}
          </p>
        </>
      )}
    </div>
  );
}

function KeySlot({
  provider,
  scope,
  summary,
  verifyModel,
  readOnly,
  lockedReason,
  onCleared,
}: {
  provider: KeyProvider;
  scope: KeyScope;
  summary: KeySummary | undefined;
  verifyModel: string | null;
  readOnly: boolean;
  /** Why this slot is read-only for the caller, shown in place of its buttons. */
  lockedReason: string | null;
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
        ) : lockedReason ? (
          <p className="text-xs text-dim">{lockedReason}</p>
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
