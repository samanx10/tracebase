"use client";

import { FilePen, FlaskConical, Play, Undo2 } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { rollback, startEval } from "@/app/app/release-actions";
import { ActionButton } from "@/components/app/ActionButton";
import { ConfirmAction } from "@/components/app/ConfirmAction";
import { LiveStatus } from "@/components/app/StatusBadge";
import { displayModel, type ProviderInfo, type ProvidersResponse, settingsHref, unavailableProvider } from "@/lib/models";
import { diffLines, diffStats, type Hunk, hunks } from "@/lib/line-diff";
import type { Version } from "@/lib/release";

type Props = {
  agentId: string;
  live: Version;
  saved: Version[];
  caseCount: number;
  rollbackVersion: number | null;
  /** Why the caller can't roll back here (GET /settings/release-access), or null if they can. */
  rollbackDeniedReason?: string | null;
  /** GET /models/providers for the caller; null if it couldn't be loaded. */
  providers?: ProvidersResponse | null;
  /** The agent is archived: no new versions, evals or rollbacks. */
  archived?: boolean;
};

export function VersionComparison({
  agentId,
  live,
  saved,
  caseCount,
  rollbackVersion,
  rollbackDeniedReason = null,
  providers,
  archived = false,
}: Props) {
  const legacyAliases = providers?.legacy_aliases;
  const [selected, setSelected] = useState("");
  const candidate = saved.find((v) => v.id === selected) ?? saved[0];
  const versions = candidate ? [live, candidate] : [live];
  const lines = candidate ? diffLines(live.system_prompt, candidate.system_prompt) : [];
  const change = candidate ? hunks(lines, 2) : [];
  const stats = diffStats(lines);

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
              {archived ? null : (
                <Link
                  href={`/app/agents/${agentId}/versions/new?base=v${v.number}`}
                  className="inline-flex items-center gap-1 text-13 text-muted underline-offset-4 hover:text-fg hover:underline"
                >
                  <FilePen className="size-3.5" />
                  New version from v{v.number}
                </Link>
              )}
              {archived ? null : v.is_live ? (
                rollbackVersion != null && (
                  <ConfirmAction
                    action={rollback}
                    fields={{ agentId, expected_live_version_id: live.id }}
                    label={`Roll back to v${rollbackVersion}`}
                    icon={<Undo2 />}
                    title={`Roll back to v${rollbackVersion}?`}
                    evidence={
                      <>
                        <p>
                          Live traffic moves from v{live.number} back to v{rollbackVersion}, the version v{live.number}{" "}
                          was promoted over. There is no gate on a rollback, so it takes effect at once.
                        </p>
                        <p>Runs already in progress finish on the version they started with.</p>
                      </>
                    }
                    confirmLabel={`Roll back to v${rollbackVersion}`}
                    pendingLabel="Rolling back…"
                    successMessage={`v${rollbackVersion} is live again.`}
                    disabledReason={rollbackDeniedReason}
                  />
                )
              ) : caseCount > 0 ? (
                <div className="flex flex-col items-end gap-1.5">
                  <ActionButton
                    action={startEval}
                    fields={{ agentId, versionId: v.id }}
                    idempotent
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
              {!v.is_live && !archived ? (
                <Link
                  href={`/app/agents/${agentId}?version=${v.id}#run`}
                  className="inline-flex items-center gap-1 text-13 text-muted underline-offset-4 hover:text-fg hover:underline"
                >
                  <Play className="size-3.5" />
                  Try v{v.number} on one input
                </Link>
              ) : null}
            </div>
            <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-2 text-13 text-muted">
              <dt>Model</dt>
              <dd
                className={displayModel(v.model, legacyAliases) !== displayModel(live.model, legacyAliases) ? "font-mono text-accent" : "font-mono text-fg"}
                title={displayModel(v.model, legacyAliases) === v.model ? undefined : `Stored as ${v.model}`}
              >
                {displayModel(v.model, legacyAliases)}
              </dd>
              <dt>Output</dt>
              <dd
                className={
                  (v.output_schema?.preset ?? "triage") !== (live.output_schema?.preset ?? "triage")
                    ? "font-mono text-accent"
                    : "font-mono text-fg"
                }
              >
                {v.output_schema?.preset === "json"
                  ? v.output_schema.schema ? "JSON with a schema" : "JSON"
                  : v.output_schema?.preset === "text" ? "Free text" : "Triage result"}
              </dd>
              {v.base_version ? (
                <>
                  <dt>Based on</dt>
                  <dd className="font-mono text-fg">v{v.base_version}</dd>
                </>
              ) : null}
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
        {change.length > 0 && candidate && (
          <>
            <h3 className="mb-3 flex flex-wrap items-baseline gap-x-3 font-medium">
              System prompt changes
              <span className="font-mono text-xs font-normal text-muted">
                v{live.number} → v{candidate.number} · +{stats.added} −{stats.removed} lines
              </span>
            </h3>
            <PromptDiff hunks={change} />
          </>
        )}
        <details className={change.length ? "mt-3" : ""}>
          <summary className="cursor-pointer text-13 text-muted hover:text-fg">
            {change.length ? "View full prompts" : candidate ? "System prompt unchanged" : "View system prompt"}
          </summary>
          <div className={change.length ? "grid gap-3 @xl:grid-cols-2" : ""}>
            {(change.length ? versions : [live]).map((v) => (
              <div key={v.id} className="mt-3 min-w-0">
                {change.length > 0 && <p className="mb-1.5 text-xs text-muted">v{v.number}</p>}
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

/** Unified diff hunks: removed lines in red, added in the accent, a few lines of context. */
export function PromptDiff({ hunks: list }: { hunks: Hunk[] }) {
  return (
    <div className="flex flex-col gap-2">
      {list.map((hunk) => (
        <pre
          key={`${hunk.oldStart}-${hunk.newStart}`}
          tabIndex={0}
          className="max-h-72 overflow-auto rounded-sm border border-line bg-surface py-2 font-mono text-xs leading-relaxed"
        >
          <span className="block px-3 pb-1 text-dim">
            @@ −{hunk.oldStart},{hunk.oldLines} +{hunk.newStart},{hunk.newLines} @@
          </span>
          {hunk.lines.map((line, i) => (
            <span
              key={i}
              className={
                line.kind === "add"
                  ? "block bg-accent-soft px-3 whitespace-pre-wrap text-accent"
                  : line.kind === "del"
                    ? "block bg-fail-soft px-3 whitespace-pre-wrap text-fail"
                    : "block px-3 whitespace-pre-wrap text-muted"
              }
            >
              <span aria-hidden="true" className="mr-2 inline-block w-3 select-none">
                {line.kind === "add" ? "+" : line.kind === "del" ? "−" : " "}
              </span>
              <span className="sr-only">{line.kind === "add" ? "Added: " : line.kind === "del" ? "Removed: " : ""}</span>
              {line.text || " "}
            </span>
          ))}
        </pre>
      ))}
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
