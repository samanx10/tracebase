"use client";

import { UserPlus } from "lucide-react";
import { useActionState, useEffect, useId, useState } from "react";
import { toast } from "sonner";

import {
  cancelInvitation,
  changeMemberRole,
  inviteMember,
  type MembersState,
  removeMember,
  resendInvitation,
  transferOwnership,
} from "@/app/app/members-actions";
import { Tag } from "@/components/app/StatusBadge";
import { Avatar, AvatarFallback, AvatarImage } from "@/components/ui/avatar";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { formatTimestamp } from "@/lib/format";
import type { PendingInvitation, ProjectMember } from "@/lib/members";
import { assignableRoles, canManageMember, type MemberRole, ROLE_LABEL, type WorkspaceRole } from "@/lib/roles";

const ROLE_HINT: Record<MemberRole, string> = {
  owner: "Everything, including ownership. One per project.",
  admin: "Members, workspace keys, the spend cap, Conduit, API tokens and release access.",
  member: "Run, build agents and versions, add cases, start evals, and keep a personal key.",
};

const selectClass =
  "h-7 rounded-sm border border-line-strong bg-bg/60 px-2 text-13 text-fg focus-visible:outline-2 focus-visible:outline-accent disabled:opacity-50";

type Props = {
  members: ProjectMember[];
  /** Null for members, who don't see invitations. */
  invitations: PendingInvitation[] | null;
  me: { userId: string; role: WorkspaceRole };
};

/** Settings → Members: who is in this project, their roles, and invitations. */
export function Members({ members, invitations, me }: Props) {
  const canInvite = assignableRoles(me.role).length > 0;
  return (
    <div className="flex flex-col gap-6">
      <ul aria-label="Members" className="divide-y divide-line rounded-md border border-line-strong">
        {members.map((member) => (
          <MemberRow key={member.id} member={member} me={me} />
        ))}
      </ul>

      {invitations && invitations.length > 0 ? (
        <section aria-labelledby="pending-invites" className="flex flex-col gap-2">
          <h3 id="pending-invites" className="text-13 font-medium text-fg">
            Pending invitations
          </h3>
          <ul className="divide-y divide-line rounded-md border border-line">
            {invitations.map((invitation) => (
              <InvitationRow key={invitation.id} invitation={invitation} />
            ))}
          </ul>
        </section>
      ) : null}

      {canInvite ? (
        <InviteForm roles={assignableRoles(me.role).filter((r) => r !== "owner")} />
      ) : (
        <p className="text-xs text-dim">Admins invite people and change roles. Ask one if someone needs access.</p>
      )}
    </div>
  );
}

function useToastOnDone(state: MembersState) {
  useEffect(() => {
    if (state.done && state.message) toast.success(state.message);
  }, [state]);
}

function MemberRow({ member, me }: { member: ProjectMember; me: Props["me"] }) {
  const isSelf = member.userId === me.userId;
  const manageable = canManageMember(me.role, member.role, isSelf);
  const [confirm, setConfirm] = useState<"remove" | "owner" | null>(null);
  const [role, setRole] = useState<MemberRole>(member.role);
  const [roleState, roleAction, rolePending] = useActionState(changeMemberRole, { error: null });
  const [removeState, removeAction, removePending] = useActionState(removeMember, { error: null });
  const [ownerState, ownerAction, ownerPending] = useActionState(transferOwnership, { error: null });
  useToastOnDone(roleState);
  useToastOnDone(removeState);
  useToastOnDone(ownerState);
  const roleId = useId();
  const initials = (member.name || member.email)
    .split(/\s+/)
    .map((part) => part[0])
    .join("")
    .slice(0, 2)
    .toUpperCase();
  const error = roleState.error ?? removeState.error ?? ownerState.error;

  return (
    <li className="flex flex-col gap-3 p-4 text-13">
      <div className="flex flex-wrap items-center gap-3">
        <Avatar className="size-8 rounded-lg">
          {member.image ? <AvatarImage src={member.image} alt="" /> : null}
          <AvatarFallback className="rounded-lg bg-raised font-mono text-2xs text-fg">{initials || "?"}</AvatarFallback>
        </Avatar>
        <div className="min-w-0 flex-1">
          <p className="flex flex-wrap items-center gap-2">
            <span className="truncate text-fg">{member.name || member.email}</span>
            {isSelf ? <Tag>You</Tag> : null}
          </p>
          <p className="truncate text-xs text-muted">
            {member.email} · joined <time dateTime={member.createdAt}>{formatTimestamp(member.createdAt)}</time>
          </p>
        </div>
        {manageable && member.role !== "owner" ? (
          <form action={roleAction} className="flex items-center gap-2">
            <input type="hidden" name="memberId" value={member.id} />
            <label htmlFor={roleId} className="sr-only">
              Role for {member.name || member.email}
            </label>
            <select
              id={roleId}
              name="role"
              value={role}
              disabled={rolePending}
              onChange={(event) => setRole(event.target.value as MemberRole)}
              className={selectClass}
            >
              <option value="member">{ROLE_LABEL.member}</option>
              <option value="admin">{ROLE_LABEL.admin}</option>
            </select>
            {role !== member.role ? (
              <Button type="submit" size="sm" disabled={rolePending}>
                {rolePending ? <Spinner /> : null}
                Save role
              </Button>
            ) : null}
          </form>
        ) : (
          <span className="text-muted">{ROLE_LABEL[member.role]}</span>
        )}
        {manageable && !confirm ? (
          <div className="flex items-center gap-1">
            {me.role === "owner" && member.role !== "owner" ? (
              <Button size="sm" variant="ghost" onClick={() => setConfirm("owner")}>
                Make owner
              </Button>
            ) : null}
            {member.role !== "owner" ? (
              <Button size="sm" variant="ghost" onClick={() => setConfirm("remove")}>
                Remove
              </Button>
            ) : null}
          </div>
        ) : null}
      </div>

      {confirm === "remove" ? (
        <form action={removeAction} className="flex flex-wrap items-center justify-between gap-3 rounded-sm border border-line p-3">
          <input type="hidden" name="memberId" value={member.id} />
          <p className="max-w-md text-xs text-muted">
            Remove {member.name || member.email}? They lose access to this project within 15 minutes. Their runs, versions
            and cases stay.
          </p>
          <div className="flex items-center gap-2">
            <Button type="button" size="sm" variant="ghost" onClick={() => setConfirm(null)}>
              Keep them
            </Button>
            <Button type="submit" size="sm" variant="danger" disabled={removePending}>
              {removePending ? <Spinner /> : null}
              Remove
            </Button>
          </div>
        </form>
      ) : null}
      {confirm === "owner" ? (
        <form action={ownerAction} className="flex flex-wrap items-center justify-between gap-3 rounded-sm border border-line p-3">
          <input type="hidden" name="memberId" value={member.id} />
          <p className="max-w-md text-xs text-muted">
            Make {member.name || member.email} the owner? You become an admin, and only they can make you owner again.
          </p>
          <div className="flex items-center gap-2">
            <Button type="button" size="sm" variant="ghost" onClick={() => setConfirm(null)}>
              Cancel
            </Button>
            <Button type="submit" size="sm" variant="danger" disabled={ownerPending}>
              {ownerPending ? <Spinner /> : null}
              Transfer ownership
            </Button>
          </div>
        </form>
      ) : null}
      <p role="alert" className="text-xs text-danger empty:hidden">
        {error}
      </p>
    </li>
  );
}

function InvitationRow({ invitation }: { invitation: PendingInvitation }) {
  const [resendState, resend, resending] = useActionState(resendInvitation, { error: null });
  const [cancelState, cancel, cancelling] = useActionState(cancelInvitation, { error: null });
  useToastOnDone(resendState);
  useToastOnDone(cancelState);
  return (
    <li className="flex flex-col gap-2 p-3 text-13">
      <div className="flex flex-wrap items-center gap-3">
        <div className="min-w-0 flex-1">
          <p className="truncate text-fg">{invitation.email}</p>
          <p className="text-xs text-muted">
            {ROLE_LABEL[invitation.role]}
            {invitation.inviterName ? ` · invited by ${invitation.inviterName}` : null} · expires{" "}
            <time dateTime={invitation.expiresAt}>{formatTimestamp(invitation.expiresAt)}</time>
          </p>
        </div>
        <form action={resend}>
          <input type="hidden" name="email" value={invitation.email} />
          <input type="hidden" name="role" value={invitation.role} />
          <Button type="submit" size="sm" variant="ghost" disabled={resending}>
            {resending ? <Spinner /> : null}
            Resend
          </Button>
        </form>
        <form action={cancel}>
          <input type="hidden" name="id" value={invitation.id} />
          <Button type="submit" size="sm" variant="ghost" disabled={cancelling}>
            {cancelling ? <Spinner /> : null}
            Cancel
          </Button>
        </form>
      </div>
      <p role="alert" className="text-xs text-danger empty:hidden">
        {resendState.error ?? cancelState.error}
      </p>
    </li>
  );
}

function InviteForm({ roles }: { roles: MemberRole[] }) {
  const [email, setEmail] = useState("");
  const [state, action, pending] = useActionState(async (prev: MembersState, form: FormData) => {
    const next = await inviteMember(prev, form);
    if (next.done) setEmail("");
    return next;
  }, { error: null });
  const [role, setRole] = useState<MemberRole>("member");
  const emailId = useId();
  const roleId = useId();
  return (
    <form action={action} className="flex max-w-xl flex-col gap-3">
      <h3 className="text-13 font-medium text-fg">Invite someone</h3>
      <div className="flex flex-wrap items-end gap-2">
        <div className="flex min-w-56 flex-1 flex-col gap-1.5">
          <label htmlFor={emailId} className="text-xs text-muted">
            Email
          </label>
          <Input
            id={emailId}
            name="email"
            type="email"
            required
            autoComplete="off"
            placeholder="priya@example.com"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
          />
        </div>
        <div className="flex flex-col gap-1.5">
          <label htmlFor={roleId} className="text-xs text-muted">
            Role
          </label>
          <select
            id={roleId}
            name="role"
            value={role}
            onChange={(event) => setRole(event.target.value as MemberRole)}
            className="h-8 rounded-sm border border-line-strong bg-bg/60 px-2 text-sm text-fg focus-visible:outline-2 focus-visible:outline-accent"
          >
            {roles.map((r) => (
              <option key={r} value={r}>
                {ROLE_LABEL[r]}
              </option>
            ))}
          </select>
        </div>
        <Button type="submit" variant="primary" disabled={pending}>
          {pending ? <Spinner /> : <UserPlus aria-hidden="true" />}
          Send invite
        </Button>
      </div>
      <p className="text-xs text-dim">{ROLE_HINT[role]} The link in the email works for 7 days.</p>
      <p role={state.error ? "alert" : "status"} className={state.error ? "text-sm text-danger" : "text-xs text-muted empty:hidden"}>
        {state.error ?? (state.done ? state.message : null)}
      </p>
    </form>
  );
}
