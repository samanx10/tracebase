import assert from "node:assert/strict";
import { test } from "node:test";

import { checkedAuthSecret, isPublicOrigin } from "./auth-secret.ts";

const REAL = "Yq3v9cS0m8f1rJ2kXo7dQe5tWb4nLz6hPa0uGi8sRc=";

test("only an https origin off this machine is public", () => {
  assert.equal(isPublicOrigin("https://tracebase.example.com"), true);
  assert.equal(isPublicOrigin("https://tracebase.example.com:8443/app"), true);
  assert.equal(isPublicOrigin("http://tracebase.example.com"), false);
  assert.equal(isPublicOrigin("https://localhost:3002"), false);
  assert.equal(isPublicOrigin("https://127.0.0.1"), false);
  assert.equal(isPublicOrigin("https://[::1]:3002"), false);
  assert.equal(isPublicOrigin("not a url"), false);
});

test("the placeholders this repo ships are refused on a public origin", () => {
  for (const placeholder of [
    "build-only-placeholder-not-a-secret-000000",
    "local-compose-only-not-a-secret-0000000000",
    "migrate-only-placeholder-000000000000",
  ]) {
    assert.throws(() => checkedAuthSecret(placeholder, "https://tracebase.example.com"), /placeholder/);
    // Local dev, compose, CI builds (http://build.invalid) keep working.
    assert.equal(checkedAuthSecret(placeholder, "http://localhost:3002"), placeholder);
    assert.equal(checkedAuthSecret(placeholder, "http://build.invalid"), placeholder);
  }
});

test("a real secret is accepted anywhere and a missing one never is", () => {
  assert.equal(checkedAuthSecret(REAL, "https://tracebase.example.com"), REAL);
  assert.throws(() => checkedAuthSecret(undefined, "http://localhost:3002"), /BETTER_AUTH_SECRET/);
  assert.throws(() => checkedAuthSecret("", "http://localhost:3002"), /BETTER_AUTH_SECRET/);
});
