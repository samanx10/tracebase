"use server";

import { headers } from "next/headers";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { auth } from "@/lib/auth";
import { createProject, orgErrorMessage, rememberProject } from "@/lib/project-ops";
import { checkProjectName } from "@/lib/projects";
import { requireActionUser } from "@/lib/session";

export type InviteState = { error: string | null };

/** Joins the project, makes it the active one, and opens it. */
export async function acceptInvite(_prev: InviteState, form: FormData): Promise<InviteState> {
  const user = await requireActionUser("/onboarding");
  if ("error" in user) return user;
  if (user.isDemo) return { error: "Sign in with your own account to accept an invitation." };
  const invitationId = String(form.get("id") ?? "");
  if (!invitationId) return { error: "Unknown invitation." };
  try {
    const accepted = await auth.api.acceptInvitation({ body: { invitationId }, headers: await headers() });
    if (!accepted) return { error: "Couldn't accept the invitation. Try again." };
    await rememberProject(user.id, accepted.member.organizationId);
  } catch (err) {
    return { error: orgErrorMessage(err, "Couldn't accept the invitation. Try again.") };
  }
  revalidatePath("/app", "layout");
  redirect("/app");
}

export async function declineInvite(_prev: InviteState, form: FormData): Promise<InviteState> {
  const user = await requireActionUser("/onboarding");
  if ("error" in user) return user;
  const invitationId = String(form.get("id") ?? "");
  if (!invitationId) return { error: "Unknown invitation." };
  try {
    await auth.api.rejectInvitation({ body: { invitationId }, headers: await headers() });
  } catch (err) {
    return { error: orgErrorMessage(err, "Couldn't decline the invitation. Try again.") };
  }
  redirect(user.workspaceId ? "/app" : "/onboarding");
}

export type NewProjectState = { error: string | null; value: string };

/** Another project, from the workspace switcher. The caller owns it and lands in it. */
export async function createAnotherProject(_prev: NewProjectState, form: FormData): Promise<NewProjectState> {
  const user = await requireActionUser("/onboarding?step=new");
  if ("error" in user) return { error: user.error, value: "" };
  const raw = String(form.get("name") ?? "");
  if (user.isDemo) return { error: "Demo sessions can't create a project. Sign in with an account.", value: raw };
  const checked = checkProjectName(raw);
  if ("error" in checked) return { error: checked.error, value: raw.trim() };
  const created = await createProject(checked.name);
  if ("error" in created) return { error: created.error, value: checked.name };
  revalidatePath("/app", "layout");
  redirect("/onboarding?step=sample");
}
