"use client";

import { Play, Square } from "lucide-react";
import { useActionState, useId, useState } from "react";

import { cancelEval, type ControlState, resumeEval } from "@/app/app/run-control-actions";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import type { EvalStatus } from "@/lib/release";
import { evalControls } from "@/lib/run-control";

const IDLE: ControlState = { error: null };

type Props = {
  evalId: string;
  status: EvalStatus;
  /** Set once a cancel was asked for and the worker hasn't stopped yet. */
  cancelRequested?: boolean;
};

/**
 * Cancel an eval that is queued or running, or resume one that stopped with an error
 * or was cancelled (TPR-09, TPR-10). Scored trials are kept either way.
 */
export function EvalControls({ evalId, status, cancelRequested = false }: Props) {
  const controls = evalControls(status);
  if (controls.cancel) return <CancelEval evalId={evalId} cancelRequested={cancelRequested} />;
  if (controls.resume) return <ResumeEval evalId={evalId} status={status} />;
  return null;
}

function CancelEval({ evalId, cancelRequested }: { evalId: string; cancelRequested: boolean }) {
  const [state, action, pending] = useActionState(cancelEval, IDLE);
  const [confirming, setConfirming] = useState(false);
  const promptId = useId();
  if (cancelRequested || (state.done && state.message?.startsWith("Stopping"))) {
    return (
      <p role="status" className="flex items-center gap-1.5 text-13 text-muted">
        <Spinner className="size-3.5" /> Stopping: trials in progress finish their current step first…
      </p>
    );
  }
  return (
    <form action={action} className="flex flex-wrap items-center justify-end gap-2">
      <input type="hidden" name="evalId" value={evalId} />
      {confirming ? (
        <>
          <p id={promptId} className="text-13 text-fg">
            Stop this eval? Trials already scored are kept, and you can resume it later.
          </p>
          <Button type="submit" variant="danger" size="sm" disabled={pending} aria-describedby={promptId} autoFocus>
            {pending ? <Spinner /> : <Square />}
            Stop eval
          </Button>
          <Button type="button" variant="ghost" size="sm" disabled={pending} onClick={() => setConfirming(false)}>
            Keep it running
          </Button>
        </>
      ) : (
        <Button type="button" size="sm" onClick={() => setConfirming(true)}>
          <Square />
          Cancel eval
        </Button>
      )}
      <p role="alert" className="w-full text-right text-xs text-danger empty:hidden">
        {state.error}
      </p>
    </form>
  );
}

function ResumeEval({ evalId, status }: { evalId: string; status: EvalStatus }) {
  const [state, action, pending] = useActionState(resumeEval, IDLE);
  const hintId = useId();
  return (
    <form action={action} className="flex flex-wrap items-center justify-end gap-2">
      <input type="hidden" name="evalId" value={evalId} />
      <p id={hintId} className="text-xs text-dim">
        {status === "cancelled" ? "Cancelled." : "Stopped early."} Resuming reuses every scored trial.
      </p>
      <Button type="submit" size="sm" disabled={pending || state.done} aria-describedby={hintId}>
        {pending ? <Spinner /> : <Play />}
        Resume eval
      </Button>
      <p
        role={state.error ? "alert" : "status"}
        className={state.error ? "w-full text-right text-xs text-danger" : "w-full text-right text-xs text-muted empty:hidden"}
      >
        {state.error ?? (state.done ? state.message : null)}
      </p>
    </form>
  );
}
