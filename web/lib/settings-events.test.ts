import assert from "node:assert/strict";
import { test } from "node:test";

import { actorLabel, describeEvent } from "./settings-events.ts";

test("each audited action reads as a sentence", () => {
  assert.equal(
    describeEvent({ action: "model_key.set", target: "anthropic", detail: { scope: "workspace", last4: "x9Qz" } }),
    "saved the workspace Anthropic key ending x9Qz",
  );
  assert.equal(
    describeEvent({ action: "model_key.delete", target: "openai", detail: { scope: "personal" } }),
    "removed their own OpenAI key",
  );
  assert.equal(
    describeEvent({ action: "spend_cap.set", target: null, detail: { daily_spend_cap_usd: { from: null, to: "5.00" } } }),
    "changed the daily spend cap from no cap to $5.00",
  );
  assert.equal(
    describeEvent({ action: "release_access.set", target: null, detail: { members_may_promote: { from: false, to: true } } }),
    "let members promote and roll back",
  );
  assert.equal(
    describeEvent({ action: "api_token.create", target: "abc", detail: { name: "GitHub CI", scopes: ["read", "evals:write"] } }),
    "created API token “GitHub CI” (read, evals:write)",
  );
  assert.equal(describeEvent({ action: "api_token.revoke", target: "abc", detail: { name: "GitHub CI" } }), "revoked API token “GitHub CI”");
  assert.equal(
    describeEvent({ action: "conduit.set", target: "https://c.example.com", detail: { url: "https://c.example.com" } }),
    "connected Conduit at https://c.example.com",
  );
  assert.equal(describeEvent({ action: "conduit.delete", target: null, detail: null }), "disconnected Conduit");
  assert.equal(describeEvent({ action: "something.new", target: null, detail: null }), "something.new");
});

test("actors are people, tokens or former members", () => {
  const people = { u1: "you", u2: "Mia" };
  assert.equal(actorLabel({ actor: "u2", actor_role: "admin" }, people), "Mia");
  assert.equal(actorLabel({ actor: "apitoken:0123456789abcdef", actor_role: "service" }, people), "API token 012345");
  assert.equal(actorLabel({ actor: "gone", actor_role: "member" }, people), "A former member");
});
