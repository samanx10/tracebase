import assert from "node:assert/strict";
import { test } from "node:test";

import { checkInviteEmail, personLabel, sortMembers } from "./members.ts";

test("invite emails are trimmed, lowercased and sanity-checked", () => {
  assert.deepEqual(checkInviteEmail("  Priya@Example.COM "), { email: "priya@example.com" });
  assert.deepEqual(checkInviteEmail(""), { error: "Enter their email address." });
  for (const bad of ["priya", "priya@", "@example.com", "pri ya@example.com", "a@b"]) {
    assert.ok("error" in checkInviteEmail(bad), bad);
  }
});

test("members sort owner, admins, members, then by name", () => {
  const sorted = sortMembers([
    { role: "member" as const, name: "Zed", email: "z@x.io" },
    { role: "admin" as const, name: "Bo", email: "b@x.io" },
    { role: "member" as const, name: "", email: "a@x.io" },
    { role: "owner" as const, name: "Cy", email: "c@x.io" },
  ]);
  assert.deepEqual(
    sorted.map((m) => m.email),
    ["c@x.io", "b@x.io", "a@x.io", "z@x.io"],
  );
});

test("people are labelled by name and email", () => {
  assert.equal(personLabel({ name: "Priya", email: "priya@x.io" }), "Priya (priya@x.io)");
  assert.equal(personLabel({ name: "", email: "priya@x.io" }), "priya@x.io");
  assert.equal(personLabel({ name: "priya@x.io", email: "priya@x.io" }), "priya@x.io");
});
