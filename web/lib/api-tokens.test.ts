import assert from "node:assert/strict";
import { test } from "node:test";

import { curlExample, normalizeScopes, parseExpiry, tidyTokenName } from "./api-tokens.ts";

test("scopes come back in canonical order without repeats", () => {
  assert.deepEqual(normalizeScopes(["admin", "read", "read"]), ["read", "admin"]);
  assert.deepEqual(normalizeScopes(["evals:write", "runs:write"]), ["runs:write", "evals:write"]);
});

test("no scope or an unknown scope is refused", () => {
  assert.equal(normalizeScopes([]), null);
  assert.equal(normalizeScopes(["read", "write"]), null);
});

test("expiry choices map to days, never to null, anything else to undefined", () => {
  assert.equal(parseExpiry("90"), 90);
  assert.equal(parseExpiry("365"), 365);
  assert.equal(parseExpiry("never"), null);
  assert.equal(parseExpiry("7"), undefined);
  assert.equal(parseExpiry(""), undefined);
});

test("names are tidied and bounded", () => {
  assert.equal(tidyTokenName("  GitHub   gate "), "GitHub gate");
  assert.equal(tidyTokenName("   "), null);
  assert.equal(tidyTokenName("x".repeat(81)), null);
});

test("the curl example uses the API URL without a trailing slash", () => {
  const text = curlExample("https://api.example.com/", "tbk_0123456789abcdef_secret");
  assert.match(text, /^export TRACEBASE_TOKEN='tbk_0123456789abcdef_secret'$/m);
  assert.match(text, /Bearer \$TRACEBASE_TOKEN" https:\/\/api\.example\.com\/agents$/m);
});
