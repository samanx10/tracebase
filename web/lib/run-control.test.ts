import assert from "node:assert/strict";
import { test } from "node:test";

import { cancelPrompt, editableInput, evalControls, inputValue, parseEditedInput, runControls, showsStopping } from "./run-control.ts";

test("active runs can be cancelled, finished ones run again", () => {
  for (const status of ["queued", "running", "waiting_approval"] as const) {
    assert.deepEqual(runControls(status, { isEvalRun: false, versionIsLive: true }), {
      cancel: true,
      rerun: false,
      rerunLive: false,
    });
  }
  for (const status of ["succeeded", "failed", "cancelled"] as const) {
    assert.deepEqual(runControls(status, { isEvalRun: false, versionIsLive: true }), {
      cancel: false,
      rerun: true,
      rerunLive: false,
    });
  }
  assert.equal(runControls("failed", { isEvalRun: false, versionIsLive: false }).rerunLive, true);
});

test("eval trial runs have no controls of their own", () => {
  assert.deepEqual(runControls("running", { isEvalRun: true, versionIsLive: true }), {
    cancel: false,
    rerun: false,
    rerunLive: false,
  });
});

test("evals cancel while active and resume after an error or a cancel", () => {
  assert.deepEqual(evalControls("queued"), { cancel: true, resume: false });
  assert.deepEqual(evalControls("running"), { cancel: true, resume: false });
  assert.deepEqual(evalControls("error"), { cancel: false, resume: true });
  assert.deepEqual(evalControls("cancelled"), { cancel: false, resume: true });
  assert.deepEqual(evalControls("done"), { cancel: false, resume: false });
});

test("the cancel prompt says what stops", () => {
  assert.match(cancelPrompt("waiting_approval"), /withdrawn/);
  assert.match(cancelPrompt("running"), /next model call/);
  assert.match(cancelPrompt("queued"), /before it starts/);
});

test("inputs open in the editor as text or JSON", () => {
  assert.deepEqual(editableInput({ ticket: "VPN down" }), { text: "VPN down", kind: "text" });
  assert.deepEqual(editableInput({ input: "Refund?" }), { text: "Refund?", kind: "text" });
  assert.deepEqual(editableInput({ input: { order: 7 } }), { text: '{\n  "order": 7\n}', kind: "json" });
  assert.deepEqual(inputValue({ ticket: "t", extra: 1 }), { ticket: "t", extra: 1 });
});

test("edited text and JSON are read back with clear errors", () => {
  assert.deepEqual(parseEditedInput("  hello  ", "text"), { ok: true, value: "hello" });
  assert.equal(parseEditedInput("   ", "text").ok, false);
  assert.equal(parseEditedInput("x".repeat(4001), "text").ok, false);
  assert.deepEqual(parseEditedInput('{"a": 1}', "json"), { ok: true, value: { a: 1 } });
  const broken = parseEditedInput("{a: 1}", "json");
  assert.equal(broken.ok, false);
  assert.match(broken.ok ? "" : broken.error, /valid JSON/);
  const list = parseEditedInput("[1, 2]", "json");
  assert.match(list.ok ? "" : list.error, /JSON object/);
  assert.equal(parseEditedInput(JSON.stringify({ big: "x".repeat(17_000) }), "json").ok, false);
});

test("a run waiting for approval keeps its Cancel button even after a cancel was asked for", () => {
  assert.equal(showsStopping("running", true, {}), true);
  assert.equal(showsStopping("running", false, { done: true, message: "Stopping after the current step." }), true);
  assert.equal(showsStopping("running", false, { done: true, message: "Run cancelled." }), false);
  assert.equal(showsStopping("running", false, {}), false);
  // Parked after the cancel request: nothing is running, so the request can still be cancelled.
  assert.equal(showsStopping("waiting_approval", true, {}), false);
  assert.equal(showsStopping("waiting_approval", false, { done: true, message: "Stopping after the current step." }), false);
});
