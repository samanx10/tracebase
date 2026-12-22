"use client";

import { FlaskConical, Undo2 } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { rollback, startEval } from "@/app/app/release-actions";
import { ActionButton } from "@/components/app/ActionButton";
import { LiveStatus } from "@/components/app/StatusBadge";
import { displayModel, type ProviderInfo, type ProvidersResponse, settingsHref, unavailableProvider } from "@/lib/models";
import { promptChange } from "@/lib/prompt-change";
import type { Version } from "@/lib/release";

type Props = {
  agentId: string;
  live: Version;
  saved: Version[];
  caseCount: number;
  rollbackVersion: number | null;
  /** GET /models/providers for the caller; null if it couldn't be loaded. */
  providers?: ProvidersResponse | null;
};

export function VersionComparison({ agentId, live, saved, caseCount, rollbackVersion, providers }: Props) {
  const legacyAliases = providers?.legacy_aliases;
  const [selected, setSelected] = useState("");
  const candidate = saved.find((v) => v.id === selected) ?? saved[0];
  const versions = candidate ? [live, candidate] : [live];
  const change = candidate && promptChange(live.system_prompt, candidate.system_prompt);

  return (
    <div className="@container rounded-md border border-line-strong text-sm wrap-anywhere">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line bg-surface p-4">
        <h2 className="font-medium">{candidate ? "Compare versions" : "Live configuration"}</h2>
        {candidate && (
          <label className="flex flex-wrap items-center gap-2 text-13 text-muted">
            Saved version
            <select
              className="h-9 rounded-sm border border-dim bg-raised px-2 font-mono text-fg focus-visible:outline-accent"
              value={candidate.id}
              onChange={(event) => setSelected(event.target.value)}
            >
              {saved.map((v) => <option key={v.id} value={v.id}>v{v.number}</option>)}
            </select>
          </label>
        )}
      </div>

      <div className={candidate ? "grid divide-y divide-line @xl:grid-cols-2 @xl:divide-x @xl:divide-y-0" : ""}>
        {versions.map((v) => (
          <div key={v.id} className="min-w-0 p-4">
            <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
              <h3 className="flex min-h-8 items-center gap-2 font-mono">
                v{v.number}
                <span className="font-sans text-13 text-muted">{v.is_live ? <LiveStatus /> : "Candidate"}</span>
              </h3>
              {v.is_live ? (
                rollbackVersion != null && (
                  <ActionButton
                    action={rollback}
                    fields={{ agentId, expected_live_version_id: live.id }}
                    label={`Roll back to v${rollbackVersion}`}
                    pendingLabel="Rolling back…"
                    icon={<Undo2 />}
                  />
                )
              ) : caseCount > 0 ? (
                <div className="flex flex-col items-end gap-1.5">
                  <ActionButton
                    action={startEval}
                    fields={{ agentId, versionId: v.id }}
                    label="Eval against live"
                    pendingLabel="Starting…"
                    variant="primary"
                    icon={<FlaskConical />}
                  />
                  <MissingKeyHint info={unavailableProvider(v.model, providers)} />
                </div>
              ) : (
                <span className="text-xs text-muted">Save a case to run an eval.</span>
              )}
            </div>
            <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-2 text-13 text-muted">
              <dt>Model</dt>
              <dd
                className={displayModel(v.model, legacyAliases) !== displayModel(live.model, legacyAliases) ? "font-mono text-accent" : "font-mono text-fg"}
                title={displayModel(v.model, legacyAliases) === v.model ? undefined : `Stored as ${v.model}`}
              >
                {displayModel(v.model, legacyAliases)}
              </dd>
              <dt>Max steps</dt>
              <dd className={v.max_steps !== live.max_steps ? "font-mono text-accent" : "font-mono text-fg"}>{v.max_steps}</dd>
              <dt>Hash</dt>
              <dd className="font-mono" title={v.content_hash}>{v.content_hash.slice(0, 12)}</dd>
              <dt>Tools</dt>
              <dd className="flex flex-wrap gap-x-3 gap-y-1 font-mono text-fg">
                {v.tools.length ? v.tools.map((tool) => (
                  !v.is_live && !live.tools.includes(tool)
                    ? <span key={tool} className="text-accent">+ {tool}</span>
                    : <span key={tool}>{tool}</span>
                )) : "None"}
                {!v.is_live && live.tools.filter((tool) => !v.tools.includes(tool)).map((tool) => (
                  <span key={tool} className="text-muted line-through">{tool}</span>
                ))}
              </dd>
            </dl>
          </div>
        ))}
      </div>

      <div className="border-t border-line p-4">
        {change && (
          <>
            <h3 className="mb-3 font-medium">System prompt changes</h3>
            <div className="grid gap-3 @xl:grid-cols-2">
              {versions.map((v) => {
                const edit = v.is_live ? change.removed : change.added;
                return (
                  <div key={v.id} className="min-w-0">
                    <p className="mb-1.5 text-xs text-muted">v{v.number} · {v.is_live ? "Before" : "After"}</p>
                    <pre tabIndex={0} className="max-h-48 overflow-auto rounded-sm bg-surface p-3 text-13 whitespace-pre-wrap text-muted">
                      {change.prefix}
                      <mark className={v.is_live ? "bg-fail-soft text-fail" : "bg-accent-soft text-accent"}>
                        {edit && !edit.trim() ? JSON.stringify(edit) : edit}
                      </mark>
                      {change.suffix}
                    </pre>
                  </div>
                );
              })}
            </div>
          </>
        )}
        <details className={change ? "mt-3" : ""}>
          <summary className="cursor-pointer text-13 text-muted hover:text-fg">
            {change ? "View full prompts" : candidate ? "System prompt unchanged" : "View system prompt"}
          </summary>
          <div className={change ? "grid gap-3 @xl:grid-cols-2" : ""}>
            {(change ? versions : [live]).map((v) => (
              <div key={v.id} className="mt-3 min-w-0">
                {change && <p className="mb-1.5 text-xs text-muted">v{v.number}</p>}
                <pre tabIndex={0} className="max-h-80 overflow-auto text-13 whitespace-pre-wrap">{v.system_prompt}</pre>
              </div>
            ))}
          </div>
        </details>
        {!candidate && <p className="mt-3 text-13 text-muted">Save a new version to compare it with live.</p>}
      </div>
    </div>
  );
}

/** Said before the eval starts: without a usable key its candidate trials would stop. */
function MissingKeyHint({ info }: { info: ProviderInfo | null }) {
  if (!info) return null;
  return (
    <p role="status" className="max-w-72 text-right text-xs text-warn">
      {info.unavailable_reason ?? `No usable ${info.label} key.`}{" "}
      {info.kind === "byok" ? (
        <Link href={settingsHref("keys")} className="text-accent underline-offset-4 hover:underline">
          Add a key in Settings
        </Link>
      ) : (
        <span className="text-muted">This server can&apos;t run {info.label} models.</span>
      )}
    </p>
  );
}
