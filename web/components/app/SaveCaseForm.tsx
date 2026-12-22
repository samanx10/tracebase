"use client";

import { Check } from "lucide-react";
import { startTransition, useActionState } from "react";

import { saveCase } from "@/app/app/release-actions";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { toolLabel } from "@/lib/conduit";
import { CATEGORIES, type Category } from "@/lib/release";

/**
 * F6. The expected category defaults to what the agent answered, but the point is
 * to correct it when the agent was wrong: that's how a bad run becomes a test.
 */
type SaveCaseProps = {
  agentId: string;
  runId: string;
  suggested: Category | null;
  recordedTools: string[];
};

export function SaveCaseForm({ agentId, runId, suggested, recordedTools }: SaveCaseProps) {
  const [state, action, pending] = useActionState(saveCase, { error: null });
  if (state.done) {
    return (
      <p className="flex items-center gap-2 text-sm text-fg">
        <Check className="size-4 text-pass" />
        Saved. Every eval of this agent now checks this ticket.
      </p>
    );
  }
  return (
    <form
      className="flex flex-wrap items-end gap-3"
      onSubmit={(event) => {
        event.preventDefault();
        const data = new FormData(event.currentTarget);
        startTransition(() => action(data));
      }}
    >
      <input type="hidden" name="agentId" value={agentId} />
      <input type="hidden" name="runId" value={runId} />
      <div className="flex flex-col gap-1.5">
        <Label htmlFor={`category-${runId}`} className="text-xs font-normal text-muted">
          Correct category
        </Label>
        <Select name="category" defaultValue={suggested ?? "other"}>
          <SelectTrigger id={`category-${runId}`} className="w-44 border-line-strong font-mono text-sm">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {CATEGORIES.map((c) => (
              <SelectItem key={c} value={c} className="font-mono">
                {c}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
      {recordedTools.length > 0 && (
        <fieldset className="flex flex-col gap-1.5">
          <legend className="mb-1.5 text-xs text-muted">Require successful calls</legend>
          {recordedTools.map((name) => (
            <label key={name} className="flex min-h-9 items-center gap-2 font-mono text-xs">
              <input type="checkbox" name="required" value={name} />
              {toolLabel(name)}
            </label>
          ))}
        </fieldset>
      )}
      <div className="flex flex-col gap-1.5">
        <Label htmlFor={`forbidden-${runId}`} className="text-xs font-normal text-muted">
          Forbidden tools (comma-separated)
        </Label>
        <Input id={`forbidden-${runId}`} name="forbidden" placeholder="reset_password" className="font-mono" />
      </div>
      <Button type="submit" variant="secondary" disabled={pending}>
        {pending ? "Saving…" : "Save as case"}
      </Button>
      <p role="alert" className="w-full text-sm text-danger empty:hidden">
        {state.error}
      </p>
    </form>
  );
}
