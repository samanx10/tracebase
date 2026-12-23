"use client";

import { useActionState, useId, useState } from "react";

import { leaveProject, type MembersState, renameCurrentProject } from "@/app/app/members-actions";
import { CopyButton } from "@/components/app/CopyButton";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { PROJECT_NAME_MAX } from "@/lib/projects";
import { ADMIN_ONLY, ROLE_LABEL, roleAtLeast, type WorkspaceRole } from "@/lib/roles";

type Props = { id: string; name: string; role: WorkspaceRole; memberCount: number };

/** Settings → Project: its name, its id (what the API and tokens call it), and leaving it. */
export function Project({ id, name, role, memberCount }: Props) {
  const [state, action, pending] = useActionState<MembersState, FormData>(renameCurrentProject, { error: null });
  const [leaveState, leave, leaving] = useActionState<MembersState, FormData>(() => leaveProject(), { error: null });
  const [confirmLeave, setConfirmLeave] = useState(false);
  const nameId = useId();
  const admin = roleAtLeast(role, "admin");

  return (
    <div className="flex max-w-xl flex-col gap-6">
      <form action={action} className="flex flex-col gap-1.5">
        <label htmlFor={nameId} className="text-13 text-muted">
          Name
        </label>
        <div className="flex flex-wrap items-center gap-2">
          <Input
            id={nameId}
            name="name"
            required
            maxLength={PROJECT_NAME_MAX}
            defaultValue={name}
            readOnly={!admin}
            aria-describedby={admin ? undefined : `${nameId}-locked`}
            className="max-w-sm"
          />
          {admin ? (
            <Button type="submit" disabled={pending}>
              {pending ? <Spinner /> : null}
              Rename
            </Button>
          ) : null}
        </div>
        {admin ? null : (
          <p id={`${nameId}-locked`} className="text-xs text-dim">
            {ADMIN_ONLY}
          </p>
        )}
        <p role={state.error ? "alert" : "status"} className={state.error ? "text-sm text-danger" : "text-xs text-muted empty:hidden"}>
          {state.error ?? (state.done ? state.message : null)}
        </p>
      </form>

      <dl className="grid gap-4 sm:grid-cols-2">
        <div className="flex flex-col gap-1">
          <dt className="text-xs text-muted">Project id</dt>
          <dd className="flex flex-wrap items-center gap-2">
            <code className="font-mono text-13 text-fg wrap-anywhere">{id}</code>
            <CopyButton text={id} label="project id" />
          </dd>
        </div>
        <div className="flex flex-col gap-1">
          <dt className="text-xs text-muted">Your role</dt>
          <dd className="text-13 text-fg">
            {ROLE_LABEL[role]} · {memberCount === 1 ? "just you" : `${memberCount} people`}
          </dd>
        </div>
      </dl>

      {role === "owner" ? (
        <p className="text-xs text-dim">
          To leave this project, first make someone else the owner (Members, below).
        </p>
      ) : confirmLeave ? (
        <form action={leave} className="flex flex-wrap items-center justify-between gap-3 rounded-sm border border-line p-3">
          <p className="max-w-md text-xs text-muted">
            Leave {name}? You lose access to its agents, runs and settings until someone invites you again.
          </p>
          <div className="flex items-center gap-2">
            <Button type="button" size="sm" variant="ghost" onClick={() => setConfirmLeave(false)}>
              Stay
            </Button>
            <Button type="submit" size="sm" variant="danger" disabled={leaving}>
              {leaving ? <Spinner /> : null}
              Leave project
            </Button>
          </div>
        </form>
      ) : (
        <Button variant="ghost" size="sm" className="self-start" onClick={() => setConfirmLeave(true)}>
          Leave this project
        </Button>
      )}
      <p role="alert" className="text-sm text-danger empty:hidden">
        {leaveState.error}
      </p>
    </div>
  );
}
