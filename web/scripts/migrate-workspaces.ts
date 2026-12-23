/**
 * Turns pre-organization workspaces (user.workspaceId) into Better Auth organizations
 * with the same id, owned by their creator. Runs after `auth migrate` in
 * `pnpm auth:migrate`; safe to run any number of times. Sign-in also adopts a user's
 * old workspace on first use, so this only makes the switch happen up front.
 *
 *   node --experimental-strip-types scripts/migrate-workspaces.ts
 */
import pg from "pg";

import { adoptLegacyWorkspaces } from "../lib/workspace-sql.ts";

const url = process.env.DATABASE_URL;
if (!url) {
  console.error("DATABASE_URL is not set.");
  process.exit(1);
}

const pool = new pg.Pool({ connectionString: url, max: 1 });
try {
  const adopted = await adoptLegacyWorkspaces(pool, null);
  console.log(adopted ? `workspaces: adopted ${adopted} as organizations` : "workspaces: nothing to adopt");
} finally {
  await pool.end();
}
