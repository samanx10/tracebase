import assert from "node:assert/strict";
import { test } from "node:test";

import { spanFromHash, spanTree } from "./span-tree.ts";

const s = (id: string, parent: string | null, seq: number) => ({ id, parent_id: parent, seq });

test("children follow their parent, siblings by sequence, with depth", () => {
  const tree = spanTree([s("root", null, 1), s("tool", "llm1", 4), s("llm2", "root", 5), s("llm1", "root", 2)]);
  assert.deepEqual(
    tree.map((t) => [t.span.id, t.depth]),
    [
      ["root", 0],
      ["llm1", 1],
      ["tool", 2],
      ["llm2", 1],
    ],
  );
});

test("missing parents and cycles still show every span once", () => {
  const tree = spanTree([s("a", "gone", 1), s("b", "c", 2), s("c", "b", 3), s("d", "d", 4)]);
  assert.deepEqual(tree.map((t) => t.span.id).sort(), ["a", "b", "c", "d"]);
  assert.equal(tree.find((t) => t.span.id === "a")?.depth, 0);
});

test("span anchors", () => {
  assert.equal(spanFromHash("#span-spn_0123"), "spn_0123");
  assert.equal(spanFromHash("#cases"), null);
  assert.equal(spanFromHash("#span-<x>"), null);
});
