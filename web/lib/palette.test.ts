import assert from "node:assert/strict";
import { test } from "node:test";

import { CHORD_MS, chordStep, GO_KEYS, isTypingTarget, NAVIGATION, SETTINGS } from "./palette.ts";

test("g then a letter goes to its page", () => {
  const first = chordStep(null, "g", 1000);
  assert.equal(first.href, null);
  assert.deepEqual(chordStep(first.chord, "o", 1100), { chord: null, href: "/app" });
  assert.equal(chordStep(first.chord, "R", 1100).href, "/app/runs");
  assert.equal(chordStep(first.chord, "m", 1100).href, "/app/metrics");
  assert.equal(chordStep(first.chord, "s", 1100).href, "/app/settings");
});

test("too slow, unknown letters and stray keys do nothing", () => {
  const first = chordStep(null, "g", 1000);
  assert.equal(chordStep(first.chord, "o", 1000 + CHORD_MS + 1).href, null);
  assert.deepEqual(chordStep(first.chord, "x", 1100), { chord: null, href: null });
  assert.equal(chordStep(null, "o", 1000).href, null);
  // "g g o" still works: the second g restarts the chord.
  const again = chordStep(first.chord, "g", 1100);
  assert.equal(chordStep(again.chord, "o", 1200).href, "/app");
});

test("typing in fields is not a shortcut", () => {
  assert.equal(isTypingTarget({ tagName: "INPUT" }), true);
  assert.equal(isTypingTarget({ tagName: "TEXTAREA" }), true);
  assert.equal(isTypingTarget({ tagName: "DIV", isContentEditable: true }), true);
  assert.equal(isTypingTarget({ tagName: "BUTTON" }), false);
  assert.equal(isTypingTarget(null), false);
});

test("every shortcut is listed, and settings links point at real anchors", () => {
  for (const href of Object.values(GO_KEYS)) assert.ok(NAVIGATION.some((n) => n.href === href), href);
  for (const link of SETTINGS) assert.match(link.href, /^\/app\/settings#[a-z-]+$/);
});
