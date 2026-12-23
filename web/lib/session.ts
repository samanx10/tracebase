import "server-only";

import { headers } from "next/headers";
import { redirect } from "next/navigation";
import { cache } from "react";

import { settleSession } from "@/lib/action-session";
import { auth } from "@/lib/auth";
import { type WorkspaceRole, workspaceRoleOf } from "@/lib/roles";
import { resolveWorkspace } from "@/lib/workspace";

/**
 * Data access layer for the session. Every protected page and server action goes
 * through here; the proxy's cookie check is only an optimistic early redirect.
 */

export type CurrentUser = {
  id: string;
  name: string;
  email: string | null;
  image: string | null;
  role: "user" | "demo" | "admin";
  /** Role in the current workspace: the same value the API reads from the token. */
  workspaceRole: WorkspaceRole;
  isDemo: boolean;
  /** The project (organization) the user acts in, the API's `project` claim. */
  workspaceId: string | null;
  workspaceName: string | null;
};

/** Once per request, however many server components ask. */
export const getCurrentUser = cache(async (): Promise<CurrentUser | null> => {
  const session = await auth.api.getSession({ headers: await headers() });
  if (!session) return null;

  const { user } = session;
  const isDemo = Boolean(user.isAnonymous) || user.role === "demo";
  // Demo identities have a sandbox, not a project: the API isolates them by subject.
  const workspace = isDemo
    ? null
    : await resolveWorkspace(user.id, session.session.activeOrganizationId, user.workspaceId);
  return {
    id: user.id,
    name: user.name,
    // Demo users carry a placeholder email; never show it.
    email: isDemo ? null : user.email,
    image: user.image ?? null,
    role: toRole(user.role),
    workspaceRole: workspaceRoleOf({ role: user.role, isAnonymous: isDemo, membershipRole: workspace?.role }),
    isDemo,
    workspaceId: isDemo ? (user.workspaceId ?? null) : (workspace?.id ?? null),
    workspaceName: isDemo ? (user.workspaceName ?? null) : (workspace?.name ?? null),
  };
});

/** Redirects to /login (preserving where the user was going) when signed out. */
export async function requireUser(next: string): Promise<CurrentUser> {
  const user = await getCurrentUser();
  if (!user) {
    redirect(`/login?next=${encodeURIComponent(next)}`);
  }
  return user;
}

/**
 * For server actions: like requireUser, but an unreachable session store returns
 * `{ error }` for the form to show rather than throwing to the app error page.
 */
export async function requireActionUser(next: string): Promise<CurrentUser | { error: string }> {
  const session = await settleSession(getCurrentUser);
  if (session.status === "signed_out") redirect(`/login?next=${encodeURIComponent(next)}`);
  if (session.status === "unavailable") return { error: session.error };
  return session.user;
}

function toRole(value: unknown): CurrentUser["role"] {
  return value === "demo" || value === "admin" ? value : "user";
}
