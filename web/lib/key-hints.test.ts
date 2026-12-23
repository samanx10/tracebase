import assert from "node:assert/strict";
import { test } from "node:test";

import { keyPrefixWarning, tryItHref } from "./key-hints.ts";

test("keys in the right place get no warning", () => {
  assert.equal(keyPrefixWarning("anthropic", "sk-ant-api03-abcdef"), null);
  assert.equal(keyPrefixWarning("gemini", "AIzaSyAbcdef"), null);
  assert.equal(keyPrefixWarning("openai", "sk-proj-abcdef"), null);
  assert.equal(keyPrefixWarning("openai", "anything-goes", true), null);
  assert.equal(keyPrefixWarning("openai", "sk-"), null);
});

test("a key pasted under the wrong provider is named", () => {
  assert.match(keyPrefixWarning("openai", "sk-ant-api03-abc") ?? "", /Anthropic/);
  assert.match(keyPrefixWarning("openai", "AIzaSyAbc", true) ?? "", /Gemini/);
  assert.match(keyPrefixWarning("anthropic", "sk-proj-abc") ?? "", /start with sk-ant-/);
  assert.match(keyPrefixWarning("anthropic", "AIzaSyAbc") ?? "", /Gemini/);
  assert.match(keyPrefixWarning("gemini", "sk-ant-api03") ?? "", /Anthropic/);
  assert.match(keyPrefixWarning("openai", "sk-or-v1-abc") ?? "", /OpenRouter.*base URL/);
  assert.match(keyPrefixWarning("openai", "gsk_abc") ?? "", /Groq/);
  assert.match(keyPrefixWarning("openai", "xyz-123") ?? "", /start with sk-/);
});

test("short input isn't judged yet", () => {
  assert.equal(keyPrefixWarning("anthropic", "sk"), null);
});

test("Try it opens a new version with the provider picked", () => {
  assert.equal(tryItHref("anthropic", "agt_0123456789ab"), "/app/agents/agt_0123456789ab/versions/new?provider=anthropic");
  assert.equal(tryItHref("gemini", null), "/app/agents/new?provider=gemini");
});
