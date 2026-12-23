"use client";

import { type ReactNode, startTransition, useActionState, useId, useState } from "react";
import { toast } from "sonner";

import type { ActionState } from "@/app/app/run-actions";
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
import { newIdempotencyKey } from "@/lib/idempotency";

type Props = {
  action: (prev: ActionState, form: FormData) => Promise<ActionState>;
  fields: Record<string, string>;
  /** The button that opens the confirmation. */
  label: string;
  icon?: ReactNode;
  variant?: "primary" | "secondary" | "ghost" | "danger";
  size?: "sm" | "md" | "lg";
  title: string;
  /** What the person is about to do and the evidence for it: shown before they confirm. */
  evidence: ReactNode;
  confirmLabel: string;
  pendingLabel: string;
  /** Shown as a toast when the action succeeds without leaving the page. */
  successMessage?: string;
  disabledReason?: string | null;
  /** A fresh Idempotency-Key per opening, for actions that create something. */
  idempotent?: boolean;
};

/**
 * A consequential action (promote, roll back, rerun without cache, archive) behind a
 * dialog that states what will happen and why it's safe. Escape or Cancel closes it
 * without doing anything.
 */
export function ConfirmAction({
  action,
  fields,
  label,
  icon,
  variant = "secondary",
  size = "sm",
  title,
  evidence,
  confirmLabel,
  pendingLabel,
  successMessage,
  disabledReason = null,
  idempotent = false,
}: Props) {
  const [open, setOpen] = useState(false);
  const [key, setKey] = useState("");
  const reasonId = useId();
  const [state, run, pending] = useActionState(async (prev: ActionState, form: FormData) => {
    const next = await action(prev, form);
    if (next.done && !next.error) {
      setOpen(false);
      if (successMessage) toast.success(successMessage);
    }
    return next;
  }, { error: null });

  return (
    <div className="flex flex-col items-end gap-1">
      <Dialog
        open={open}
        onOpenChange={(next) => {
          if (pending) return;
          if (next) setKey(newIdempotencyKey());
          setOpen(next);
        }}
      >
        <DialogTrigger asChild>
          <Button
            variant={variant}
            size={size}
            disabled={Boolean(disabledReason)}
            aria-describedby={disabledReason ? reasonId : undefined}
          >
            {label}
            {icon}
          </Button>
        </DialogTrigger>
        <DialogContent className="sm:max-w-md">
          <form
            className="flex flex-col gap-5"
            onSubmit={(event) => {
              event.preventDefault();
              const data = new FormData(event.currentTarget);
              startTransition(() => run(data));
            }}
          >
            {Object.entries(fields).map(([name, value]) => (
              <input key={name} type="hidden" name={name} value={value} />
            ))}
            {idempotent ? <input type="hidden" name="idempotencyKey" value={key} /> : null}
            <DialogHeader>
              <DialogTitle className="font-normal tracking-tight">{title}</DialogTitle>
              <DialogDescription asChild>
                <div className="flex flex-col gap-2 text-sm text-muted">{evidence}</div>
              </DialogDescription>
            </DialogHeader>
            <p role="alert" className="text-sm text-danger empty:hidden">
              {state.error}
            </p>
            <DialogFooter>
              <DialogClose asChild>
                <Button type="button" variant="ghost" disabled={pending}>
                  Cancel
                </Button>
              </DialogClose>
              <Button type="submit" variant={variant === "danger" ? "danger" : "primary"} disabled={pending}>
                {pending ? pendingLabel : confirmLabel}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
      {disabledReason ? (
        <p id={reasonId} className="max-w-64 text-right text-xs text-dim">
          {disabledReason}
        </p>
      ) : null}
    </div>
  );
}
