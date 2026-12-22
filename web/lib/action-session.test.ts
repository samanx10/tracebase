import assert from "node:assert/strict";
import { test } from "node:test";

import { SESSION_UNAVAILABLE, settleSession } from "./action-session.ts";

test("a reachable session returns the user", async () => {
  assert.deepEqual(await settleSession(async () => ({ id: "u1" })), { status: "ok", user: { id: "u1" } });
});

test("no session means signed out, so the caller can redirect to login", async () => {
  assert.deepEqual(await settleSession(async () => null), { status: "signed_out" });
});

test("an unreachable session store becomes a form error instead of a throw", async () => {
  const original = console.error;
  console.error = () => {};
  try {
    const result = await settleSession(async () => {
      throw new Error("connect ECONNREFUSED 127.0.0.1:5432");
    });
    assert.deepEqual(result, { status: "unavailable", error: SESSION_UNAVAILABLE });
  } finally {
    console.error = original;
  }
});
