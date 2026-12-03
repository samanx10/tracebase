"use client";

import { Play } from "lucide-react";
import { useActionState } from "react";

import { type ActionState, startRun } from "@/app/app/run-actions";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";

export function RunForm({ agentId, defaultTicket }: { agentId: string; defaultTicket: string }) {
  const [state, action, pending] = useActionState<ActionState, FormData>(startRun, { error: null });
  return (
    <form action={action} className="flex flex-col gap-3">
      <input type="hidden" name="agentId" value={agentId} />
      <Label htmlFor={`ticket-${agentId}`} className="text-xs font-normal text-muted">
        Support ticket
      </Label>
      <Textarea
        id={`ticket-${agentId}`}
        name="ticket"
        rows={3}
        maxLength={4000}
        required
        defaultValue={defaultTicket}
        className="min-h-24 resize-y border-line-strong bg-bg/60 text-sm leading-relaxed"
      />
      <div className="flex items-center justify-between gap-4">
        <p role="alert" className="text-sm text-danger empty:hidden">
          {state.error}
        </p>
        <span className="hidden text-xs text-dim sm:block">Runs on the live version. Every step is recorded.</span>
        <Button type="submit" variant="primary" disabled={pending}>
          <Play className="fill-current" />
          {pending ? "Starting…" : "Run agent"}
        </Button>
      </div>
    </form>
  );
}
