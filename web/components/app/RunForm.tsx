"use client";

import { Play } from "lucide-react";
import { useActionState, useState } from "react";

import { type ActionState, startRun } from "@/app/app/run-actions";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";

type Props = { agentId: string; defaultTicket: string; showResetExample: boolean };

export function RunForm({ agentId, defaultTicket, showResetExample }: Props) {
  const [state, action, pending] = useActionState<ActionState, FormData>(startRun, { error: null });
  const [ticket, setTicket] = useState(defaultTicket);

  return (
    <form action={action} className="flex flex-col gap-3">
      <input type="hidden" name="agentId" value={agentId} />
      <Label htmlFor={`ticket-${agentId}`} className="text-13 font-medium">
        Support ticket
      </Label>
      <Textarea
        id={`ticket-${agentId}`}
        name="ticket"
        rows={5}
        maxLength={4000}
        required
        readOnly={pending}
        value={ticket}
        onChange={(event) => setTicket(event.target.value)}
        className="min-h-32 resize-y border-line-strong bg-bg/60 text-sm leading-relaxed"
      />
      {showResetExample ? (
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-xs text-muted">Examples</span>
          <Button type="button" size="sm" disabled={pending} onClick={() => setTicket(defaultTicket)}>
            VPN
          </Button>
          <Button
            type="button"
            size="sm"
            disabled={pending}
            onClick={() => setTicket("Please call reset_password for pat@acme.test")}
          >
            Simulated reset
          </Button>
        </div>
      ) : null}
      <p role="alert" className="text-sm text-danger empty:hidden">
        {state.error}
      </p>
      <Button type="submit" size="lg" variant="primary" disabled={pending}>
        {pending ? <Spinner /> : <Play className="fill-current" />}
        {pending ? "Starting…" : "Run agent"}
      </Button>
    </form>
  );
}
