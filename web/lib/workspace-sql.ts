/**
 * SQL over Better Auth's organization tables (organization, member, invitation; the
 * organization plugin creates them in `pnpm auth:migrate`). A Tracebase project is an
 * organization: its id is the `project` claim the API scopes every query by.
 *
 * No path-alias imports: scripts/migrate-workspaces.ts and the tests load this file
 * directly with Node.
 */

export type Queryable = {
  query: <R extends Record<string, unknown> = Record<string, unknown>>(
    text: string,
    values?: unknown[],
  ) => Promise<{ rows: R[]; rowCount: number | null }>;
};

export type WorkspaceRow = { id: string; name: string; slug: string; role: string };

/**
 * The user's workspace: the first of `preferred` they are a member of (the session's
 * active organization, then the one they used last), else their oldest membership.
 */
export async function findWorkspace(
  client: Queryable,
  userId: string,
  preferred: (string | null | undefined)[],
): Promise<WorkspaceRow | null> {
  const ids = preferred.filter((id): id is string => typeof id === "string" && id.length > 0);
  const { rows } = await client.query<WorkspaceRow>(
    `SELECT o.id, o.name, o.slug, m.role
       FROM member m JOIN organization o ON o.id = m."organizationId"
      WHERE m."userId" = $1
      ORDER BY array_position($2::text[], o.id) NULLS LAST, m."createdAt", o.id
      LIMIT 1`,
    [userId, ids],
  );
  return rows[0] ?? null;
}

/** Every workspace the user belongs to, by name. */
export async function listWorkspaces(client: Queryable, userId: string): Promise<WorkspaceRow[]> {
  const { rows } = await client.query<WorkspaceRow>(
    `SELECT o.id, o.name, o.slug, m.role
       FROM member m JOIN organization o ON o.id = m."organizationId"
      WHERE m."userId" = $1
      ORDER BY lower(o.name), o.id`,
    [userId],
  );
  return rows;
}

/**
 * Before organizations, a workspace was two columns on the user row (workspaceId,
 * workspaceName), with its creator as the only person. This turns each such workspace
 * into an organization with the same id (so the API's data needs no change) and its
 * creator as the owner. Idempotent: users whose workspace already exists as an
 * organization are skipped, so it can never add anyone to someone else's project.
 * `userId` limits it to one user (the lazy path at sign-in); null does everyone.
 */
export async function adoptLegacyWorkspaces(client: Queryable, userId: string | null): Promise<number> {
  const { rows } = await client.query<{ id: string }>(
    `WITH legacy AS (
       SELECT u.id AS user_id, u."workspaceId" AS org_id,
              coalesce(nullif(btrim(u."workspaceName"), ''), 'My project') AS name
         FROM "user" u
        WHERE u."workspaceId" IS NOT NULL
          AND u."workspaceId" <> 'demo'
          AND coalesce(u."isAnonymous", false) = false
          AND ($1::text IS NULL OR u.id = $1)
          AND NOT EXISTS (SELECT 1 FROM organization o WHERE o.id = u."workspaceId")
     ),
     orgs AS (
       INSERT INTO organization (id, name, slug, "createdAt")
       SELECT org_id, name,
              left(coalesce(nullif(trim(BOTH '-' FROM lower(regexp_replace(name, '[^a-zA-Z0-9]+', '-', 'g'))), ''), 'project'), 40)
                || '-' || right(org_id, 6),
              now()
         FROM legacy
       ON CONFLICT DO NOTHING
       RETURNING id
     )
     INSERT INTO member (id, "organizationId", "userId", role, "createdAt")
     SELECT 'mem_' || replace(gen_random_uuid()::text, '-', ''), l.org_id, l.user_id, 'owner', now()
       FROM legacy l JOIN orgs o ON o.id = l.org_id
     RETURNING "organizationId" AS id`,
    [userId],
  );
  return rows.length;
}
