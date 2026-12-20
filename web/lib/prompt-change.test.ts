import assert from "node:assert/strict";
import test from "node:test";

import { promptChange } from "./prompt-change.ts";

test("prompt changes preserve context, repeated words and whitespace", () => {
  assert.equal(promptChange("same", "same"), null);
  assert.deepEqual(promptChange("do do this", "do this"), {
    prefix: "do ", removed: "do ", added: "", suffix: "this",
  });
  assert.equal(promptChange("do this", "do\nthis")?.added, "\n");
  assert.equal(promptChange("act", "act now")?.added, " now");
});

test("late edits in long prompts have bounded context", () => {
  const prefix = "word ".repeat(3900);
  const change = promptChange(prefix + "stop", prefix + "go");
  assert.equal(change?.added, "go");
  assert.equal(change?.prefix, "…" + "word ".repeat(5));
});

test("deleting one category highlights only that choice in the prompt", () => {
  const change = promptChange("access|security|other", "access|other");
  assert.equal(change?.removed, "security|");
  assert.equal(change?.added, "");
});
