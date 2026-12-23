"use client";

import { Pencil, RotateCcw, Square } from "lucide-react";
import { useActionState, useId, useState } from "react";

import { cancelRun, type ControlState, rerunRun } from "@/app/app/run-control-actions";
import { Button } from "@/components/ui/button";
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
import { Label } from "@/components/ui/label";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";
import { cancelPrompt, editableInput, MAX_INPUT_TEXT, runControls, showsStopping } from "@/lib/run-control";
import type { RunStatus } from "@/lib/runs";

type Props = {
  runId: string;
  status: RunStatus;
  /** The run's stored input, shown in "Edit and run". */
  input: unknown;
  /** Eval trial runs are controlled from their eval page. */
  isEvalRun: boolean;
  /** Whether the run's version is the agent's live one ("Run on live" otherwise). */
  versionIsLive: boolean;
  /** Set once a cancel was asked for and the worker hasn't stopped yet. */
  cancelRequested?: boolean;
};

const IDLE: ControlState = { error: null };

/**
 * Stop a run, run it again, or edit its input and run that (TUX-11). Placed on the run
 * page; renders nothing for eval trial runs.
 */
export function RunControls({ runId, status, input, isEvalRun, versionIsLive, cancelRequested = false }: Props) {
  const controls = runControls(status, { isEvalRun, versionIsLive });
  if (!controls.cancel && !controls.rerun) return null;
  return (
    <div className="flex flex-col items-end gap-2">
      {controls.cancel ? <CancelRun runId={runId} status={status} cancelRequested={cancelRequested} /> : null}
      {controls.rerun ? <Rerun runId={runId} input={input} offerLive={controls.rerunLive} /> : null}
    </div>
  );
}

function CancelRun({ runId, status, cancelRequested }: { runId: string; status: RunStatus; cancelRequested: boolean }) {
  const [state, action, pending] = useActionState(cancelRun, IDLE);
  const [confirming, setConfirming] = useState(false);
  const promptId = useId();
  const stopping = showsStopping(status, cancelRequested, state);

  if (stopping) {
    return (
      <p role="status" className="flex items-center gap-1.5 text-13 text-muted">
        <Spinner className="size-3.5" /> Stopping after the current step…
      </p>
    );
  }
  return (
    <form action={action} className="flex flex-wrap items-center justify-end gap-2">
      <input type="hidden" name="runId" value={runId} />
      {confirming ? (
        <>
          <p id={promptId} className="text-13 text-fg">
            {cancelPrompt(status)}
          </p>
          <Button type="submit" variant="danger" size="sm" disabled={pending} aria-describedby={promptId} autoFocus>
            {pending ? <Spinner /> : <Square />}
            {status === "queued" ? "Cancel run" : "Stop run"}
          </Button>
          <Button type="button" variant="ghost" size="sm" disabled={pending} onClick={() => setConfirming(false)}>
            Keep it running
          </Button>
        </>
      ) : (
        <Button type="button" size="sm" onClick={() => setConfirming(true)}>
          <Square />
          Cancel run
        </Button>
      )}
      <p role="alert" className="w-full text-right text-xs text-danger empty:hidden">
        {state.error}
      </p>
    </form>
  );
}

function Rerun({ runId, input, offerLive }: { runId: string; input: unknown; offerLive: boolean }) {
  const [state, action, pending] = useActionState(rerunRun, IDLE);
  return (
    <div className="flex flex-wrap items-center justify-end gap-2">
      <form action={action} className="contents">
        <input type="hidden" name="runId" value={runId} />
        <Button type="submit" size="sm" name="version" value="same" disabled={pending}>
          {pending ? <Spinner /> : <RotateCcw />}
          Run again
        </Button>
        {offerLive ? (
          <Button type="submit" size="sm" variant="ghost" name="version" value="live" disabled={pending}>
            Run on the live version
          </Button>
        ) : null}
      </form>
      <EditAndRun runId={runId} input={input} offerLive={offerLive} />
      <p role="alert" className="w-full text-right text-xs text-danger empty:hidden">
        {state.error}
      </p>
    </div>
  );
}

function EditAndRun({ runId, input, offerLive }: { runId: string; input: unknown; offerLive: boolean }) {
  const [open, setOpen] = useState(false);
  const [state, action, pending] = useActionState(rerunRun, IDLE);
  const { text, kind } = editableInput(input);
  const fieldId = useId();
  const hintId = useId();
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button type="button" size="sm" variant="ghost">
          <Pencil />
          Edit and run
        </Button>
      </DialogTrigger>
      <DialogContent className="border-line-strong bg-surface sm:max-w-xl">
        <form action={action} className="flex flex-col gap-4">
          <input type="hidden" name="runId" value={runId} />
          <input type="hidden" name="kind" value={kind} />
          <DialogHeader>
            <DialogTitle className="font-normal tracking-tight">Edit and run</DialogTitle>
            <DialogDescription>
              Starts a new run with this input. The original run and its trace stay as they are.
            </DialogDescription>
          </DialogHeader>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor={fieldId}>{kind === "json" ? "Input (JSON object)" : "Input"}</Label>
            <Textarea
              id={fieldId}
              name="input"
              defaultValue={text}
              rows={8}
              required
              maxLength={kind === "text" ? MAX_INPUT_TEXT : undefined}
              spellCheck={kind === "text"}
              aria-describedby={hintId}
              className={kind === "json" ? "font-mono text-xs" : undefined}
            />
            <p id={hintId} className="text-xs text-dim">
              {kind === "json" ? "A JSON object, up to 16 KB." : `Up to ${MAX_INPUT_TEXT.toLocaleString("en-US")} characters.`}
            </p>
          </div>
          {offerLive ? (
            <fieldset className="flex flex-col gap-1.5">
              <legend className="mb-1 text-xs font-medium text-muted">Version</legend>
              <label className="flex items-center gap-2 text-13">
                <input type="radio" name="version" value="same" defaultChecked className="accent-fg" />
                This run&apos;s version
              </label>
              <label className="flex items-center gap-2 text-13">
                <input type="radio" name="version" value="live" className="accent-fg" />
                The live version
              </label>
            </fieldset>
          ) : (
            <input type="hidden" name="version" value="same" />
          )}
          <p role="alert" className="text-sm text-danger empty:hidden">
            {state.error}
          </p>
          <DialogFooter>
            <DialogClose asChild>
              <Button type="button" variant="ghost" disabled={pending}>
                Cancel
              </Button>
            </DialogClose>
            <Button type="submit" variant="primary" disabled={pending}>
              {pending ? <Spinner /> : null}
              Run
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
