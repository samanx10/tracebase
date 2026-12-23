"use client";

import { useActionState } from "react";

import { acceptInvite, declineInvite, type InviteState } from "@/app/onboarding/invite-actions";

export function InviteChoice({ id }: { id: string }) {
  const [acceptState, accept, accepting] = useActionState<InviteState, FormData>(acceptInvite, { error: null });
  const [declineState, decline, declining] = useActionState<InviteState, FormData>(declineInvite, { error: null });
  const busy = accepting || declining;
  return (
    <div className="flex flex-col gap-3">
      <form action={accept}>
        <input type="hidden" name="id" value={id} />
        <button
          type="submit"
          disabled={busy}
          className="inline-flex h-11 w-full items-center justify-center rounded-sm bg-accent px-4 text-sm font-medium text-on-accent transition-colors duration-150 hover:bg-fg focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent disabled:cursor-wait disabled:opacity-70"
        >
          {accepting ? "Joining…" : "Accept and open the project"}
        </button>
      </form>
      <form action={decline} className="flex justify-center">
        <input type="hidden" name="id" value={id} />
        <button
          type="submit"
          disabled={busy}
          className="inline-flex min-h-11 items-center rounded-sm px-3 text-sm text-muted underline-offset-4 hover:text-fg hover:underline disabled:opacity-60"
        >
          {declining ? "Declining…" : "Decline"}
        </button>
      </form>
      <p role="alert" className="text-sm text-danger empty:hidden">
        {acceptState.error ?? declineState.error}
      </p>
    </div>
  );
}
