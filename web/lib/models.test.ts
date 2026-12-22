import assert from "node:assert/strict";
import { test } from "node:test";

import {
  displayModel,
  evalErrorCode,
  formatModelRef,
  keyScopeLabel,
  MODEL_ID_HTML_PATTERN,
  parseModelRef,
  parseSpendCap,
  runErrorInfo,
  unavailableProvider,
} from "./models.ts";

test("model refs split on the first colon and keep colons and slashes in the id", () => {
  assert.deepEqual(parseModelRef("anthropic:claude-sonnet-5-6"), { provider: "anthropic", model: "claude-sonnet-5-6", legacy: false });
  assert.deepEqual(parseModelRef("openai:llama3.1:8b"), { provider: "openai", model: "llama3.1:8b", legacy: false });
  assert.deepEqual(parseModelRef("openai:meta-llama/llama-3.1-70b"), { provider: "openai", model: "meta-llama/llama-3.1-70b", legacy: false });
  assert.deepEqual(parseModelRef(" fake:triage "), { provider: "fake", model: "triage", legacy: false });
});

test("malformed refs and unknown providers are rejected", () => {
  for (const ref of ["", "claude", "mistral:large", ":triage", "openai:", "openai:-x", "openai:has space", `openai:${"a".repeat(129)}`]) {
    assert.equal(parseModelRef(ref), null, ref);
  }
});

test("legacy names resolve through the server's aliases", () => {
  assert.deepEqual(parseModelRef("fake-triage"), { provider: "fake", model: "triage", legacy: true });
  assert.deepEqual(parseModelRef("gemini-3.5-flash"), { provider: "gemini", model: "gemini-3.5-flash", legacy: true });
  const vertex = { "fake-": "fake:", "gemini-": "vertex:gemini-" };
  assert.deepEqual(parseModelRef("gemini-3.5-flash", vertex), { provider: "vertex", model: "gemini-3.5-flash", legacy: true });
  assert.equal(displayModel("gemini-3.5-flash", vertex), "vertex:gemini-3.5-flash");
  assert.equal(displayModel("fake-triage"), "fake:triage");
});

test("a run's recorded provider settles a legacy name; unparseable names show as stored", () => {
  assert.equal(displayModel("gemini-3.5-flash", undefined, "vertex"), "vertex:gemini-3.5-flash");
  assert.equal(displayModel("anthropic:claude-haiku-5-5", undefined, "openai"), "anthropic:claude-haiku-5-5");
  assert.equal(displayModel("something-else"), "something-else");
});

test("formatting trims the model id and round-trips", () => {
  assert.equal(formatModelRef("openai", " gpt-5-mini "), "openai:gpt-5-mini");
  const ref = formatModelRef("openai", "llama3.1:8b");
  assert.deepEqual(parseModelRef(ref), { provider: "openai", model: "llama3.1:8b", legacy: false });
});

test("the HTML pattern accepts the same ids as the parser", () => {
  const html = new RegExp(`^(?:${MODEL_ID_HTML_PATTERN})$`, "v");
  for (const id of ["claude-sonnet-5-6", "llama3.1:8b", "meta-llama/llama-3.1-70b", "a@b+c"]) assert.ok(html.test(id), id);
  for (const id of ["-x", "has space", ""]) assert.ok(!html.test(id), id);
});

test("run error codes map to plain language and the right settings section", () => {
  assert.equal(runErrorInfo("model_key_missing")?.settings, "keys");
  assert.equal(runErrorInfo("model_auth_failed")?.settings, "keys");
  assert.equal(runErrorInfo("spend_cap")?.settings, "spend");
  for (const code of ["model_rate_limited", "model_not_found", "model_bad_request", "model_refused", "model_timeout", "model_error", "model_unavailable"]) {
    const info = runErrorInfo(code);
    assert.ok(info && info.title && info.hint, code);
    assert.equal(info.settings, null, code);
  }
  assert.equal(runErrorInfo("max_steps_exceeded"), null);
  assert.equal(runErrorInfo(null), null);
});

test("eval errors name the run code that stopped them", () => {
  assert.equal(evalErrorCode("RuntimeError: Evaluation interrupted by model_key_missing"), "model_key_missing");
  assert.equal(evalErrorCode("ValueError: something else"), null);
  assert.equal(evalErrorCode(null), null);
});

test("key scopes read as words", () => {
  assert.equal(keyScopeLabel("workspace"), "Workspace key");
  assert.equal(keyScopeLabel("personal"), "Personal key");
  assert.equal(keyScopeLabel("server"), "Server credentials");
  assert.equal(keyScopeLabel(null, "fake"), "Offline, no key");
  assert.equal(keyScopeLabel(null, "anthropic"), null);
});

test("spend caps accept dollars with up to two decimals", () => {
  assert.deepEqual(parseSpendCap(""), { cap: null });
  assert.deepEqual(parseSpendCap("5"), { cap: 5 });
  assert.deepEqual(parseSpendCap("$12.25"), { cap: 12.25 });
  for (const raw of ["0", "-1", "1.234", "abc", "100001"]) assert.equal(parseSpendCap(raw), null, raw);
});

test("unavailableProvider flags a version whose provider has no usable key", () => {
  const entry = (id: "fake" | "openai" | "anthropic", kind: "offline" | "byok", available: boolean) => ({
    id, label: id, kind, needs_key: kind === "byok", needs_base_url: false, suggested_models: [],
    verify_model: null, keys: { workspace: false, personal: false }, available,
    unavailable_reason: available ? null : "No key.",
  });
  const providers = {
    byok_enabled: true,
    providers: [entry("fake", "offline", true), entry("openai", "byok", false), entry("anthropic", "byok", true)],
    legacy_aliases: { "fake-": "fake:" },
  };
  assert.equal(unavailableProvider("openai:gpt-5-mini", providers)?.id, "openai");
  assert.equal(unavailableProvider("anthropic:claude-sonnet-5-6", providers), null);
  assert.equal(unavailableProvider("fake:triage", providers), null);
  assert.equal(unavailableProvider("fake-triage", providers), null);
  assert.equal(unavailableProvider("openai:gpt-5-mini", null), null);
});
