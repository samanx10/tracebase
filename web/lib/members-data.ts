import "server-only";

import { headers } from "next/headers";

import { auth } from "@/lib/auth";
import { type PendingInvitation, type ProjectMember, sortMembers } from "@/lib/members";
import { memberRole } from "@/lib/roles";

export type MembersData = { members: ProjectMember[]; invitations: PendingInvitation[] | null };

/**
 * The project's members, and its pending invitations when `withInvitations` (admins).
 * Better Auth checks the caller belongs to the project. Null when it can't be loaded.
 */
export async function loadMembers(organizationId: string, withInvitations: boolean): Promise<MembersData | null> {
  const requestHeaders = await headers();
  try {
    const [{ members }, invitations] = await Promise.all([
      auth.api.listMembers({ query: { organizationId, limit: 200 }, headers: requestHeaders }),
      withInvitations ? auth.api.listInvitations({ query: { organizationId }, headers: requestHeaders }) : null,
    ]);
    const people: ProjectMember[] = members.map((m) => ({
      id: m.id,
      userId: m.userId,
      role: memberRole(m.role),
      createdAt: new Date(m.createdAt).toISOString(),
      name: m.user.name,
      email: m.user.email,
      image: m.user.image ?? null,
    }));
    const byUser = new Map(people.map((p) => [p.userId, p]));
    const now = Date.now();
    return {
      members: sortMembers(people),
      invitations: invitations
        ? invitations
            .filter((i) => i.status === "pending" && new Date(i.expiresAt).getTime() > now)
            .map((i) => ({
              id: i.id,
              email: i.email,
              role: memberRole(i.role),
              inviterName: byUser.get(i.inviterId)?.name ?? null,
              expiresAt: new Date(i.expiresAt).toISOString(),
            }))
            .sort((a, b) => a.email.localeCompare(b.email))
        : null,
    };
  } catch (err) {
    console.error("couldn't load project members", err);
    return null;
  }
}
