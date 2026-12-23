"use client";

import { useActionState } from "react";

import { saveReleaseAccess, type SettingsState } from "@/app/app/settings-actions";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { ADMIN_ONLY, type ReleaseAccess as Access } from "@/lib/roles";

/** Who may promote and roll back in this project: admins always, members when allowed here. */
export function ReleaseAccess({ access, readOnly }: { access: Access; readOnly: boolean }) {
  const [state, action, pending] = useActionState<SettingsState, FormData>(saveReleaseAccess, { error: null });
  const locked = readOnly || !access.can_change;

  return (
    <form action={action} className="flex max-w-xl flex-col gap-4">
      <label className="flex items-start gap-3 rounded-sm border border-line bg-surface p-3 has-[:disabled]:cursor-not-allowed">
        <input
          type="checkbox"
          name="members_may_promote"
          defaultChecked={access.members_may_promote}
          disabled={locked}
          aria-describedby="release-access-hint"
          className="mt-0.5 accent-[var(--color-accent)]"
        />
        <span>
          <span className="block text-sm text-fg">Members may promote and roll back</span>
          <span id="release-access-hint" className="block text-xs text-muted">
            Admins and the owner always can. Promoting still needs a passing eval; rolling back never does.
          </span>
        </span>
      </label>
      {locked ? (
        <p className="text-xs text-dim">{readOnly ? "Demo sessions can't change this." : ADMIN_ONLY}</p>
      ) : (
        <div className="flex flex-wrap items-center gap-3">
          <Button type="submit" disabled={pending}>
            {pending ? <Spinner /> : null}
            Save
          </Button>
          <p role="alert" className="text-sm text-danger empty:hidden">
            {state.error}
          </p>
          <p role="status" className="text-xs text-muted empty:hidden">
            {state.done ? state.message : null}
          </p>
        </div>
      )}
    </form>
  );
}
