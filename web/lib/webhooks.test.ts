import assert from "node:assert/strict";
import { test } from "node:test";

import { describeTest, isWebhookEvent, lastDelivery, readWebhookForm, WEBHOOK_EVENTS } from "./webhooks.ts";

test("the three events are the API's", () => {
  assert.deepEqual([...WEBHOOK_EVENTS], ["eval.finished", "approval.requested", "run.failed"]);
  assert.equal(isWebhookEvent("run.failed"), true);
  assert.equal(isWebhookEvent("run.won"), false);
});

test("the form needs a URL and an event", () => {
  assert.deepEqual(
    readWebhookForm({ url: " https://hooks.example.com/tb ", events: ["run.failed", "eval.finished", "run.failed"], description: "  CI   alerts " }),
    { ok: true, url: "https://hooks.example.com/tb", events: ["eval.finished", "run.failed"], description: "CI alerts" },
  );
  assert.equal(readWebhookForm({ url: "hooks.example.com", events: ["run.failed"] }).ok, false);
  assert.equal(readWebhookForm({ url: "ftp://example.com", events: ["run.failed"] }).ok, false);
  assert.equal(readWebhookForm({ url: "https://user:pw@example.com", events: ["run.failed"] }).ok, false);
  const none = readWebhookForm({ url: "https://example.com", events: ["nope"] });
  assert.match(none.ok ? "" : none.error, /at least one event/);
  assert.deepEqual(readWebhookForm({ url: "https://example.com", events: ["run.failed"], description: "" }), {
    ok: true,
    url: "https://example.com",
    events: ["run.failed"],
    description: null,
  });
});

test("the last delivery reads as one line", () => {
  assert.deepEqual(lastDelivery({ last_attempt_at: null, last_status: null, last_error: null }), {
    tone: "none",
    text: "Nothing sent yet",
  });
  assert.deepEqual(lastDelivery({ last_attempt_at: "2026-12-23T10:00:00Z", last_status: 200, last_error: null }), {
    tone: "pass",
    text: "Delivered (200)",
  });
  assert.equal(
    lastDelivery({ last_attempt_at: "2026-12-23T10:00:00Z", last_status: 503, last_error: "The endpoint answered 503." }).tone,
    "fail",
  );
});

test("a test result reads as a sentence", () => {
  assert.equal(describeTest({ ok: true, status: 204, error: null }), "Test event delivered. The endpoint answered 204.");
  assert.equal(describeTest({ ok: false, status: 401, error: "The endpoint answered 401." }), "The endpoint answered 401.");
  assert.equal(describeTest({ ok: false, status: null, error: null }), "The test event wasn't delivered.");
});
