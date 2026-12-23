"use client";

import { type ReactNode, useActionState, useId, useState } from "react";

import type { ActionState } from "@/app/app/run-actions";
import { Button } from "@/components/ui/button";
import { newIdempotencyKey } from "@/lib/idempotency";

type Props = {
  action: (prev: ActionState, form: FormData) => Promise<ActionState>;
  fields: Record<string, string>;
  label: string;
  pendingLabel: string;
  icon?: ReactNode;
  variant?: "primary" | "secondary" | "ghost" | "danger";
  size?: "sm" | "md";
  /** When set, the button is disabled and this says why (visible: a disabled button can't take focus). */
  disabledReason?: string | null;
  /** Send an Idempotency-Key, the same for repeats until the action returns. */
  idempotent?: boolean;
};

/** A one-click server action (eval, promote, roll back) with its pending and error states. */
export function ActionButton({
  action,
  fields,
  label,
  pendingLabel,
  icon,
  variant = "secondary",
  size = "sm",
  disabledReason = null,
  idempotent = false,
}: Props) {
  const [key, setKey] = useState(newIdempotencyKey);
  const [state, formAction, pending] = useActionState(async (prev: Awaited<ReturnType<typeof action>>, form: FormData) => {
    const next = await action(prev, form);
    // A finished request frees the key: the next click is a new request.
    setKey(newIdempotencyKey());
    return next;
  }, { error: null });
  const reasonId = useId();
  return (
    <form action={formAction} className="flex flex-wrap items-center justify-end gap-3">
      {Object.entries(fields).map(([name, value]) => (
        <input key={name} type="hidden" name={name} value={value} />
      ))}
      {idempotent ? <input type="hidden" name="idempotencyKey" value={key} /> : null}
      <p role="alert" className="text-xs text-danger empty:hidden">
        {state.error}
      </p>
      {disabledReason ? (
        <p id={reasonId} className="text-xs text-dim">
          {disabledReason}
        </p>
      ) : null}
      <Button
        type="submit"
        variant={variant}
        size={size}
        disabled={pending || Boolean(disabledReason)}
        aria-describedby={disabledReason ? reasonId : undefined}
      >
        {pending ? pendingLabel : label}
        {icon}
      </Button>
    </form>
  );
}
