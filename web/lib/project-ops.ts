import "server-only";

import { randomBytes } from "node:crypto";

import { APIError } from "better-auth/api";
import { headers } from "next/headers";

import { auth } from "@/lib/auth";
import { product } from "@/lib/product";
import { projectSlug } from "@/lib/projects";

/**
 * Project (organization) changes made on the caller's behalf through Better Auth, which
 * checks membership and permissions itself. Not server actions: callers check the input
 * and the session first.
 */

const noun = product.workspaceNoun;

/**
 * A new organization owned by the caller, made active for this session and remembered
 * on the user row (user.workspaceId), so their next session starts there too. The id is
 * Better Auth's, server-generated: a client can never pick its own project claim.
 */
export async function createProject(name: string): Promise<{ id: string } | { error: string }> {
  const requestHeaders = await headers();
  try {
    const session = await auth.api.getSession({ headers: requestHeaders });
    if (!session) return { error: "Sign in again to continue." };
    const org = await auth.api.createOrganization({
      body: { name, slug: projectSlug(name, randomBytes(3).toString("hex")) },
      headers: requestHeaders,
    });
    if (!org) return { error: `Couldn't create the ${noun}. Try again.` };
    await rememberProject(session.user.id, org.id);
    return { id: org.id };
  } catch (err) {
    return { error: orgErrorMessage(err, `Couldn't create the ${noun}. Try again.`) };
  }
}

export async function renameProject(organizationId: string, name: string): Promise<string | null> {
  try {
    await auth.api.updateOrganization({ body: { organizationId, data: { name } }, headers: await headers() });
    return null;
  } catch (err) {
    return orgErrorMessage(err, `Couldn't rename the ${noun}. Try again.`);
  }
}

/** Makes `organizationId` the caller's active project (Better Auth checks membership). */
export async function switchProject(organizationId: string): Promise<string | null> {
  const requestHeaders = await headers();
  try {
    const session = await auth.api.getSession({ headers: requestHeaders });
    if (!session) return "Sign in again to continue.";
    const org = await auth.api.setActiveOrganization({ body: { organizationId }, headers: requestHeaders });
    if (!org) return `Couldn't switch ${noun}s. Try again.`;
    await rememberProject(session.user.id, organizationId);
    return null;
  } catch (err) {
    return orgErrorMessage(err, `Couldn't switch ${noun}s. Try again.`);
  }
}

/** Where the user's next session starts. */
export async function rememberProject(userId: string, organizationId: string | null): Promise<void> {
  const ctx = await auth.$context;
  await ctx.internalAdapter.updateUser(userId, { workspaceId: organizationId });
}

/** Better Auth's refusal as plain copy. Anything that isn't an APIError is rethrown. */
export function orgErrorMessage(err: unknown, fallback: string): string {
  if (!(err instanceof APIError)) throw err;
  const code = typeof err.body?.code === "string" ? err.body.code : "";
  const known = ORG_ERRORS[code];
  if (known) return known;
  if (err.status === "FORBIDDEN") return `You don't have permission to do that in this ${noun}.`;
  console.error("organization request refused", code || err.message);
  return fallback;
}

const ORG_ERRORS: Record<string, string> = {
  USER_IS_ALREADY_A_MEMBER_OF_THIS_ORGANIZATION: `They're already a member of this ${noun}.`,
  USER_IS_ALREADY_INVITED_TO_THIS_ORGANIZATION: "They already have a pending invitation. Resend it from the list.",
  INVITATION_LIMIT_REACHED: "This project has too many pending invitations. Cancel some first.",
  ORGANIZATION_MEMBERSHIP_LIMIT_REACHED: `This ${noun} has reached its member limit.`,
  YOU_ARE_NOT_ALLOWED_TO_INVITE_USERS_TO_THIS_ORGANIZATION: `Only ${noun} admins can invite people.`,
  YOU_ARE_NOT_ALLOWED_TO_UPDATE_THIS_MEMBER: "You can't change this person's role.",
  YOU_ARE_NOT_ALLOWED_TO_DELETE_THIS_MEMBER: "You can't remove this person.",
  YOU_CANNOT_LEAVE_THE_ORGANIZATION_AS_THE_ONLY_OWNER: `Make someone else the owner before you leave the ${noun}.`,
  YOU_CANNOT_LEAVE_THE_ORGANIZATION_WITHOUT_AN_OWNER: `A ${noun} needs an owner. Make someone else the owner first.`,
  YOU_ARE_NOT_ALLOWED_TO_UPDATE_THIS_ORGANIZATION: `Only ${noun} admins can rename it.`,
  YOU_ARE_NOT_A_MEMBER_OF_THIS_ORGANIZATION: `You're not a member of that ${noun}.`,
  ORGANIZATION_NOT_FOUND: `That ${noun} no longer exists.`,
  INVITATION_NOT_FOUND: "This invitation doesn't exist, was cancelled, or has already been used.",
  YOU_ARE_NOT_THE_RECIPIENT_OF_THE_INVITATION: "This invitation was sent to a different email address.",
  EMAIL_VERIFICATION_REQUIRED_BEFORE_ACCEPTING_OR_REJECTING_INVITATION: "Confirm your email address first, then open the invitation again.",
  MEMBER_NOT_FOUND: `That person is no longer a member of this ${noun}.`,
  YOU_ARE_NOT_ALLOWED_TO_CANCEL_THIS_INVITATION: "You can't cancel this invitation.",
  YOU_ARE_NOT_ALLOWED_TO_CREATE_A_NEW_ORGANIZATION: `Demo sessions can't create a ${noun}. Sign in with an account.`,
  YOU_ARE_NOT_ALLOWED_TO_INVITE_USER_WITH_THIS_ROLE: "Only the owner can invite someone as owner.",
  EMAIL_VERIFICATION_REQUIRED_FOR_INVITATION: "Confirm your email address first, then try again.",
  USER_IS_NOT_A_MEMBER_OF_THE_ORGANIZATION: `You're not a member of that ${noun}.`,
  YOU_ARE_NOT_ALLOWED_TO_ACCESS_THIS_ORGANIZATION: `You're not a member of that ${noun}.`,
  INVITER_IS_NO_LONGER_A_MEMBER_OF_THE_ORGANIZATION: "Whoever invited you has left the project, so the invitation no longer works. Ask an admin for a new one.",
};
