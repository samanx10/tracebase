import assert from "node:assert/strict";
import { test } from "node:test";

import { crumbsFor, externalHref, shortId } from "./breadcrumbs.ts";

test("top-level pages are a single crumb", () => {
  assert.deepEqual(crumbsFor("/app"), [{ label: "Overview" }]);
  assert.deepEqual(crumbsFor("/app/settings"), [{ label: "Settings" }]);
  assert.deepEqual(crumbsFor("/app/metrics/"), [{ label: "Metrics" }]);
});

test("agents show by name under Overview, and the current page has no link", () => {
  const names = { agt_0123456789ab: "IT triage" };
  assert.deepEqual(crumbsFor("/app/agents/agt_0123456789ab", names), [
    { label: "Overview", href: "/app" },
    { label: "IT triage" },
  ]);
  assert.deepEqual(crumbsFor("/app/agents/agt_0123456789ab/versions/new", names), [
    { label: "Overview", href: "/app" },
    { label: "IT triage", href: "/app/agents/agt_0123456789ab" },
    { label: "New version" },
  ]);
  assert.deepEqual(crumbsFor("/app/agents/new"), [{ label: "Overview", href: "/app" }, { label: "New agent" }]);
});

test("unknown ids are shortened", () => {
  assert.equal(shortId("run_0123456789ab"), "run_0123…89ab");
  assert.equal(shortId("weird"), "weird");
  assert.deepEqual(crumbsFor("/app/runs/run_0123456789ab"), [
    { label: "Runs", href: "/app/runs" },
    { label: "run_0123…89ab" },
  ]);
  assert.deepEqual(crumbsFor("/app/agents/agt_aaaaaaaaaaaa"), [
    { label: "Overview", href: "/app" },
    { label: "agt_aaaa…aaaa" },
  ]);
  assert.deepEqual(crumbsFor("/app/evals/evr_0123456789ab"), [
    { label: "Overview", href: "/app" },
    { label: "Eval evr_0123…89ab" },
  ]);
});

test("paths outside /app have no crumbs", () => {
  assert.deepEqual(crumbsFor("/login"), []);
  assert.deepEqual(crumbsFor("/apple"), []);
});

test("external links keep only http(s) origins and paths", () => {
  assert.equal(externalHref("https://conduit.example.com/"), "https://conduit.example.com");
  assert.equal(externalHref("http://localhost:3001/base/"), "http://localhost:3001/base");
  assert.equal(externalHref("javascript:alert(1)"), null);
  assert.equal(externalHref("not a url"), null);
  assert.equal(externalHref(null), null);
});
