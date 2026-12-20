import assert from "node:assert/strict";
import { test } from "node:test";

import { apiErrorMessage } from "./api-error.ts";

test("validation errors retain field guidance without submitted input", () => {
  assert.equal(apiErrorMessage([
    { loc: ["body", "tools", 0], msg: "Unknown tool", input: "private ticket" },
    { loc: ["body", "system_prompt"], msg: "Too long" },
  ]), "tools.0 Unknown tool. system_prompt Too long");
  assert.equal(apiErrorMessage("Gate failed"), "Gate failed");
});

test("malformed errors fall back and validation summaries are bounded", () => {
  for (const detail of [null, {}, [null, { msg: 4 }], ""]) assert.equal(apiErrorMessage(detail), null);
  assert.equal(apiErrorMessage(Array.from({ length: 8 }, () => ({ msg: "Invalid" }))), "Invalid. Invalid. Invalid");
});
