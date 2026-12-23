import assert from "node:assert/strict";
import { test } from "node:test";

import { diffLines, diffStats, hunks, splitLines } from "./line-diff.ts";

test("identical prompts have no hunks", () => {
  const lines = diffLines("a\nb\nc", "a\nb\nc");
  assert.equal(hunks(lines).length, 0);
  assert.deepEqual(diffStats(lines), { added: 0, removed: 0 });
});

test("a changed line is a delete and an add with line numbers", () => {
  const lines = diffLines("a\nb\nc", "a\nB\nc");
  assert.deepEqual(
    lines.map((l) => [l.kind, l.text, l.old ?? null, l.new ?? null]),
    [
      ["same", "a", 1, 1],
      ["del", "b", 2, null],
      ["add", "B", null, 2],
      ["same", "c", 3, 3],
    ],
  );
});

test("distant changes become separate hunks with context", () => {
  const before = Array.from({ length: 30 }, (_, i) => `line ${i + 1}`).join("\n");
  const after = before.replace("line 3\n", "line three\n").replace("line 27\n", "line 27\nextra\n");
  const found = hunks(diffLines(before, after), 2);
  assert.equal(found.length, 2);
  assert.equal(found[0].oldStart, 1);
  assert.deepEqual(diffStats(found[0].lines), { added: 1, removed: 1 });
  assert.equal(found[1].lines.filter((l) => l.kind === "add")[0].text, "extra");
  assert.equal(found[1].newStart, 26);
  // Close changes merge into one hunk.
  assert.equal(hunks(diffLines("a\nb\nc\nd", "A\nb\nc\nD"), 2).length, 1);
});

test("additions to an empty prompt and CRLF input", () => {
  assert.deepEqual(splitLines(""), []);
  const lines = diffLines("", "one\ntwo");
  assert.deepEqual(diffStats(lines), { added: 2, removed: 0 });
  assert.equal(hunks(diffLines("a\r\nb", "a\nb")).length, 0);
});
