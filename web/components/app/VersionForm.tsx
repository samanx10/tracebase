"use client";

import { Plus } from "lucide-react";
import { startTransition, useActionState, useState } from "react";

import type { ActionState } from "@/app/app/run-actions";
import { createVersion } from "@/app/app/release-actions";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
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
import { Textarea } from "@/components/ui/textarea";

type Base = { number: number; systemPrompt: string; model: string; tools: string[]; maxSteps: number };

const AVAILABLE_TOOLS = ["search_runbooks", "reset_password"];

/** F7. Starts from the live version; saving creates the next immutable version. */
export function NewVersionDialog({ agentId, base, nextNumber }: { agentId: string; base: Base; nextNumber: number }) {
  const [open, setOpen] = useState(false);
  // Close on success from the action itself, not from an effect watching its result.
  const [state, action, pending] = useActionState(async (prev: ActionState, form: FormData) => {
    const next = await createVersion(prev, form);
    if (next.done) setOpen(false);
    return next;
  }, { error: null });

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button variant="primary">
          <Plus />
          New version
        </Button>
      </DialogTrigger>
      <DialogContent className="max-h-[90dvh] overflow-y-auto border-line-strong bg-surface sm:max-w-2xl">
        <form
          className="flex flex-col gap-5"
          onSubmit={(event) => {
            event.preventDefault();
            const data = new FormData(event.currentTarget);
            startTransition(() => action(data));
          }}
        >
          <DialogHeader>
            <DialogTitle className="font-normal tracking-tight">New version from v{base.number}</DialogTitle>
            <DialogDescription>
              Versions are immutable. This one won&apos;t serve traffic until it passes an eval against the live
              version and you promote it.
            </DialogDescription>
          </DialogHeader>
          <input type="hidden" name="agentId" value={agentId} />
          <div className="flex flex-col gap-2">
            <Label htmlFor="systemPrompt">System prompt</Label>
            <Textarea
              id="systemPrompt"
              name="systemPrompt"
              rows={12}
              required
              maxLength={20000}
              defaultValue={base.systemPrompt}
              className="max-h-[45vh] border-line-strong bg-bg/60 font-mono text-xs leading-relaxed"
            />
          </div>
          <div className="grid gap-4 sm:grid-cols-[1fr_8rem_auto]">
            <div className="flex flex-col gap-2">
              <Label htmlFor="model">Model</Label>
              <Input
                id="model"
                name="model"
                required
                pattern="^(fake|gemini)-[a-z0-9.\-]+$"
                defaultValue={base.model}
                className="border-line-strong bg-bg/60 font-mono"
              />
            </div>
            <div className="flex flex-col gap-2">
              <Label htmlFor="maxSteps">Max steps</Label>
              <Input
                id="maxSteps"
                name="maxSteps"
                type="number"
                min={1}
                max={20}
                required
                defaultValue={base.maxSteps}
                className="border-line-strong bg-bg/60 font-mono"
              />
            </div>
            <fieldset className="flex flex-col gap-2">
              <legend className="mb-1.5 text-xs font-medium text-muted">Tools</legend>
              {AVAILABLE_TOOLS.map((tool) => (
                <Label key={tool} className="flex h-9 items-center gap-2 font-mono font-normal">
                  <Checkbox name="tools" value={tool} defaultChecked={base.tools.includes(tool)} />
                  {tool}
                </Label>
              ))}
            </fieldset>
          </div>
          <p className="text-xs text-muted">
            <code>reset_password</code> simulates a reset for an @acme.test user. Each request pauses for review.
          </p>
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
              {pending ? "Saving…" : `Save as v${nextNumber}`}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
