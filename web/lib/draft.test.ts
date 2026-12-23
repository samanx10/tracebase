import assert from "node:assert/strict";
import { test } from "node:test";

import { clearDraft, draftKey, isDirty, readDraft, type VersionDraft, writeDraft } from "./draft.ts";

class Memory {
  items = new Map<string, string>();
  getItem(k: string) {
    return this.items.get(k) ?? null;
  }
  setItem(k: string, v: string) {
    this.items.set(k, v);
  }
  removeItem(k: string) {
    this.items.delete(k);
  }
}

const draft: VersionDraft = {
  systemPrompt: "Be brief.",
  model: "fake:triage",
  tools: ["search_runbooks"],
  maxSteps: 6,
  outputPreset: "triage",
  schema: "",
  savedAt: 1_000,
};

test("drafts round-trip per agent and base version", () => {
  const storage = new Memory();
  const key = draftKey("agt_0123456789ab", 3);
  assert.equal(key, "tracebase:draft:agt_0123456789ab:v3");
  assert.equal(writeDraft(storage, key, draft), true);
  assert.deepEqual(readDraft(storage, key, 2_000), draft);
  assert.equal(readDraft(storage, draftKey("agt_0123456789ab", 4), 2_000), null);
  clearDraft(storage, key);
  assert.equal(readDraft(storage, key, 2_000), null);
});

test("broken, foreign and stale drafts are dropped", () => {
  const storage = new Memory();
  storage.setItem("k", "{not json");
  assert.equal(readDraft(storage, "k"), null);
  assert.equal(storage.getItem("k"), null);
  storage.setItem("k", JSON.stringify({ systemPrompt: 1 }));
  assert.equal(readDraft(storage, "k"), null);
  writeDraft(storage, "k", draft);
  assert.equal(readDraft(storage, "k", draft.savedAt + 31 * 24 * 3600 * 1000), null);
  assert.equal(readDraft(null, "k"), null);
});

test("a storage that throws reports failure instead of crashing", () => {
  const full = { getItem: () => null, setItem: () => { throw new Error("quota"); }, removeItem: () => {} };
  assert.equal(writeDraft(full, "k", draft), false);
});

test("dirty means a real change", () => {
  const base = { ...draft };
  assert.equal(isDirty({ ...draft }, base), false);
  assert.equal(isDirty({ ...draft, tools: ["search_runbooks"] }, base), false);
  assert.equal(isDirty({ ...draft, systemPrompt: "Be briefer." }, base), true);
  assert.equal(isDirty({ ...draft, tools: [] }, base), true);
  assert.equal(isDirty({ ...draft, outputPreset: "text" }, base), true);
  const json = { ...draft, outputPreset: "json" as const, schema: '{"type": "object"}' };
  assert.equal(isDirty({ ...json, schema: '{"type":"object"}' }, json), false);
  assert.equal(isDirty({ ...json, schema: '{"type":"array"}' }, json), true);
});
