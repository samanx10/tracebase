import assert from "node:assert/strict";
import { test } from "node:test";

import { checkProjectName, projectSlug } from "./projects.ts";

test("project names are tidied and bounded", () => {
  assert.deepEqual(checkProjectName("  IT   triage "), { name: "IT triage" });
  assert.deepEqual(checkProjectName("   "), { error: "Give your project a name." });
  assert.ok("error" in checkProjectName("x".repeat(61)));
  assert.deepEqual(checkProjectName("x".repeat(60)), { name: "x".repeat(60) });
});

test("slugs are lowercase words plus the suffix", () => {
  assert.equal(projectSlug("IT triage", "a1b2c3"), "it-triage-a1b2c3");
  assert.equal(projectSlug("Café ünïcode!!", "000001"), "cafe-unicode-000001");
  assert.equal(projectSlug("!!!", "abcdef"), "project-abcdef");
  assert.equal(projectSlug("a".repeat(80), "ff"), `${"a".repeat(40)}-ff`);
  assert.match(projectSlug("Ends with dash " + "b".repeat(30), "01"), /^[a-z0-9-]+-01$/);
});
