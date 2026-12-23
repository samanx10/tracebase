"use client";

import { Check } from "lucide-react";
import Link from "next/link";
import { startTransition, useActionState, useId } from "react";
import { toast } from "sonner";

import { saveCase } from "@/app/app/release-actions";
import type { ActionState } from "@/app/app/run-actions";
import { ExpectationEditor } from "@/components/app/ExpectationEditor";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { suggestRows } from "@/lib/expectations";
import type { OutputPreset } from "@/lib/runs";

type SaveCaseProps = {
  agentId: string;
  runId: string;
  preset: OutputPreset;
  /** Triage: the category the agent answered, or null when it gave none. */
  suggested: string | null;
  /** The run's output, to start JSON-path checks from. */
  output?: unknown;
  /** Tools this run called successfully: the ones a case may require. */
  recordedTools: string[];
  /** The agent's tools: the ones a case may forbid. */
  agentTools: string[];
  /** The run used a version that isn't live: only its input can be saved. */
  olderVersion?: boolean;
  defaultName?: string;
};

/**
 * F6. Saves a run as a regression case. The expectation starts from what the agent
 * answered, but the point is to correct it when the agent was wrong: that's how a bad
 * run becomes a test. A run of an older version keeps its input only, since its tool
 * recordings came from a version that isn't live any more.
 */
export function SaveCaseForm({
  agentId,
  runId,
  preset,
  suggested,
  output,
  recordedTools,
  agentTools,
  olderVersion = false,
  defaultName = "",
}: SaveCaseProps) {
  const id = useId();
  const [state, action, pending] = useActionState(async (prev: ActionState, form: FormData) => {
    const next = await saveCase(prev, form);
    if (next.done) toast.success("Saved as a case.");
    return next;
  }, { error: null });
  if (state.done) {
    return (
      <p className="flex flex-wrap items-center gap-2 text-sm text-fg">
        <Check className="size-4 text-pass" />
        Saved. Every eval of this agent now checks this input.
        <Link href={`/app/agents/${agentId}#cases`} className="text-accent underline-offset-4 hover:underline">
          View cases
        </Link>
      </p>
    );
  }
  return (
    <form
      id="save-case"
      className="flex max-w-3xl flex-col gap-5"
      onSubmit={(event) => {
        event.preventDefault();
        const data = new FormData(event.currentTarget);
        startTransition(() => action(data));
      }}
    >
      <input type="hidden" name="agentId" value={agentId} />
      <input type="hidden" name="runId" value={runId} />
      {olderVersion ? (
        <>
          <input type="hidden" name="inputOnly" value="true" />
          <p role="status" className="rounded-sm border border-warn/40 p-3 text-13 text-warn">
            This run used a version that isn&apos;t live. Saving keeps its input only: its tool results came from that
            older version, so evals run tools fresh (or fail on high-risk ones) instead of replaying them.
          </p>
        </>
      ) : null}
      <div className="flex max-w-md flex-col gap-1.5">
        <Label htmlFor={`${id}-name`} className="text-xs font-normal text-muted">
          Name
        </Label>
        <Input
          id={`${id}-name`}
          name="name"
          maxLength={120}
          defaultValue={defaultName}
          placeholder="Taken from the input when left empty"
          className="border-line-strong bg-bg/60"
        />
      </div>
      <ExpectationEditor
        preset={preset}
        suggestedCategory={suggested}
        suggestedRows={preset === "triage" ? undefined : suggestRows(output)}
        requirable={olderVersion ? [] : recordedTools}
        forbiddable={agentTools}
      />
      <div className="flex flex-wrap items-center gap-3">
        <Button type="submit" variant="secondary" disabled={pending}>
          {pending ? "Saving…" : olderVersion ? "Save input as a case" : "Save as case"}
        </Button>
        <p role="alert" className="text-sm text-danger empty:hidden">
          {state.error}
        </p>
      </div>
    </form>
  );
}
