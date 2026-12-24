"use client";

import { Archive, ArchiveRestore, Pencil } from "lucide-react";
import { startTransition, useActionState, useId, useState } from "react";
import { toast } from "sonner";

import { updateAgent } from "@/app/app/agents/actions";
import type { ActionState } from "@/app/app/run-actions";
import { ActionButton } from "@/components/app/ActionButton";
import { ConfirmAction } from "@/components/app/ConfirmAction";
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
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import type { ReleasePolicy } from "@/lib/runs";

/** Rename and archive, in the agent page header. */
export function AgentManage({ agentId, name, archived }: { agentId: string; name: string; archived: boolean }) {
  if (archived) {
    return (
      <ActionButton
        action={updateAgent}
        fields={{ agentId, change: "restore" }}
        label="Restore agent"
        pendingLabel="Restoring…"
        icon={<ArchiveRestore />}
        variant="primary"
        size="md"
      />
    );
  }
  return (
    <div className="flex flex-wrap items-center gap-2">
      <RenameAgent agentId={agentId} name={name} />
      <ConfirmAction
        action={updateAgent}
        fields={{ agentId, change: "archive" }}
        label="Archive"
        icon={<Archive />}
        variant="ghost"
        size="md"
        title={`Archive ${name}?`}
        evidence={
          <>
            <p>
              It leaves the sidebar, the Overview and metrics, and refuses new runs, versions and evals. Runs, evals,
              cases and history stay readable here.
            </p>
            <p>You can restore it from this page at any time.</p>
          </>
        }
        confirmLabel="Archive agent"
        pendingLabel="Archiving…"
        successMessage={`${name} is archived.`}
      />
    </div>
  );
}

function RenameAgent({ agentId, name }: { agentId: string; name: string }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const [state, action, pending] = useActionState(async (prev: ActionState, form: FormData) => {
    const next = await updateAgent(prev, form);
    if (next.done) {
      setOpen(false);
      toast.success("Renamed.");
    }
    return next;
  }, { error: null });
  return (
    <Dialog open={open} onOpenChange={(next) => !pending && setOpen(next)}>
      <DialogTrigger asChild>
        <Button variant="ghost">
          <Pencil />
          Rename
        </Button>
      </DialogTrigger>
      <DialogContent className="sm:max-w-md">
        <form
          className="flex flex-col gap-5"
          onSubmit={(event) => {
            event.preventDefault();
            const data = new FormData(event.currentTarget);
            startTransition(() => action(data));
          }}
        >
          <input type="hidden" name="agentId" value={agentId} />
          <input type="hidden" name="change" value="rename" />
          <DialogHeader>
            <DialogTitle className="font-normal tracking-tight">Rename agent</DialogTitle>
            <DialogDescription>The short name in exports and the API stays the same.</DialogDescription>
          </DialogHeader>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor={`${id}-name`}>Name</Label>
            <Input id={`${id}-name`} name="name" required maxLength={80} defaultValue={name} className="border-line-strong bg-bg/60" />
          </div>
          <p role="alert" className="text-sm text-danger empty:hidden">
            {state.error}
          </p>
          <DialogFooter>
            <DialogClose asChild>
              <Button type="button" variant="ghost">
                Cancel
              </Button>
            </DialogClose>
            <Button type="submit" variant="primary" disabled={pending}>
              {pending ? "Saving…" : "Save name"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

/**
 * How strict the gate is for this agent: trials per case, the tolerance on the score
 * and the allowed rise in cost per run. Changing it makes passing evals stale. Saving needs the right to promote.
 */
export function ReleasePolicyForm({
  agentId,
  policy,
  serverTolerance,
  serverCostLimit,
  deniedReason,
}: {
  agentId: string;
  policy: ReleasePolicy | null | undefined;
  /** The tolerance evals get without a policy (from the latest eval), as a fraction. */
  serverTolerance: number | null;
  /** The same for the cost limit. */
  serverCostLimit: number | null;
  deniedReason: string | null;
}) {
  const id = useId();
  const [state, action, pending] = useActionState(async (prev: ActionState, form: FormData) => {
    const next = await updateAgent(prev, form);
    if (next.done) toast.success("Release policy saved. Run a new eval to promote under it.");
    return next;
  }, { error: null });
  const trials = policy?.trials ?? 3;
  const tolerance = Math.round(((policy?.tolerance ?? serverTolerance ?? 0) * 100 + Number.EPSILON) * 10) / 10;
  // null is "no limit" in a policy; only a missing value falls back to the server's.
  const costLimit = policy?.max_cost_increase === undefined ? (serverCostLimit ?? 0.15) : policy.max_cost_increase;
  return (
    <form
      className="flex flex-wrap items-end gap-4"
      onSubmit={(event) => {
        event.preventDefault();
        const data = new FormData(event.currentTarget);
        startTransition(() => action(data));
      }}
    >
      <input type="hidden" name="agentId" value={agentId} />
      <input type="hidden" name="change" value="policy" />
      <div className="flex flex-col gap-1.5">
        <Label htmlFor={`${id}-trials`} className="text-xs font-normal text-muted">
          Trials per case
        </Label>
        <select
          id={`${id}-trials`}
          name="trials"
          defaultValue={trials}
          disabled={Boolean(deniedReason)}
          className="h-8 w-28 rounded-sm border border-line-strong bg-bg/60 px-2 font-mono text-sm text-fg focus-visible:outline-2 focus-visible:outline-accent"
        >
          {[1, 3, 5].map((n) => (
            <option key={n} value={n}>
              {n}
            </option>
          ))}
        </select>
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor={`${id}-tolerance`} className="text-xs font-normal text-muted">
          Tolerance (score points)
        </Label>
        <Input
          id={`${id}-tolerance`}
          name="tolerance"
          type="number"
          min={0}
          max={50}
          step={0.5}
          defaultValue={tolerance}
          disabled={Boolean(deniedReason)}
          className="w-28 border-line-strong bg-bg/60 font-mono"
        />
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor={`${id}-cost`} className="text-xs font-normal text-muted">
          Cost increase limit (%)
        </Label>
        <Input
          id={`${id}-cost`}
          name="cost"
          type="number"
          min={0}
          max={1000}
          step="any"
          placeholder="No limit"
          defaultValue={costLimit === null ? "" : Number((costLimit * 100).toFixed(2))}
          disabled={Boolean(deniedReason)}
          className="w-32 border-line-strong bg-bg/60 font-mono"
        />
      </div>
      <Button type="submit" size="md" disabled={pending || Boolean(deniedReason)}>
        {pending ? "Saving…" : "Save policy"}
      </Button>
      <p role="alert" className="w-full text-sm text-danger empty:hidden">
        {state.error}
      </p>
      <p className="w-full max-w-2xl text-xs text-dim">
        {deniedReason ??
          "More trials catch flaky regressions at more cost: each eval runs every case this many times on both versions. The candidate may score this many points below live, and cost this much more per run, and still pass. Leave the cost limit empty for none."}
      </p>
    </form>
  );
}
