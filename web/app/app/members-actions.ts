"use server";

import { headers } from "next/headers";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { auth } from "@/lib/auth";
import { checkInviteEmail } from "@/lib/members";
import { orgErrorMessage, rememberProject, renameProject, switchProject } from "@/lib/project-ops";
import { checkProjectName } from "@/lib/projects";
import { assignableRoles, type MemberRole, MEMBER_ROLES, roleAtLeast } from "@/lib/roles";
import { type CurrentUser, requireActionUser } from "@/lib/session";

/**
 * Members and the project itself (Settings → Members, Project; the workspace switcher).
 * Better Auth enforces who may do what in an organization (owner, admin, member);
 * these actions check the same rules first so the message is plain, and always name
 * the caller's own project explicitly.
 */

export type MembersState = { error: string | null; done?: boolean; message?: string };

type Caller = CurrentUser & { workspaceId: string };

async function adminCaller(): Promise<Caller | { error: string }> {
  const caller = await requireActionUser("/app/settings");
  if ("error" in caller) return caller;
  if (caller.isDemo || !caller.workspaceId) return { error: "Demo sessions can't manage members. Sign in to use your own project." };
  if (!roleAtLeast(caller.workspaceRole, "admin")) return { error: "Only project admins can manage members." };
  return caller as Caller;
}

const isRole = (value: string): value is MemberRole => (MEMBER_ROLES as string[]).includes(value);

function done(message: string): MembersState {
  revalidatePath("/app/settings");
  return { error: null, done: true, message };
}

export async function inviteMember(_prev: MembersState, form: FormData): Promise<MembersState> {
  const caller = await adminCaller();
  if ("error" in caller) return caller;
  const email = checkInviteEmail(String(form.get("email") ?? ""));
  if ("error" in email) return { error: email.error };
  const role = String(form.get("role") ?? "member");
  if (!isRole(role) || role === "owner" || !assignableRoles(caller.workspaceRole).includes(role)) {
    return { error: "Invite people as a member or an admin. Ownership is transferred, not invited." };
  }
  if (email.email === caller.email?.toLowerCase()) return { error: "That's you." };
  try {
    await auth.api.createInvitation({
      body: { email: email.email, role, organizationId: caller.workspaceId },
      headers: await headers(),
    });
  } catch (err) {
    return { error: orgErrorMessage(err, "Couldn't send the invitation. Try again.") };
  }
  return done(`Invitation sent to ${email.email}. It expires in 7 days.`);
}

export async function resendInvitation(_prev: MembersState, form: FormData): Promise<MembersState> {
  const caller = await adminCaller();
  if ("error" in caller) return caller;
  const email = checkInviteEmail(String(form.get("email") ?? ""));
  const role = String(form.get("role") ?? "");
  if ("error" in email || !isRole(role) || role === "owner") return { error: "Unknown invitation." };
  try {
    await auth.api.createInvitation({
      body: { email: email.email, role, organizationId: caller.workspaceId, resend: true },
      headers: await headers(),
    });
  } catch (err) {
    return { error: orgErrorMessage(err, "Couldn't resend the invitation. Try again.") };
  }
  return done(`Sent again to ${email.email}.`);
}

export async function cancelInvitation(_prev: MembersState, form: FormData): Promise<MembersState> {
  const caller = await adminCaller();
  if ("error" in caller) return caller;
  const invitationId = String(form.get("id") ?? "");
  if (!invitationId) return { error: "Unknown invitation." };
  try {
    await auth.api.cancelInvitation({ body: { invitationId }, headers: await headers() });
  } catch (err) {
    return { error: orgErrorMessage(err, "Couldn't cancel the invitation. Try again.") };
  }
  return done("Invitation cancelled. Its link no longer works.");
}

export async function changeMemberRole(_prev: MembersState, form: FormData): Promise<MembersState> {
  const caller = await adminCaller();
  if ("error" in caller) return caller;
  const memberId = String(form.get("memberId") ?? "");
  const role = String(form.get("role") ?? "");
  if (!memberId || !isRole(role) || role === "owner") return { error: "Choose member or admin." };
  try {
    await auth.api.updateMemberRole({
      body: { memberId, role, organizationId: caller.workspaceId },
      headers: await headers(),
    });
  } catch (err) {
    return { error: orgErrorMessage(err, "Couldn't change the role. Try again.") };
  }
  return done(role === "admin" ? "Now an admin." : "Now a member.");
}

export async function removeMember(_prev: MembersState, form: FormData): Promise<MembersState> {
  const caller = await adminCaller();
  if ("error" in caller) return caller;
  const memberId = String(form.get("memberId") ?? "");
  if (!memberId) return { error: "Unknown member." };
  try {
    const removed = await auth.api.removeMember({
      body: { memberIdOrEmail: memberId, organizationId: caller.workspaceId },
      headers: await headers(),
    });
    // Their next session shouldn't try to start in a project they've left.
    if (removed?.member) await forgetProject(removed.member.userId, caller.workspaceId);
  } catch (err) {
    return { error: orgErrorMessage(err, "Couldn't remove them. Try again.") };
  }
  return done("Removed. Their access ends with their current token, within 15 minutes.");
}

/**
 * The owner hands the project to another member: they become owner, the caller admin.
 * In that order, so the project always has an owner, even if the second step fails.
 */
export async function transferOwnership(_prev: MembersState, form: FormData): Promise<MembersState> {
  const caller = await adminCaller();
  if ("error" in caller) return caller;
  if (caller.workspaceRole !== "owner") return { error: "Only the owner can transfer ownership." };
  const memberId = String(form.get("memberId") ?? "");
  if (!memberId) return { error: "Choose who becomes the owner." };
  const requestHeaders = await headers();
  try {
    const { members } = await auth.api.listMembers({
      query: { organizationId: caller.workspaceId, limit: 200 },
      headers: requestHeaders,
    });
    const self = members.find((m) => m.userId === caller.id);
    if (!self) return { error: "You're not a member of this project any more." };
    if (!members.some((m) => m.id === memberId)) return { error: "That person is no longer a member of this project." };
    if (self.id === memberId) return { error: "You're already the owner." };
    await auth.api.updateMemberRole({
      body: { memberId, role: "owner", organizationId: caller.workspaceId },
      headers: requestHeaders,
    });
    await auth.api.updateMemberRole({
      body: { memberId: self.id, role: "admin", organizationId: caller.workspaceId },
      headers: requestHeaders,
    });
  } catch (err) {
    return { error: orgErrorMessage(err, "Couldn't transfer ownership. Try again.") };
  }
  return done("Ownership transferred. You're an admin now.");
}

export async function leaveProject(): Promise<MembersState> {
  const caller = await requireActionUser("/app/settings");
  if ("error" in caller) return caller;
  if (caller.isDemo || !caller.workspaceId) return { error: "There's no project to leave." };
  try {
    await auth.api.leaveOrganization({ body: { organizationId: caller.workspaceId }, headers: await headers() });
    await forgetProject(caller.id, caller.workspaceId);
  } catch (err) {
    return { error: orgErrorMessage(err, "Couldn't leave the project. Try again.") };
  }
  revalidatePath("/app", "layout");
  redirect("/app");
}

export async function renameCurrentProject(_prev: MembersState, form: FormData): Promise<MembersState> {
  const caller = await adminCaller();
  if ("error" in caller) return caller;
  const checked = checkProjectName(String(form.get("name") ?? ""));
  if ("error" in checked) return { error: checked.error };
  const error = await renameProject(caller.workspaceId, checked.name);
  if (error) return { error };
  revalidatePath("/app", "layout");
  return { error: null, done: true, message: "Renamed." };
}

/** The workspace switcher. */
export async function switchWorkspace(form: FormData): Promise<void> {
  const caller = await requireActionUser("/app");
  if ("error" in caller || caller.isDemo) redirect("/app");
  const organizationId = String(form.get("organizationId") ?? "");
  if (organizationId && organizationId !== caller.workspaceId) {
    const error = await switchProject(organizationId);
    if (error) console.error("workspace switch refused:", error);
  }
  revalidatePath("/app", "layout");
  redirect("/app");
}

async function forgetProject(userId: string, organizationId: string): Promise<void> {
  const ctx = await auth.$context;
  const user = await ctx.internalAdapter.findUserById(userId);
  if ((user as { workspaceId?: string | null } | null)?.workspaceId === organizationId) {
    await rememberProject(userId, null);
  }
}
