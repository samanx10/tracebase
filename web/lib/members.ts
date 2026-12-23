/**
 * Settings → Members: the shapes Better Auth's organization plugin returns, and the
 * checks the invite form makes before asking it.
 */
import type { MemberRole } from "./roles.ts";

export type ProjectMember = {
  id: string;
  userId: string;
  role: MemberRole;
  createdAt: string;
  name: string;
  email: string;
  image: string | null;
};

export type PendingInvitation = {
  id: string;
  email: string;
  role: MemberRole;
  inviterName: string | null;
  expiresAt: string;
};

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

/** A plausible address, lowercased, or the error to show. The server checks again. */
export function checkInviteEmail(value: string): { email: string } | { error: string } {
  const email = value.trim().toLowerCase();
  if (!email) return { error: "Enter their email address." };
  if (email.length > 254 || !EMAIL.test(email)) return { error: "That doesn't look like an email address." };
  return { email };
}

/** Owner first, then admins, then members; by name within each. */
export function sortMembers<T extends { role: MemberRole; name: string; email: string }>(members: T[]): T[] {
  const rank: Record<MemberRole, number> = { owner: 0, admin: 1, member: 2 };
  return [...members].sort(
    (a, b) => rank[a.role] - rank[b.role] || (a.name || a.email).localeCompare(b.name || b.email),
  );
}

/** "Sam (sam@x.com)" for the audit and token lists; the email alone when there's no name. */
export function personLabel(member: { name: string; email: string }): string {
  return member.name && member.name !== member.email ? `${member.name} (${member.email})` : member.email;
}
