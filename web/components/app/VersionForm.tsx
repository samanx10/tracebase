"use client";

import Link from "next/link";
import { useEffect, useId, useState } from "react";

import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { healthProblem, type ToolInfo, type ToolsResponse } from "@/lib/conduit";
import {
  DEFAULT_LEGACY_ALIASES,
  formatModelRef,
  MODEL_ID_HTML_PATTERN,
  parseModelRef,
  PROVIDER_HINT,
  PROVIDER_LABEL,
  type ProviderId,
  type ProviderInfo,
  type ProvidersResponse,
  settingsHref,
} from "@/lib/models";

const FALLBACK_TOOLS: ToolInfo[] = [
  { name: "lookup_user", description: "", risk: "low", source: "tracebase" },
  { name: "reset_password", description: "", risk: "high", source: "tracebase" },
  { name: "search_runbooks", description: "", risk: "low", source: "tracebase" },
];

/** Tracebase's tools, then the Conduit agent's grants. Conduit tools are frozen into the version when it's saved. */
export function ToolPicker({
  base,
  tools,
  onChange,
}: {
  base: string[];
  tools: ToolsResponse | null;
  /** Called with the ticked tools whenever one changes. */
  onChange?: (tools: string[]) => void;
}) {
  const [picked, setPicked] = useState(() => new Set(base));
  const toggle = (name: string, on: boolean) => {
    const next = new Set(picked);
    if (on) next.add(name);
    else next.delete(name);
    setPicked(next);
    onChange?.([...next].sort());
  };
  const local = tools?.tools ?? FALLBACK_TOOLS;
  const conduit = tools?.conduit;
  const offered = new Set((conduit?.tools ?? []).map((t) => t.name));
  // A Conduit tool the live version uses but the agent is no longer granted.
  const stale = base.filter((name) => name.startsWith("conduit.") && !offered.has(name));
  return (
    <div className="flex flex-col gap-4">
      <fieldset className="flex flex-col gap-1">
        <legend className="mb-1.5 text-xs font-medium text-muted">Tools</legend>
        {local.map((tool) => (
          <ToolOption key={tool.name} tool={tool} checked={picked.has(tool.name)} onToggle={toggle} />
        ))}
        <p className="text-xs text-muted">
          <code>lookup_user</code> reads a made-up @acme.test directory. <code>reset_password</code> simulates a reset
          there; each request pauses for review here.
        </p>
      </fieldset>
      <fieldset className="flex flex-col gap-1">
        <legend className="mb-1.5 text-xs font-medium text-muted">Conduit tools</legend>
        {conduit?.tools.map((tool) => (
          <ToolOption key={tool.name} tool={tool} checked={picked.has(tool.name)} onToggle={toggle} />
        ))}
        {stale.map((name) => (
          <ToolOption
            key={name}
            tool={{ name, description: "", risk: "low", source: "conduit" }}
            checked={picked.has(name)}
            onToggle={toggle}
            stale
          />
        ))}
        <p className="text-xs text-muted">
          {conduit?.error ? (
            <span className="text-warn">Couldn&apos;t list Conduit tools: {conduit.error.message} </span>
          ) : conduit?.health?.state === "failing" ? (
            // W9: the last call through this connection failed, though listing worked now.
            <span className="text-warn">{healthProblem(conduit.health)} </span>
          ) : !conduit?.connected ? (
            <>No Conduit connection. </>
          ) : (
            <>High-risk Conduit calls wait for approval in Conduit, not here. </>
          )}
          {!conduit?.connected || conduit.error ? (
            <Link href={settingsHref("conduit")} className="text-accent underline-offset-4 hover:underline">
              Connect Conduit in Settings
            </Link>
          ) : null}
        </p>
      </fieldset>
    </div>
  );
}

function ToolOption({
  tool,
  checked,
  stale,
  onToggle,
}: {
  tool: ToolInfo;
  checked: boolean;
  stale?: boolean;
  onToggle: (name: string, on: boolean) => void;
}) {
  return (
    <Label className="flex min-h-9 flex-wrap items-center gap-x-2 gap-y-0.5 py-1 font-normal">
      <Checkbox
        name="tools"
        value={tool.name}
        checked={checked}
        onCheckedChange={(value) => onToggle(tool.name, value === true)}
      />
      <span className="font-mono">{tool.name}</span>
      {stale ? (
        <span className="text-xs text-warn">
          Not granted to this workspace&apos;s Conduit agent: saving fails until you untick it
        </span>
      ) : tool.risk === "high" ? (
        <span className="text-xs text-warn">{tool.source === "conduit" ? "High risk · Conduit approves" : "High risk · you approve"}</span>
      ) : null}
    </Label>
  );
}

const FALLBACK_PROVIDERS: ProviderId[] = ["fake", "anthropic", "openai", "gemini"];

/**
 * Provider + model id, submitted as one `provider:model` field. Availability is per
 * caller: when the chosen provider has no usable key the version can still be saved,
 * but its runs would stop with model_key_missing, so say that here and link to Settings.
 */
export function ModelPicker({
  base,
  providers,
  onChange,
}: {
  base: string;
  providers: ProvidersResponse | null;
  /** Called with the `provider:model` reference whenever it changes. */
  onChange?: (ref: string) => void;
}) {
  const aliases = providers?.legacy_aliases ?? DEFAULT_LEGACY_ALIASES;
  const parsed = parseModelRef(base, aliases);
  const list: Pick<ProviderInfo, "id" | "label">[] = providers?.providers.filter(
    (p) => p.id !== "vertex" || p.available || parsed?.provider === "vertex",
  ) ?? FALLBACK_PROVIDERS.map((id) => ({ id, label: PROVIDER_LABEL[id] }));
  const [provider, setProvider] = useState<ProviderId>(parsed?.provider ?? "fake");
  const [model, setModel] = useState(parsed?.model ?? "");
  const info = providers?.providers.find((p) => p.id === provider) ?? null;
  const listId = useId();
  const statusId = useId();
  const ref = formatModelRef(provider, model);
  useEffect(() => {
    onChange?.(ref);
  }, [onChange, ref]);

  return (
    <div className="flex flex-col gap-2">
      <div className="grid gap-4 sm:grid-cols-[13rem_minmax(0,1fr)]">
        <div className="flex flex-col gap-2">
          <Label htmlFor="provider">Provider</Label>
          <select
            id="provider"
            value={provider}
            onChange={(event) => {
              const next = event.target.value as ProviderId;
              setProvider(next);
              const suggestions = providers?.providers.find((p) => p.id === next)?.suggested_models ?? [];
              if (next !== parsed?.provider && suggestions.length) setModel(suggestions[0]);
              else if (next === parsed?.provider) setModel(parsed.model);
            }}
            aria-describedby={statusId}
            className="h-8 rounded-sm border border-line-strong bg-bg/60 px-2 text-sm text-fg focus-visible:outline-2 focus-visible:outline-accent"
          >
            {list.map((p) => (
              <option key={p.id} value={p.id}>
                {p.label}
              </option>
            ))}
          </select>
        </div>
        <div className="flex flex-col gap-2">
          <Label htmlFor="modelId">Model id</Label>
          <Input
            id="modelId"
            required
            list={listId}
            value={model}
            onChange={(event) => setModel(event.target.value)}
            pattern={MODEL_ID_HTML_PATTERN}
            title="Letters, digits and . _ : / @ + -, starting with a letter or digit"
            autoComplete="off"
            spellCheck={false}
            className="border-line-strong bg-bg/60 font-mono"
          />
          <datalist id={listId}>
            {(info?.suggested_models ?? []).map((m) => (
              <option key={m} value={m} />
            ))}
          </datalist>
        </div>
      </div>
      <input type="hidden" name="model" value={ref} />
      <div id={statusId} className="text-xs text-muted">
        <ProviderStatus info={info} provider={provider} />
        {parsed?.legacy && ref === formatModelRef(parsed.provider, parsed.model) ? (
          <p className="mt-1 text-dim">
            The current version uses the older name <code className="font-mono">{base}</code>. Saving writes{" "}
            <code className="font-mono">{ref}</code>, the same model.
          </p>
        ) : null}
      </div>
    </div>
  );
}

function ProviderStatus({ info, provider }: { info: ProviderInfo | null; provider: ProviderId }) {
  if (!info) return <p>{PROVIDER_HINT[provider]}</p>;
  if (info.kind === "offline") return <p>{PROVIDER_HINT.fake}</p>;
  if (info.available) {
    const which = info.kind === "server"
      ? "server credentials"
      : info.keys.personal ? "your own key" : "the workspace key";
    return <p>Your runs will use {which}. Runs started by teammates use their own key, else the workspace key.</p>;
  }
  return (
    <p role="status" className="rounded-sm border border-warn/40 p-2.5 text-warn">
      {info.unavailable_reason ?? "No usable key for this provider."}{" "}
      <span className="text-muted">
        You can still save this version, but its runs will stop with{" "}
        <code className="font-mono">{info.kind === "server" ? "model_unavailable" : "model_key_missing"}</code>
        {info.kind === "byok" ? " until someone adds a key." : "."}
      </span>
      {info.kind === "byok" ? (
        <>
          {" "}
          <Link href={settingsHref("keys")} className="text-accent underline-offset-4 hover:underline">
            Open Settings
          </Link>
        </>
      ) : null}
    </p>
  );
}
