/**
 * Workspace roles, the same four the API knows (api/app/auth.py): demo < member <
 * admin < owner. Members run, build and evaluate; admins and the owner manage
 * workspace model keys, the spend cap, the Conduit connection and who may promote.
 */

export type WorkspaceRole = "demo" | "member" | "admin" | "owner";

const RANK: Record<WorkspaceRole, number> = { demo: 0, member: 1, admin: 2, owner: 3 };

export const ROLE_LABEL: Record<WorkspaceRole, string> = {
  demo: "Demo",
  member: "Member",
  admin: "Admin",
  owner: "Owner",
};

export function isWorkspaceRole(value: unknown): value is WorkspaceRole {
  return typeof value === "string" && Object.hasOwn(RANK, value);
}

export function roleAtLeast(role: WorkspaceRole, minimum: WorkspaceRole): boolean {
  return RANK[role] >= RANK[minimum];
}

/** Roles a person can hold in a project (Better Auth organization members). */
export type MemberRole = Exclude<WorkspaceRole, "demo">;

export const MEMBER_ROLES: MemberRole[] = ["member", "admin", "owner"];

/**
 * A membership's role as one of ours. Better Auth stores roles as a comma-separated
 * list; the highest one counts. Anything unknown is the least privilege, `member`.
 */
export function memberRole(value: string | null | undefined): MemberRole {
  const roles = (value ?? "").split(",").map((r) => r.trim());
  if (roles.includes("owner")) return "owner";
  if (roles.includes("admin")) return "admin";
  return "member";
}

type RoleSource = {
  role?: string | null;
  isAnonymous?: boolean | null;
  /** The member row's role in the active workspace, if the user has one. */
  membershipRole?: string | null;
};

/**
 * The role a user holds in their current workspace, which becomes the JWT `role`
 * claim: their membership's role there. Demo identities are always `demo`; someone
 * with no workspace yet is a `member` of nothing (the API refuses them a project).
 */
export function workspaceRoleOf(user: RoleSource): WorkspaceRole {
  if (user.isAnonymous || user.role === "demo") return "demo";
  return user.membershipRole ? memberRole(user.membershipRole) : "member";
}

/** Which roles `actor` may give someone, in the order a picker lists them. */
export function assignableRoles(actor: WorkspaceRole): MemberRole[] {
  if (actor === "owner") return ["member", "admin", "owner"];
  if (actor === "admin") return ["member", "admin"];
  return [];
}

/**
 * Whether `actor` may change or remove a member holding `target`. Admins manage
 * members and other admins; only the owner touches the owner. Nobody manages
 * themselves here (leaving and transferring ownership are separate actions).
 */
export function canManageMember(actor: WorkspaceRole, target: MemberRole, isSelf: boolean): boolean {
  if (isSelf || !roleAtLeast(actor, "admin")) return false;
  return target !== "owner" || actor === "owner";
}

/** Shown beside controls a member can see but not use. */
export const ADMIN_ONLY = "Only workspace admins can change this.";

/** GET /settings/release-access: who may move the live pointer in this project. */
export type ReleaseAccess = {
  members_may_promote: boolean;
  role: WorkspaceRole;
  can_promote: boolean;
  promote_denied_reason: string | null;
  can_change: boolean;
};
