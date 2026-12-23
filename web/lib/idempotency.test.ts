import assert from "node:assert/strict";
import { webcrypto } from "node:crypto";
import { test } from "node:test";

import { newIdempotencyKey } from "./idempotency.ts";

// What the API accepts (api/app/run_guards.py IdempotencyKey).
const HEADER = /^[!-~]{1,200}$/;

test("uses randomUUID where the browser offers it", () => {
  const key = newIdempotencyKey(webcrypto);
  assert.match(key, /^[0-9a-f]{8}-[0-9a-f]{4}-/);
  assert.notEqual(key, newIdempotencyKey(webcrypto));
});

test("falls back to getRandomValues outside a secure context (plain http on a LAN address)", () => {
  const insecure = { getRandomValues: webcrypto.getRandomValues.bind(webcrypto) };
  const key = newIdempotencyKey(insecure);
  assert.match(key, /^[0-9a-f]{32}$/);
  assert.notEqual(key, newIdempotencyKey(insecure));
});

test("every key is a valid Idempotency-Key header, even with no crypto at all", () => {
  for (const source of [webcrypto, { getRandomValues: webcrypto.getRandomValues.bind(webcrypto) }, undefined, {}]) {
    assert.match(newIdempotencyKey(source as never), HEADER);
  }
});
