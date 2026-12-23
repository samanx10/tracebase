import assert from "node:assert/strict";
import { test } from "node:test";

import type { ProvidersResponse } from "./models.ts";
import { defaultModel, inputModeOf, nextSlug, parseRunInput, sampleText, slugify } from "./templates.ts";

test("slugs follow the API: lowercase, dashes, never empty", () => {
  assert.equal(slugify("Invoice extractor"), "invoice-extractor");
  assert.equal(slugify("  Invoice  Extractor! "), "invoice-extractor");
  assert.equal(slugify("Café Q&A"), "cafe-q-a");
  assert.equal(slugify("!!!"), "agent");
  assert.equal(slugify("a".repeat(80)).length, 56);
});

test("taken slugs get the lowest free suffix", () => {
  assert.equal(nextSlug("triage", []), "triage");
  assert.equal(nextSlug("triage", ["triage"]), "triage-2");
  assert.equal(nextSlug("triage", ["triage", "triage-2", "triage-4"]), "triage-3");
});

const providers = (available: string[]): ProvidersResponse => ({
  byok_enabled: true,
  legacy_aliases: {},
  providers: (["fake", "anthropic", "openai", "gemini"] as const).map((id) => ({
    id,
    label: id,
    kind: id === "fake" ? "offline" : "byok",
    needs_key: id !== "fake",
    needs_base_url: false,
    suggested_models: id === "fake" ? ["triage"] : [`${id}-model`],
    verify_model: null,
    keys: { workspace: false, personal: false },
    available: id === "fake" || available.includes(id),
    unavailable_reason: null,
  })),
});

test("a new agent starts on a usable provider, else the template's offline model", () => {
  const template = { model: "fake:extract" };
  assert.equal(defaultModel(template, null), "fake:extract");
  assert.equal(defaultModel(template, providers([])), "fake:extract");
  assert.equal(defaultModel(template, providers(["openai", "gemini"])), "openai:openai-model");
  assert.equal(defaultModel(template, providers(["openai", "gemini"]), "gemini"), "gemini:gemini-model");
  // A preferred provider without a key doesn't win over one that works.
  assert.equal(defaultModel(template, providers(["openai"]), "anthropic"), "openai:openai-model");
});

test("run input: text as is, JSON must be a non-empty object", () => {
  assert.deepEqual(parseRunInput("hello", "text"), { ok: true, value: "hello" });
  assert.equal(parseRunInput("   ", "text").ok, false);
  assert.deepEqual(parseRunInput('{"q": 1}', "json"), { ok: true, value: { q: 1 } });
  for (const bad of ["[1]", "3", "{}", "{nope", '"text"']) {
    assert.equal(parseRunInput(bad, "json").ok, false, bad);
  }
  assert.equal(parseRunInput("x".repeat(20_001), "text").ok, false);
});

test("samples show as text and pick the mode", () => {
  assert.equal(sampleText(null), "");
  assert.equal(sampleText("hi"), "hi");
  assert.equal(sampleText({ a: 1 }), '{\n  "a": 1\n}');
  assert.equal(inputModeOf({ a: 1 }), "json");
  assert.equal(inputModeOf("x"), "text");
  assert.equal(inputModeOf(undefined), "text");
});
