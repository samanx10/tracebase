"use server";

import { redirect } from "next/navigation";

import { product } from "@/lib/product";
import { createProject, renameProject } from "@/lib/project-ops";
import { checkProjectName } from "@/lib/projects";
import { requireUser } from "@/lib/session";

export type NameFormState = { error: string | null; value: string };

/**
 * Step 1 of onboarding. Without a workspace this creates one (a Better Auth
 * organization with the caller as its owner); with one, it renames it.
 */
export async function nameWorkspace(
  _prev: NameFormState,
  formData: FormData,
): Promise<NameFormState> {
  const user = await requireUser("/onboarding");
  const raw = String(formData.get("name") ?? "");
  const checked = checkProjectName(raw, product.workspaceNoun);
  if ("error" in checked) return { error: checked.error, value: raw.trim() };
  // Demo sessions live in their sandbox and never own a project.
  if (user.isDemo) redirect("/app");

  if (user.workspaceId) {
    const error = await renameProject(user.workspaceId, checked.name);
    if (error) return { error, value: checked.name };
  } else {
    const created = await createProject(checked.name);
    if ("error" in created) return { error: created.error, value: checked.name };
  }
  redirect("/onboarding?step=sample");
}

export async function skipOnboarding() {
  const user = await requireUser("/onboarding");
  if (!user.workspaceId && !user.isDemo) {
    const created = await createProject(`My ${product.workspaceNoun}`);
    if ("error" in created) redirect("/onboarding?error=create");
  }
  redirect("/app");
}
