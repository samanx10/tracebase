"use client";

import { useActionState, useState } from "react";

import { reviewRequest } from "@/app/app/run-actions";
import { Button } from "@/components/ui/button";

export function ReviewControls({ run, request }: { run: string; request: string }) {
  const [state, action, pending] = useActionState(reviewRequest, { error: null });
  const [confirming, setConfirming] = useState(false);

  return (
    <form action={action} className="mt-4 flex flex-wrap items-center gap-2">
      <input type="hidden" name="run" value={run} />
      <input type="hidden" name="request" value={request} />
      {confirming ? (
        <>
          <p className="w-full text-sm">Stop the entire run? This cannot be undone.</p>
          <Button variant="danger" disabled={pending} name="decision" value="cancelled">Confirm cancellation</Button>
          <Button type="button" disabled={pending} onClick={() => setConfirming(false)}>Go back</Button>
        </>
      ) : (
        <>
          <Button variant="primary" disabled={pending} name="decision" value="approved">Approve and resume</Button>
          <Button disabled={pending} name="decision" value="denied">Deny and resume</Button>
          <Button type="button" variant="ghost" disabled={pending} onClick={() => setConfirming(true)}>Cancel run</Button>
        </>
      )}
      {pending && <span role="status" className="text-sm text-muted">Saving decision…</span>}
      {state.error && <p role="alert" className="w-full text-sm text-danger">{state.error}</p>}
    </form>
  );
}
