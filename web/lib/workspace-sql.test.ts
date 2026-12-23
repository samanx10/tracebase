/**
 * The organization SQL against a real Postgres, in a throwaway database with the
 * columns Better Auth's tables have (the full schema comes from `pnpm auth:migrate`).
 * Skipped when no Postgres is reachable (WEB_TEST_DATABASE_URL, default: compose's).
 */
import assert from "node:assert/strict";
import { randomBytes } from "node:crypto";
import { after, before, test } from "node:test";

import pg from "pg";

import { adoptLegacyWorkspaces, findWorkspace, listWorkspaces } from "./workspace-sql.ts";

const adminUrl = process.env.WEB_TEST_DATABASE_URL ?? "postgres://tracebase:tracebase@127.0.0.1:15432/postgres";
const name = `tracebase_web_test_${randomBytes(4).toString("hex")}`;
let admin: pg.Client | null = null;
let pool: pg.Pool | null = null;

before(async () => {
  const client = new pg.Client({ connectionString: adminUrl, connectionTimeoutMillis: 3000 });
  try {
    await client.connect();
  } catch {
    return; // No database here: the tests below skip.
  }
  admin = client;
  await admin.query(`CREATE DATABASE ${name}`);
  const url = new URL(adminUrl);
  url.pathname = `/${name}`;
  pool = new pg.Pool({ connectionString: url.toString(), max: 2 });
  await pool.query(`
    CREATE TABLE "user" (id text PRIMARY KEY, email text NOT NULL, "isAnonymous" boolean,
                         "workspaceId" text, "workspaceName" text);
    CREATE TABLE organization (id text PRIMARY KEY, name text NOT NULL, slug text NOT NULL UNIQUE,
                               logo text, metadata text, "createdAt" timestamptz NOT NULL);
    CREATE TABLE member (id text PRIMARY KEY, "organizationId" text NOT NULL REFERENCES organization(id),
                         "userId" text NOT NULL REFERENCES "user"(id), role text NOT NULL,
                         "createdAt" timestamptz NOT NULL);
  `);
});

after(async () => {
  await pool?.end();
  if (admin) {
    await admin.query(`DROP DATABASE IF EXISTS ${name} WITH (FORCE)`);
    await admin.end();
  }
});

function db(t: { skip: (message: string) => void }): pg.Pool | null {
  if (!pool) t.skip("no Postgres reachable");
  return pool;
}

async function user(p: pg.Pool, id: string, workspaceId: string | null, workspaceName: string | null, anonymous = false) {
  await p.query(`INSERT INTO "user" (id, email, "isAnonymous", "workspaceId", "workspaceName") VALUES ($1, $2, $3, $4, $5)`, [
    id,
    `${id}@example.com`,
    anonymous,
    workspaceId,
    workspaceName,
  ]);
}

test("legacy workspaces become organizations with the same id, owned by their creator", async (t) => {
  const p = db(t);
  if (!p) return;
  await user(p, "u_alice", "pro_aaaaaaaaaaaaaaaa", "IT triage");
  await user(p, "u_demo", "demo", "Demo", true);
  await user(p, "u_fresh", null, null);
  await user(p, "u_blank", "pro_bbbbbbbbbbbbbbbb", "  ");

  assert.equal(await adoptLegacyWorkspaces(p, null), 2);
  const orgs = await p.query(`SELECT id, name, slug FROM organization ORDER BY id`);
  assert.deepEqual(
    orgs.rows.map((o) => [o.id, o.name]),
    [
      ["pro_aaaaaaaaaaaaaaaa", "IT triage"],
      ["pro_bbbbbbbbbbbbbbbb", "My project"],
    ],
  );
  assert.match(orgs.rows[0].slug, /^it-triage-aaaaaa$/);
  const ws = await findWorkspace(p, "u_alice", [null, "pro_aaaaaaaaaaaaaaaa"]);
  assert.deepEqual({ id: ws?.id, role: ws?.role }, { id: "pro_aaaaaaaaaaaaaaaa", role: "owner" });
  // Idempotent: a second pass adopts nothing and adds no second owner.
  assert.equal(await adoptLegacyWorkspaces(p, null), 0);
  const owners = await p.query(`SELECT count(*)::int AS n FROM member WHERE "organizationId" = 'pro_aaaaaaaaaaaaaaaa'`);
  assert.equal(owners.rows[0].n, 1);
});

test("adoption never adds anyone to an organization that already exists", async (t) => {
  const p = db(t);
  if (!p) return;
  await p.query(`INSERT INTO organization (id, name, slug, "createdAt") VALUES ('org_taken', 'Theirs', 'theirs', now())`);
  await user(p, "u_mallory", "org_taken", "Mine now");
  assert.equal(await adoptLegacyWorkspaces(p, "u_mallory"), 0);
  assert.equal(await findWorkspace(p, "u_mallory", ["org_taken"]), null);
});

test("the active workspace is the preferred membership, else the oldest", async (t) => {
  const p = db(t);
  if (!p) return;
  await user(p, "u_bob", null, null);
  for (const [id, label, age] of [
    ["org_one", "Zeta", 3],
    ["org_two", "Alpha", 2],
  ] as const) {
    await p.query(`INSERT INTO organization (id, name, slug, "createdAt") VALUES ($1, $2, $1, now())`, [id, label]);
    await p.query(
      `INSERT INTO member (id, "organizationId", "userId", role, "createdAt") VALUES ($1, $2, 'u_bob', $3, now() - make_interval(days => $4))`,
      [`m_${id}`, id, id === "org_one" ? "owner" : "member", age],
    );
  }
  assert.equal((await findWorkspace(p, "u_bob", []))?.id, "org_one");
  assert.equal((await findWorkspace(p, "u_bob", ["org_two"]))?.id, "org_two");
  // A preferred id they don't belong to is skipped, not trusted.
  assert.equal((await findWorkspace(p, "u_bob", ["org_taken", "org_two"]))?.id, "org_two");
  assert.equal((await findWorkspace(p, "u_bob", [null, undefined, ""]))?.id, "org_one");
  assert.deepEqual(
    (await listWorkspaces(p, "u_bob")).map((w) => w.name),
    ["Alpha", "Zeta"],
  );
  assert.equal(await findWorkspace(p, "u_nobody", ["org_one"]), null);
});
