"use client";

import { Play } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { startTransition, useActionState, useEffect, useId, useRef, useState } from "react";

import { type ActionState, startRun } from "@/app/app/run-actions";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";
import { newIdempotencyKey } from "@/lib/idempotency";
import { settingsHref } from "@/lib/models";
import type { InputValue } from "@/lib/runs";
import { type InputMode, inputModeOf, sampleText, type TemplateExample } from "@/lib/templates";
import { cn } from "@/lib/utils";

export type RunFormVersion = { id: string; number: number; is_live: boolean };

type Props = {
  agentId: string;
  /** What the box starts with: the agent's sample input, or a prefilled one. */
  sample: InputValue | null | undefined;
  examples?: TemplateExample[];
  /** All of the agent's versions; with more than one, a picker tries a saved one. */
  versions?: RunFormVersion[];
  /** Preselect a version (e.g. "Try v4" from the versions list). */
  defaultVersionId?: string | null;
  /** Focus the input on load (the ?run=prefill landing). */
  autoFocus?: boolean;
  disabledReason?: string | null;
};

/**
 * Starts one run. Text goes as is; JSON mode sends an object. A version other than
 * live is a playground run: it tries that version and doesn't count as traffic.
 * The Idempotency-Key stays the same until the input or version changes, so a double
 * submit or a retry after a network error makes one run, not two.
 */
export function RunForm({
  agentId,
  sample,
  examples = [],
  versions = [],
  defaultVersionId,
  autoFocus,
  disabledReason,
}: Props) {
  const [state, action, pending] = useActionState<ActionState, FormData>(startRun, { error: null });
  const [text, setText] = useState(sampleText(sample));
  const [mode, setMode] = useState<InputMode>(inputModeOf(sample));
  const live = versions.find((v) => v.is_live);
  // Null follows live. A promotion or rollback clears an older pick, so the form never
  // keeps pointing at the version that was just replaced.
  const [picked, setPicked] = useState(defaultVersionId ?? null);
  const [seenLive, setSeenLive] = useState(live?.id);
  if (seenLive !== live?.id) {
    setSeenLive(live?.id);
    setPicked(null);
  }
  const versionId = picked ?? live?.id ?? "";
  const router = useRouter();
  const pathname = usePathname();
  // Then ?version= in the URL is stale too. Left there, a "Try" link to that same URL
  // would change nothing.
  const firstLive = useRef(live?.id);
  useEffect(() => {
    if (firstLive.current === live?.id) return;
    firstLive.current = live?.id;
    if (defaultVersionId) router.replace(pathname, { scroll: false });
  }, [live?.id, defaultVersionId, pathname, router]);
  const key = useRef<{ value: string; versionId: string } | null>(null);
  const box = useRef<HTMLTextAreaElement>(null);
  const id = useId();
  const chosen = versions.find((v) => v.id === versionId);
  const playground = Boolean(chosen && !chosen.is_live);

  useEffect(() => {
    if (!autoFocus || !box.current) return;
    box.current.focus({ preventScroll: true });
    box.current.scrollIntoView({ block: "center", behavior: "smooth" });
  }, [autoFocus]);

  const changed = () => {
    key.current = null;
  };

  return (
    <form
      className="flex flex-col gap-3"
      onSubmit={(event) => {
        event.preventDefault();
        if (pending) return;
        if (key.current?.versionId !== versionId) key.current = { value: newIdempotencyKey(), versionId };
        const data = new FormData(event.currentTarget);
        data.set("idempotencyKey", key.current.value);
        startTransition(() => action(data));
      }}
    >
      <input type="hidden" name="agentId" value={agentId} />
      <input type="hidden" name="mode" value={mode} />
      {playground ? <input type="hidden" name="versionId" value={versionId} /> : null}
      <div className="flex flex-wrap items-end justify-between gap-2">
        <Label htmlFor={`${id}-input`} className="text-13 font-medium">
          Input
        </Label>
        <div role="radiogroup" aria-label="Input format" className="flex rounded-sm border border-line-strong p-0.5 text-xs">
          {(["text", "json"] as const).map((m) => (
            <button
              key={m}
              type="button"
              role="radio"
              aria-checked={mode === m}
              disabled={pending}
              onClick={() => {
                setMode(m);
                changed();
              }}
              className={cn(
                "rounded-xs px-2 py-1 text-muted focus-visible:outline-2 focus-visible:outline-accent",
                mode === m && "bg-raised text-fg",
              )}
            >
              {m === "text" ? "Text" : "JSON object"}
            </button>
          ))}
        </div>
      </div>
      <Textarea
        ref={box}
        id={`${id}-input`}
        name="input"
        rows={5}
        maxLength={20000}
        required
        readOnly={pending}
        value={text}
        spellCheck={mode === "text"}
        aria-describedby={`${id}-hint`}
        onChange={(event) => {
          setText(event.target.value);
          changed();
        }}
        className={cn(
          "min-h-32 resize-y border-line-strong bg-bg/60 text-sm leading-relaxed",
          mode === "json" && "font-mono text-xs",
        )}
      />
      <p id={`${id}-hint`} className="text-xs text-dim">
        {mode === "json" ? "Sent as a JSON object." : "Sent as plain text."}
      </p>
      {examples.length ? (
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-xs text-muted">Examples</span>
          {examples.map((example) => (
            <Button
              key={example.label}
              type="button"
              size="sm"
              disabled={pending}
              aria-pressed={text === example.input}
              onClick={() => {
                setText(example.input);
                setMode("text");
                changed();
              }}
            >
              {example.label}
            </Button>
          ))}
        </div>
      ) : null}
      {versions.length > 1 ? (
        <div className="flex flex-col gap-1.5">
          <Label htmlFor={`${id}-version`} className="text-xs font-normal text-muted">
            Version
          </Label>
          <select
            id={`${id}-version`}
            value={versionId}
            disabled={pending}
            onChange={(event) => {
              setPicked(event.target.value);
            }}
            className="h-8 w-fit min-w-40 rounded-sm border border-line-strong bg-bg/60 px-2 font-mono text-sm text-fg focus-visible:outline-2 focus-visible:outline-accent"
          >
            {versions.map((v) => (
              <option key={v.id} value={v.id}>
                v{v.number}
                {v.is_live ? " · live" : " · try"}
              </option>
            ))}
          </select>
          {playground ? (
            <p className="text-xs text-muted">
              Tries v{chosen?.number} on this input only. It isn&apos;t traffic, so it stays out of metrics.
            </p>
          ) : null}
        </div>
      ) : null}
      <div role="alert" className="text-sm text-danger empty:hidden">
        {state.error}
        {state.code === "model_key_missing" ? (
          <>
            {" "}
            <Link href={settingsHref("keys")} className="text-accent underline-offset-4 hover:underline">
              Open Settings
            </Link>
          </>
        ) : null}
      </div>
      {disabledReason ? <p className="text-xs text-dim">{disabledReason}</p> : null}
      <Button type="submit" size="lg" variant="primary" disabled={pending || Boolean(disabledReason)}>
        {pending ? <Spinner /> : <Play className="fill-current" />}
        {pending ? "Starting…" : playground ? `Try v${chosen?.number}` : "Run agent"}
      </Button>
    </form>
  );
}
