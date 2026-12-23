import assert from "node:assert/strict";
import { test } from "node:test";

import { assignableRoles, canManageMember, isWorkspaceRole, memberRole, roleAtLeast, workspaceRoleOf } from "./roles.ts";

test("roles are ordered demo < member < admin < owner", () => {
  assert.equal(roleAtLeast("owner", "admin"), true);
  assert.equal(roleAtLeast("admin", "admin"), true);
  assert.equal(roleAtLeast("member", "admin"), false);
  assert.equal(roleAtLeast("demo", "member"), false);
  assert.equal(roleAtLeast("member", "member"), true);
});

test("only the four role names are roles", () => {
  for (const role of ["demo", "member", "admin", "owner"]) assert.equal(isWorkspaceRole(role), true);
  for (const value of ["user", "Admin", "", null, undefined, 1, "toString"]) assert.equal(isWorkspaceRole(value), false);
});

test("demo identities are demo, whatever else they carry", () => {
  assert.equal(workspaceRoleOf({ isAnonymous: true, membershipRole: "owner" }), "demo");
  assert.equal(workspaceRoleOf({ role: "demo" }), "demo");
});

test("the role is the membership's; nobody is more than a member without one", () => {
  assert.equal(workspaceRoleOf({ role: "user", membershipRole: "owner" }), "owner");
  assert.equal(workspaceRoleOf({ role: "user", membershipRole: "admin" }), "admin");
  assert.equal(workspaceRoleOf({ role: "user", membershipRole: "member" }), "member");
  assert.equal(workspaceRoleOf({ role: "user", membershipRole: null }), "member");
  assert.equal(workspaceRoleOf({}), "member");
});

test("membership roles: the highest of a list counts, unknown ones are member", () => {
  assert.equal(memberRole("member,admin"), "admin");
  assert.equal(memberRole("owner"), "owner");
  assert.equal(memberRole(" admin "), "admin");
  assert.equal(memberRole("superuser"), "member");
  assert.equal(memberRole(""), "member");
  assert.equal(memberRole(null), "member");
});

test("only the owner hands out ownership; members hand out nothing", () => {
  assert.deepEqual(assignableRoles("owner"), ["member", "admin", "owner"]);
  assert.deepEqual(assignableRoles("admin"), ["member", "admin"]);
  assert.deepEqual(assignableRoles("member"), []);
  assert.deepEqual(assignableRoles("demo"), []);
});

test("admins manage members and admins, the owner also manages the owner, nobody manages themselves", () => {
  assert.equal(canManageMember("admin", "member", false), true);
  assert.equal(canManageMember("admin", "admin", false), true);
  assert.equal(canManageMember("admin", "owner", false), false);
  assert.equal(canManageMember("owner", "owner", false), true);
  assert.equal(canManageMember("owner", "member", true), false);
  assert.equal(canManageMember("member", "member", false), false);
});
