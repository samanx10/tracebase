"use client";

import { useActionState } from "react";

import { type ActionState, startRun } from "@/app/app/run-actions";

export function RunForm({ agentId, defaultTicket }: { agentId: string; defaultTicket: string }) {
  const [state, action, pending] = useActionState<ActionState, FormData>(startRun, { error: null });
  return (
    <form action={action} className="flex flex-col gap-3">
      <input type="hidden" name="agentId" value={agentId} />
      <label htmlFor={`ticket-${agentId}`} className="text-sm font-medium text-fg">
        Ticket
      </label>
      <textarea
        id={`ticket-${agentId}`}
        name="ticket"
        rows={3}
        maxLength={4000}
        required
        defaultValue={defaultTicket}
        className="rounded-sm border border-line bg-surface px-3 py-2 text-sm text-fg placeholder:text-muted focus-visible:border-accent"
      />
      <div className="flex items-center gap-4">
        <button
          type="submit"
          disabled={pending}
          className="inline-flex h-10 items-center rounded-sm bg-accent px-4 text-sm font-medium text-on-accent transition-colors duration-150 hover:bg-fg disabled:cursor-wait disabled:opacity-70"
        >
          {pending ? "Starting…" : "Run"}
        </button>
        <p role="alert" className="text-sm text-danger empty:hidden">
          {state.error}
        </p>
      </div>
    </form>
  );
}
