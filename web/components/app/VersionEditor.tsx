"use client";

import { FlaskConical, Save } from "lucide-react";
import { useRouter } from "next/navigation";
import { startTransition, useActionState, useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import { toast } from "sonner";

import { createVersion, type VersionState } from "@/app/app/release-actions";
import { PromptDiff } from "@/components/app/VersionComparison";
import { ModelPicker, ToolPicker } from "@/components/app/VersionForm";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import type { ToolsResponse } from "@/lib/conduit";
import { clearDraft, draftKey, isDirty, readDraft, type VersionDraft, writeDraft } from "@/lib/draft";
import { newIdempotencyKey } from "@/lib/idempotency";
import { diffLines, diffStats, hunks, splitLines } from "@/lib/line-diff";
import type { ProvidersResponse } from "@/lib/models";
import type { OutputSchema } from "@/lib/runs";
import { cn } from "@/lib/utils";

export type EditorBase = {
  id: string;
  number: number;
  systemPrompt: string;
  model: string;
  tools: string[];
  maxSteps: number;
  outputSchema: OutputSchema | null;
};

type Fields = Omit<VersionDraft, "savedAt">;

function fieldsOf(base: EditorBase, model = base.model): Fields {
  return {
    systemPrompt: base.systemPrompt,
    model,
    tools: [...base.tools].sort(),
    maxSteps: base.maxSteps,
    outputPreset: base.outputSchema?.preset ?? "triage",
    schema:
      base.outputSchema?.preset === "json" && base.outputSchema.schema
        ? JSON.stringify(base.outputSchema.schema, null, 2)
        : "",
  };
}

function schemaProblem(fields: Fields): string | null {
  if (fields.outputPreset !== "json" || !fields.schema.trim()) return null;
  try {
    const value = JSON.parse(fields.schema);
    if (typeof value !== "object" || value === null || Array.isArray(value)) return "The schema must be a JSON object.";
    return null;
  } catch (err) {
    return `Not valid JSON: ${err instanceof Error ? err.message : "parse error"}`;
  }
}

/**
 * The full-page version editor (plan W6 item 7). It starts from a base version, keeps
 * a draft in this browser on every change (so a reload, a closed tab or a stray key
 * can't lose a half-typed prompt), shows the diff against the base as you type, and
 * asks before leaving with unsaved changes. Saving makes the next immutable version;
 * "Save and eval against live" also starts the eval.
 */
export function VersionEditor({
  agentId,
  agentName,
  base,
  nextNumber,
  providers,
  tools,
  canEval,
  initialModel,
  initialPrompt,
  initialTools,
}: {
  agentId: string;
  agentName: string;
  base: EditorBase;
  nextNumber: number;
  providers: ProvidersResponse | null;
  tools: ToolsResponse | null;
  /** The agent has cases and a live version, so an eval can start. */
  canEval: boolean;
  /** A model to start on instead of the base's (from "Try it" in Settings). */
  initialModel?: string | null;
  /** A suggested change to start from (the first-run checklist's preset versions). */
  initialPrompt?: string | null;
  initialTools?: string[] | null;
}) {
  const router = useRouter();
  const key = draftKey(agentId, base.number);
  const baseFields = useMemo(() => fieldsOf(base), [base]);
  const [fields, setFields] = useState<Fields>(() => ({
    ...fieldsOf(base, initialModel ?? base.model),
    ...(initialPrompt ? { systemPrompt: initialPrompt } : {}),
    ...(initialTools ? { tools: [...initialTools].sort() } : {}),
  }));
  // Bumped when a draft is restored or discarded, so the pickers start over from it.
  const [revision, setRevision] = useState(0);
  const [restored, setRestored] = useState<number | null>(null);
  const [savedAt, setSavedAt] = useState<number | null>(null);
  const [storageOk, setStorageOk] = useState(true);
  const [leaving, setLeaving] = useState<string | null>(null);
  const [showDiff, setShowDiff] = useState(true);
  const idempotency = useRef<string>("");
  const loaded = useRef(false);
  const id = useId();

  const dirty = isDirty(fields, baseFields);
  const problem = schemaProblem(fields);
  const lines = useMemo(() => diffLines(base.systemPrompt, fields.systemPrompt), [base.systemPrompt, fields.systemPrompt]);
  const stats = diffStats(lines);
  const changes = useMemo(() => hunks(lines, 2), [lines]);

  const [state, action, pending] = useActionState(async (prev: VersionState, form: FormData) => {
    const next = await createVersion(prev, form);
    if (next.done) {
      clearDraft(window.localStorage, key);
      loaded.current = false;
      if (next.error) toast.error(next.error);
      else toast.success(`Saved v${next.number}.`);
      router.push(`/app/agents/${agentId}`);
    }
    return next;
  }, { error: null });

  // Restore a draft once, after hydration (localStorage isn't readable on the server).
  useEffect(() => {
    const draft = readDraft(window.localStorage, key);
    if (draft && isDirty(draft, baseFields)) {
      // Restoring a draft is synchronising with external storage, once after hydration.
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setFields(draft);
      setRestored(draft.savedAt);
      setRevision((r) => r + 1);
    }
    loaded.current = true;
  }, [key, baseFields]);

  // Save the draft as it changes (debounced), or clear it when back to the base.
  useEffect(() => {
    if (!loaded.current) return;
    const timer = window.setTimeout(() => {
      if (!dirty) {
        clearDraft(window.localStorage, key);
        setSavedAt(null);
        return;
      }
      const at = Date.now();
      const ok = writeDraft(window.localStorage, key, { ...fields, savedAt: at });
      setStorageOk(ok);
      if (ok) setSavedAt(at);
    }, 400);
    return () => window.clearTimeout(timer);
  }, [fields, dirty, key]);

  // A browser-level "leave site?" prompt for closing the tab or reloading.
  useEffect(() => {
    if (!dirty || pending) return;
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault();
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty, pending]);

  const setModel = useCallback((model: string) => setFields((f) => (f.model === model ? f : { ...f, model })), []);
  const setTools = useCallback((list: string[]) => setFields((f) => ({ ...f, tools: list })), []);

  const leave = (href: string) => {
    if (dirty) setLeaving(href);
    else router.push(href);
  };

  const discard = () => {
    clearDraft(window.localStorage, key);
    setFields(fieldsOf(base));
    setRestored(null);
    setSavedAt(null);
    setRevision((r) => r + 1);
  };

  const submit = (event: React.MouseEvent<HTMLButtonElement>, then: "save" | "eval") => {
    const form = event.currentTarget.form;
    if (!form || pending) return;
    event.preventDefault();
    if (!form.reportValidity()) return;
    idempotency.current ||= newIdempotencyKey();
    const data = new FormData(form);
    data.set("then", then);
    data.set("idempotencyKey", idempotency.current);
    startTransition(() => action(data));
  };

  const lineCount = splitLines(fields.systemPrompt).length;

  return (
    <form className="flex flex-col gap-6" onSubmit={(event) => event.preventDefault()}>
      <input type="hidden" name="agentId" value={agentId} />
      <input type="hidden" name="baseVersionId" value={base.id} />

      {restored ? (
        <div role="status" className="flex flex-wrap items-center justify-between gap-3 rounded-sm border border-accent/40 p-3 text-13">
          <span>
            Restored your unsaved draft from{" "}
            <time dateTime={new Date(restored).toISOString()}>{new Date(restored).toLocaleString()}</time>.
          </span>
          <Button type="button" size="sm" variant="ghost" onClick={discard}>
            Discard draft
          </Button>
        </div>
      ) : null}

      <div className="flex flex-col overflow-hidden rounded-md border border-line-strong bg-surface">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-3 py-2 text-xs text-muted">
          <Label htmlFor={`${id}-prompt`} className="text-xs font-medium text-fg">
            System prompt
          </Label>
          <span className="font-mono">
            {agentName} · v{base.number} → v{nextNumber}
          </span>
        </div>
        <Textarea
          id={`${id}-prompt`}
          name="systemPrompt"
          required
          maxLength={20000}
          rows={18}
          value={fields.systemPrompt}
          onChange={(event) => setFields({ ...fields, systemPrompt: event.target.value })}
          spellCheck={false}
          className="min-h-80 resize-y rounded-none border-0 bg-bg/60 font-mono text-xs leading-relaxed focus-visible:outline-offset-[-2px]"
        />
        <div
          aria-live="polite"
          className="flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-line px-3 py-1.5 font-mono text-2xs text-muted"
        >
          <span>{lineCount} lines</span>
          <span>{fields.systemPrompt.length.toLocaleString()} / 20,000 chars</span>
          <span className={stats.added || stats.removed ? "text-accent" : undefined}>
            +{stats.added} −{stats.removed} vs v{base.number}
          </span>
          <span className="ml-auto">
            {!storageOk
              ? "This browser won't keep a draft"
              : savedAt
                ? `Draft saved ${new Date(savedAt).toLocaleTimeString()}`
                : dirty
                  ? "Unsaved"
                  : "No changes"}
          </span>
        </div>
      </div>

      {changes.length ? (
        <div className="flex flex-col gap-2">
          <button
            type="button"
            aria-expanded={showDiff}
            onClick={() => setShowDiff(!showDiff)}
            className="w-fit text-13 text-muted hover:text-fg focus-visible:outline-2 focus-visible:outline-accent"
          >
            {showDiff ? "Hide" : "Show"} changes against v{base.number}
          </button>
          {showDiff ? <PromptDiff hunks={changes} /> : null}
        </div>
      ) : null}

      <div className="grid gap-6 border-t border-line pt-6 lg:grid-cols-2">
        <div className="flex flex-col gap-6">
          <ModelPicker key={`model-${revision}`} base={fields.model} providers={providers} onChange={setModel} />
          <div className="flex max-w-32 flex-col gap-2">
            <Label htmlFor={`${id}-steps`}>Max steps</Label>
            <Input
              id={`${id}-steps`}
              name="maxSteps"
              type="number"
              min={1}
              max={20}
              required
              value={fields.maxSteps}
              onChange={(event) => setFields({ ...fields, maxSteps: Number(event.target.value) })}
              className="border-line-strong bg-bg/60 font-mono"
            />
          </div>
          <OutputPicker fields={fields} problem={problem} onChange={(next) => setFields({ ...fields, ...next })} />
        </div>
        <ToolPicker key={`tools-${revision}`} base={fields.tools} tools={tools} onChange={setTools} />
      </div>

      <p role="alert" className="text-sm text-danger empty:hidden">
        {state.error && !state.done ? state.error : null}
      </p>
      <div className="sticky bottom-0 -mx-1 flex flex-wrap items-center gap-3 border-t border-line bg-bg/95 px-1 py-3 backdrop-blur">
        <Button
          type="submit"
          variant={canEval ? "secondary" : "primary"}
          disabled={!dirty || pending || Boolean(problem)}
          onClick={(event) => submit(event, "save")}
        >
          <Save />
          {pending ? "Saving…" : `Save as v${nextNumber}`}
        </Button>
        {canEval ? (
          <Button type="submit" variant="primary" disabled={!dirty || pending || Boolean(problem)} onClick={(event) => submit(event, "eval")}>
            <FlaskConical />
            Save and eval against live
          </Button>
        ) : null}
        <Button type="button" variant="ghost" disabled={pending} onClick={() => leave(`/app/agents/${agentId}`)}>
          Cancel
        </Button>
        <span className="text-xs text-dim">
          {!dirty ? "Change something to save a new version." : "Versions are immutable. A new one isn't live until it's promoted."}
        </span>
      </div>

      <Dialog open={leaving !== null} onOpenChange={(open) => !open && setLeaving(null)}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle className="font-normal tracking-tight">Leave without saving?</DialogTitle>
            <DialogDescription>
              Your changes aren&apos;t a version yet.{" "}
              {storageOk ? "The draft stays in this browser, so you can come back to it." : "This browser can't keep the draft."}
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <DialogClose asChild>
              <Button type="button" variant="ghost">
                Keep editing
              </Button>
            </DialogClose>
            <Button
              type="button"
              variant="danger"
              onClick={() => {
                const href = leaving;
                setLeaving(null);
                if (href) router.push(href);
              }}
            >
              Leave
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </form>
  );
}

/** Triage result, free text, or JSON (with an optional JSON Schema the answer must match). */
function OutputPicker({
  fields,
  problem,
  onChange,
}: {
  fields: Fields;
  problem: string | null;
  onChange: (next: Partial<Fields>) => void;
}) {
  const id = useId();
  return (
    <fieldset className="flex flex-col gap-3">
      <legend className="mb-1.5 text-xs font-medium text-muted">Output</legend>
      <input type="hidden" name="outputPreset" value={fields.outputPreset} />
      <div role="radiogroup" aria-label="Output format" className="flex flex-col gap-1.5">
        {(
          [
            ["triage", "Triage result", "A category, priority, runbook and action, as JSON."],
            ["text", "Free text", "Any non-empty answer."],
            ["json", "JSON", "A JSON value, optionally checked against a schema."],
          ] as const
        ).map(([value, label, hint]) => (
          <label key={value} className="flex items-start gap-2 text-sm">
            <input
              type="radio"
              name={`${id}-preset`}
              value={value}
              checked={fields.outputPreset === value}
              onChange={() => onChange({ outputPreset: value })}
              className="mt-1 accent-accent"
            />
            <span>
              {label} <span className="text-xs text-muted">· {hint}</span>
            </span>
          </label>
        ))}
      </div>
      {fields.outputPreset === "json" ? (
        <div className="flex flex-col gap-1.5">
          <Label htmlFor={`${id}-schema`} className="text-xs font-normal text-muted">
            JSON Schema (optional)
          </Label>
          <Textarea
            id={`${id}-schema`}
            name="schema"
            rows={8}
            value={fields.schema}
            spellCheck={false}
            aria-invalid={Boolean(problem)}
            aria-describedby={`${id}-schema-hint`}
            onChange={(event) => onChange({ schema: event.target.value })}
            className={cn("border-line-strong bg-bg/60 font-mono text-xs", problem && "border-fail")}
            placeholder='{"type": "object", "required": ["answer"]}'
          />
          <p id={`${id}-schema-hint`} className={cn("text-xs", problem ? "text-danger" : "text-dim")}>
            {problem ?? "Draft 2020-12. Answers that don't match fail the run with invalid_output."}
          </p>
        </div>
      ) : (
        <input type="hidden" name="schema" value="" />
      )}
    </fieldset>
  );
}
