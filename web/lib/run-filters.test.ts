import assert from "node:assert/strict";
import { test } from "node:test";

import { apiQuery, pageHref, parseFilters, toggleStatus } from "./run-filters.ts";

const A = "agt_0123456789ab";
const V = "ver_0123456789ab";

test("filters come from the URL and drop anything malformed", () => {
  assert.deepEqual(parseFilters({ agent: A, status: "failed,bogus,failed", version: V, q: "  vpn  " }), {
    agent: A,
    status: ["failed"],
    version: V,
    q: "vpn",
  });
  assert.deepEqual(parseFilters({ agent: "x", version: V, q: "" }), { agent: null, status: [], version: null, q: null });
});

test("the API query repeats status and pages by cursor", () => {
  const filters = parseFilters({ agent: A, status: "failed,cancelled", q: "a b" });
  assert.equal(apiQuery(filters, "cur", 10), `/runs?agent_id=${A}&status=failed&status=cancelled&q=a+b&before=cur&limit=10`);
  assert.equal(apiQuery(parseFilters({})), "/runs?limit=25");
});

test("links change one filter; a new agent clears the version", () => {
  const filters = parseFilters({ agent: A, version: V, status: "failed" });
  assert.equal(pageHref(filters, { q: "vpn" }), `/app/runs?agent=${A}&status=failed&version=${V}&q=vpn`);
  assert.equal(pageHref(filters, { agent: null }), "/app/runs?status=failed");
  assert.deepEqual(toggleStatus(["failed"], "failed"), []);
  assert.deepEqual(toggleStatus(["failed"], "queued"), ["failed", "queued"]);
});
