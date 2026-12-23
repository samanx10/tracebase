"use client";

import { ArrowUpRight, Pencil, Trash2 } from "lucide-react";
import Link from "next/link";
import { startTransition, useActionState, useId, useState } from "react";
import { toast } from "sonner";

import { removeCase, updateCase } from "@/app/app/release-actions";
import type { ActionState } from "@/app/app/run-actions";
import { ConfirmAction } from "@/components/app/ConfirmAction";
import { ExpectationEditor } from "@/components/app/ExpectationEditor";
import { Tag } from "@/components/app/StatusBadge";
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
import { describe } from "@/lib/expectations";
import type { EvalCase } from "@/lib/release";
import { inputText, type OutputPreset } from "@/lib/runs";

const SOURCE: Record<string, string> = { seed: "Starter", import: "Imported", manual: "Added", run: "From a run" };

type Props = {
  agentId: string;
  cases: EvalCase[];
  preset: OutputPreset;
  agentTools: string[];
  /** Archived agents and demo read-only states: no edits. */
  readOnly?: boolean;
};

export function CaseList({ agentId, cases, preset, agentTools, readOnly = false }: Props) {
  return (
    <ul className="@container divide-y divide-line rounded-md border border-line-strong">
      {cases.map((c) => (
        <li key={c.id} className="grid items-start gap-3 p-4 text-13 wrap-anywhere @xl:grid-cols-[2fr_1.4fr_auto]">
          <details className="min-w-0">
            <summary className="cursor-pointer text-fg">{c.name}</summary>
            <pre className="mt-2 max-h-48 overflow-auto font-sans whitespace-pre-wrap text-muted">{inputText(c.input)}</pre>
          </details>
          <ul className="flex flex-col gap-0.5 font-mono text-xs text-muted">
            {describe(c.expected).map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
          <div className="flex flex-wrap items-center justify-end gap-2">
            {c.source_run_id ? (
              <Link
                href={`/app/runs/${c.source_run_id}`}
                className="flex items-center gap-1 font-mono text-xs text-muted hover:text-fg"
              >
                {c.source_run_id} <ArrowUpRight className="size-3" />
              </Link>
            ) : (
              <Tag>{SOURCE[c.source ?? "seed"] ?? "Case"}</Tag>
            )}
            {c.source === "run" && c.has_recordings === false ? <Tag>Input only</Tag> : null}
            {c.updated_at ? <Tag>Edited</Tag> : null}
            {readOnly ? null : (
              <>
                <EditCase agentId={agentId} item={c} preset={preset} agentTools={agentTools} />
                <ConfirmAction
                  action={removeCase}
                  fields={{ agentId, caseId: c.id }}
                  label="Remove"
                  icon={<Trash2 />}
                  variant="ghost"
                  title={`Remove "${c.name}"?`}
                  evidence={
                    <p>
                      Future evals stop checking it. Finished evals keep their evidence, but a passing eval that included
                      it needs a new eval before it can promote.
                    </p>
                  }
                  confirmLabel="Remove case"
                  pendingLabel="Removing…"
                  successMessage="Case removed."
                />
              </>
            )}
          </div>
        </li>
      ))}
    </ul>
  );
}

function EditCase({
  agentId,
  item,
  preset,
  agentTools,
}: {
  agentId: string;
  item: EvalCase;
  preset: OutputPreset;
  agentTools: string[];
}) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const [state, action, pending] = useActionState(async (prev: ActionState, form: FormData) => {
    const next = await updateCase(prev, form);
    if (next.done) {
      setOpen(false);
      toast.success("Case saved. Passing evals that included it need a new eval.");
    }
    return next;
  }, { error: null });
  return (
    <Dialog open={open} onOpenChange={(next) => !pending && setOpen(next)}>
      <DialogTrigger asChild>
        <Button size="sm" variant="ghost">
          <Pencil />
          Edit
        </Button>
      </DialogTrigger>
      <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-2xl">
        <form
          className="flex flex-col gap-5"
          onSubmit={(event) => {
            event.preventDefault();
            const data = new FormData(event.currentTarget);
            startTransition(() => action(data));
          }}
        >
          <input type="hidden" name="agentId" value={agentId} />
          <input type="hidden" name="caseId" value={item.id} />
          <DialogHeader>
            <DialogTitle className="font-normal tracking-tight">Edit case</DialogTitle>
            <DialogDescription>
              Changing what a case expects makes passing evals that included it stale: they need a new eval before
              promotion.
            </DialogDescription>
          </DialogHeader>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor={`${id}-name`}>Name</Label>
            <Input id={`${id}-name`} name="name" required maxLength={120} defaultValue={item.name} className="border-line-strong bg-bg/60" />
          </div>
          <ExpectationEditor
            preset={item.expected.checks ? "json" : preset}
            initial={item.expected}
            requirable={item.has_recordings === false ? [] : agentTools}
            forbiddable={agentTools}
          />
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
              {pending ? "Saving…" : "Save case"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
