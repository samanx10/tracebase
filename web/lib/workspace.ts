// No `import "server-only"`: lib/auth.ts uses this, and the Better Auth CLI loads that
// file outside Next. Pages reach it through lib/session.ts, which is guarded.
import { cache } from "react";

import { db } from "@/lib/db";
import { memberRole, type MemberRole } from "@/lib/roles";
import { adoptLegacyWorkspaces, findWorkspace, listWorkspaces, type WorkspaceRow } from "@/lib/workspace-sql";

export type Workspace = { id: string; name: string; slug: string; role: MemberRole };

function toWorkspace(row: WorkspaceRow): Workspace {
  return { id: row.id, name: row.name, slug: row.slug, role: memberRole(row.role) };
}

/**
 * The workspace a user acts in now: the session's active organization, else the one
 * they used last (user.workspaceId), else their oldest membership. A pre-organization
 * workspace on the user row is adopted on first use. Null: no workspace yet.
 */
export async function resolveWorkspace(
  userId: string,
  activeOrganizationId: string | null | undefined,
  lastWorkspaceId: string | null | undefined,
): Promise<Workspace | null> {
  let row = await findWorkspace(db, userId, [activeOrganizationId, lastWorkspaceId]);
  if (!row && lastWorkspaceId && (await adoptLegacyWorkspaces(db, userId)) > 0) {
    row = await findWorkspace(db, userId, [lastWorkspaceId]);
  }
  return row ? toWorkspace(row) : null;
}

/** Every project the user belongs to (the workspace switcher). Once per request. */
export const userWorkspaces = cache(async (userId: string): Promise<Workspace[]> => {
  return (await listWorkspaces(db, userId)).map(toWorkspace);
});
