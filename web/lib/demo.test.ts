import assert from "node:assert/strict";
import { test } from "node:test";

import { ALREADY_ANONYMOUS, demoLanding, signInOutcome } from "./demo.ts";

test("the demo lands on the sample agent with its run form prefilled", () => {
  assert.equal(demoLanding("agt_0123456789ab"), "/app/agents/agt_0123456789ab?run=prefill");
  assert.equal(demoLanding("a/b"), "/app/agents/a%2Fb?run=prefill");
});

test("an existing demo session carries on; limits and failures are explained", () => {
  assert.equal(signInOutcome(null), "continue");
  assert.equal(signInOutcome({ code: ALREADY_ANONYMOUS, status: 400 }), "continue");
  assert.equal(signInOutcome({ status: 429 }), "rate_limited");
  assert.equal(signInOutcome({ code: "SOMETHING", status: 500 }), "failed");
});
