"use client";

import { Plus } from "lucide-react";
import Link from "next/link";
import { startTransition, useActionState, useId, useState } from "react";

import type { ActionState } from "@/app/app/run-actions";
import { createVersion } from "@/app/app/release-actions";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { type ToolInfo, type ToolsResponse } from "@/lib/conduit";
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

type Base = { number: number; systemPrompt: string; model: string; tools: string[]; maxSteps: number };

const FALLBACK_TOOLS: ToolInfo[] = [
  { name: "reset_password", description: "", risk: "high", source: "tracebase" },
  { name: "search_runbooks", description: "", risk: "low", source: "tracebase" },
];

/** F7. Starts from the live version; saving creates the next immutable version. */
export function NewVersionDialog({
  agentId,
  base,
  nextNumber,
  providers,
  tools,
}: {
  agentId: string;
  base: Base;
  nextNumber: number;
  /** GET /models/providers for the caller; null if it couldn't be loaded. */
  providers: ProvidersResponse | null;
  /** GET /tools: Tracebase's own tools and the Conduit agent's grants; null if unavailable. */
  tools: ToolsResponse | null;
}) {
  const [open, setOpen] = useState(false);
  // Close on success from the action itself, not from an effect watching its result.
  const [state, action, pending] = useActionState(async (prev: ActionState, form: FormData) => {
    const next = await createVersion(prev, form);
    if (next.done) setOpen(false);
    return next;
  }, { error: null });

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button variant="primary">
          <Plus />
          New version
        </Button>
      </DialogTrigger>
      <DialogContent className="max-h-[90dvh] overflow-y-auto border-line-strong bg-surface sm:max-w-2xl">
        <form
          className="flex flex-col gap-5"
          onSubmit={(event) => {
            event.preventDefault();
            const data = new FormData(event.currentTarget);
            startTransition(() => action(data));
          }}
        >
          <DialogHeader>
            <DialogTitle className="font-normal tracking-tight">New version from v{base.number}</DialogTitle>
            <DialogDescription>
              Versions are immutable. This one won&apos;t serve traffic until it passes an eval against the live
              version and you promote it.
            </DialogDescription>
          </DialogHeader>
          <input type="hidden" name="agentId" value={agentId} />
          <div className="flex flex-col gap-2">
            <Label htmlFor="systemPrompt">System prompt</Label>
            <Textarea
              id="systemPrompt"
              name="systemPrompt"
              rows={12}
              required
              maxLength={20000}
              defaultValue={base.systemPrompt}
              className="max-h-[45vh] border-line-strong bg-bg/60 font-mono text-xs leading-relaxed"
            />
          </div>
          <ModelPicker base={base.model} providers={providers} />
          <div className="grid gap-4 sm:grid-cols-[8rem_auto]">
            <div className="flex flex-col gap-2">
              <Label htmlFor="maxSteps">Max steps</Label>
              <Input
                id="maxSteps"
                name="maxSteps"
                type="number"
                min={1}
                max={20}
                required
                defaultValue={base.maxSteps}
                className="border-line-strong bg-bg/60 font-mono"
              />
            </div>
            <ToolPicker base={base.tools} tools={tools} />
          </div>
          <p role="alert" className="text-sm text-danger empty:hidden">
            {state.error}
          </p>
          <DialogFooter>
            <DialogClose asChild>
              <Button type="button" variant="ghost">
                Cancel
              </Button>
            </DialogClose>
            <Button type="submit" variant="primary" disabled={pending}>
              {pending ? "Saving…" : `Save as v${nextNumber}`}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

/** Tracebase's tools, then the Conduit agent's grants. Conduit tools are frozen into the version when it's saved. */
function ToolPicker({ base, tools }: { base: string[]; tools: ToolsResponse | null }) {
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
          <ToolOption key={tool.name} tool={tool} checked={base.includes(tool.name)} />
        ))}
        <p className="text-xs text-muted">
          <code>reset_password</code> simulates a reset for an @acme.test user. Each request pauses for review here.
        </p>
      </fieldset>
      <fieldset className="flex flex-col gap-1">
        <legend className="mb-1.5 text-xs font-medium text-muted">Conduit tools</legend>
        {conduit?.tools.map((tool) => (
          <ToolOption key={tool.name} tool={tool} checked={base.includes(tool.name)} />
        ))}
        {stale.map((name) => (
          <ToolOption key={name} tool={{ name, description: "", risk: "low", source: "conduit" }} checked stale />
        ))}
        <p className="text-xs text-muted">
          {conduit?.error ? (
            <span className="text-warn">Couldn&apos;t list Conduit tools: {conduit.error.message} </span>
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

function ToolOption({ tool, checked, stale }: { tool: ToolInfo; checked: boolean; stale?: boolean }) {
  return (
    <Label className="flex min-h-9 flex-wrap items-center gap-x-2 gap-y-0.5 py-1 font-normal">
      <Checkbox name="tools" value={tool.name} defaultChecked={checked} />
      <span className="font-mono">{tool.name}</span>
      {stale ? (
        <span className="text-xs text-warn">No longer granted: saving fails until you untick it</span>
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
function ModelPicker({ base, providers }: { base: string; providers: ProvidersResponse | null }) {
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
