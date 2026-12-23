import assert from "node:assert/strict";
import { test } from "node:test";

import {
  formatCompact,
  formatCost,
  formatDuration,
  formatRate,
  formatRelative,
  formatScore,
  formatTimestamp,
  plural,
} from "./format.ts";

test("durations: ms, seconds, then minutes", () => {
  assert.equal(formatDuration(220), "220 ms");
  assert.equal(formatDuration(1420), "1.42 s");
  assert.equal(formatDuration(64_000), "1m 04s");
});

test("cost: zero is $0, tiny keeps 4 significant digits, unknown stays unknown", () => {
  assert.equal(formatCost(0), "$0");
  assert.equal(formatCost(0.0042), "$0.0042");
  assert.equal(formatCost(0.000123456), "$0.0001235");
  assert.equal(formatCost(1.2749), "$1.27");
  assert.equal(formatCost(null), "unknown");
});

test("rates: few samples read as counts, not percentages", () => {
  assert.equal(formatRate(2, 2), "2 of 2");
  assert.equal(formatRate(0, 0), "—");
  assert.equal(formatRate(93, 100), "93%");
  assert.equal(formatRate(994, 1000), "99.4%");
  assert.equal(formatRate(20, 20), "100%");
});

test("compact counts only from 10k", () => {
  assert.equal(formatCompact(1206), "1,206");
  assert.equal(formatCompact(12_400), "12.4k");
  assert.equal(formatCompact(2_000_000), "2M");
});

test("scores, plurals, timestamps", () => {
  assert.equal(formatScore(0.825), "0.82");
  assert.equal(formatScore(null), "—");
  assert.equal(plural(1, "case"), "1 case");
  assert.equal(plural(2, "case"), "2 cases");
  assert.equal(formatTimestamp("2026-12-01T16:47:12.123Z"), "2026-12-01 16:47 UTC");
});

test("relative time", () => {
  const now = Date.parse("2026-12-01T12:00:00Z");
  assert.equal(formatRelative("2026-12-01T11:59:58Z", now), "now");
  assert.equal(formatRelative("2026-12-01T11:59:18Z", now), "42s ago");
  assert.equal(formatRelative("2026-12-01T11:57:00Z", now), "3m ago");
  assert.equal(formatRelative("2026-12-01T07:00:00Z", now), "5h ago");
  assert.equal(formatRelative("2026-11-28T07:00:00Z", now), "Nov 28");
});

test("countdowns and ages", async () => {
  const { formatAge, formatCountdown } = await import("./format.ts");
  const now = Date.parse("2026-12-23T12:00:00Z");
  assert.equal(formatCountdown("2026-12-23T12:00:30Z", now), "in 30s");
  assert.equal(formatCountdown("2026-12-23T12:15:00Z", now), "in 15m");
  assert.equal(formatCountdown("2026-12-23T15:00:00Z", now), "in 3h");
  assert.equal(formatCountdown("2026-12-25T12:00:00Z", now), "in 2d");
  assert.equal(formatCountdown("2026-12-23T11:00:00Z", now), "expired");
  assert.equal(formatAge("2026-12-23T11:59:15Z", now), "45s");
  assert.equal(formatAge("2026-12-23T08:55:00Z", now), "3h 5m");
  assert.equal(formatAge("2026-12-21T08:00:00Z", now), "2d 4h");
});
