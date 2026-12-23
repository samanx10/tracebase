/**
 * Case expectations as people read and edit them (contract K5): the triage shorthand
 * (a category) or JSON-path checks, plus required and forbidden tools. Pure, so node
 * can test it; components/app/ExpectationEditor.tsx edits them.
 */

import type { Check, CheckOp, Expectations } from "./release.ts";

export const OPS: { op: CheckOp; label: string }[] = [
  { op: "equals", label: "equals" },
  { op: "contains", label: "contains" },
  { op: "one_of", label: "is one of" },
  { op: "exists", label: "exists" },
];

/** A check as the editor holds it: the value as typed. */
export type CheckRow = { path: string; op: CheckOp; value: string };

const PATH = /^\$(\.[A-Za-z_][A-Za-z0-9_-]*|\[\d{1,6}\]|\[(['"]).{1,100}?\2\])*$/;

export function isPath(path: string): boolean {
  return PATH.test(path.trim());
}

/** Typed text as a JSON value: numbers, true/false/null and quoted strings parse; anything else is a string. */
export function parseValue(text: string): unknown {
  const trimmed = text.trim();
  if (trimmed === "") return "";
  try {
    return JSON.parse(trimmed);
  } catch {
    return text;
  }
}

export function formatValue(value: unknown): string {
  return typeof value === "string" ? value : JSON.stringify(value);
}

export function toRows(checks: Check[] | undefined): CheckRow[] {
  return (checks ?? []).map((c) => ({
    path: c.path,
    op: c.op,
    value: c.op === "exists" ? "" : c.op === "one_of" && Array.isArray(c.value) ? c.value.map(formatValue).join(", ") : formatValue(c.value),
  }));
}

/** Rows back to checks, or the first problem in plain words. */
export function fromRows(rows: CheckRow[]): { ok: true; checks: Check[] } | { ok: false; error: string } {
  const checks: Check[] = [];
  for (const [i, row] of rows.entries()) {
    const n = i + 1;
    const path = row.path.trim();
    if (!path && !row.value.trim()) continue;
    if (!isPath(path)) return { ok: false, error: `Check ${n}: a path looks like $.field or $.items[0].` };
    if (row.op === "exists") {
      checks.push({ path, op: "exists" });
    } else if (row.op === "one_of") {
      const values = row.value.split(",").map((v) => v.trim()).filter(Boolean).map(parseValue);
      if (!values.length) return { ok: false, error: `Check ${n}: list the allowed values, separated by commas.` };
      checks.push({ path, op: "one_of", value: values });
    } else {
      if (row.value === "") return { ok: false, error: `Check ${n}: enter the value to compare with.` };
      checks.push({ path, op: row.op, value: row.op === "contains" ? row.value : parseValue(row.value) });
    }
  }
  if (checks.length > 20) return { ok: false, error: "Use at most 20 checks." };
  return { ok: true, checks };
}

/** One line per rule, for case lists and eval pages. */
export function describe(expected: Expectations | null | undefined): string[] {
  if (!expected) return [];
  const out: string[] = [];
  if (expected.category) out.push(`category = ${expected.category}`);
  for (const c of expected.checks ?? []) {
    const label = OPS.find((o) => o.op === c.op)?.label ?? c.op;
    if (c.op === "exists") out.push(c.path === "$" ? "valid output" : `${c.path} exists`);
    else if (c.op === "one_of" && Array.isArray(c.value)) out.push(`${c.path} ${label} ${c.value.map(formatValue).join(", ")}`);
    else out.push(`${c.path} ${label} ${formatValue(c.value)}`);
  }
  for (const t of expected.must_call ?? []) out.push(`calls ${t}`);
  for (const t of expected.must_not_call ?? []) out.push(`never calls ${t}`);
  return out;
}

/** Check rows to start from for a run's output: one equals per top-level field. */
export function suggestRows(output: unknown, limit = 4): CheckRow[] {
  if (typeof output === "string") return [{ path: "$", op: "contains", value: output.split(/\s+/).slice(0, 3).join(" ") }];
  if (!output || typeof output !== "object" || Array.isArray(output)) return [{ path: "$", op: "exists", value: "" }];
  return Object.entries(output as Record<string, unknown>)
    .filter(([key, value]) => /^[A-Za-z_][A-Za-z0-9_-]*$/.test(key) && (value === null || typeof value !== "object"))
    .slice(0, limit)
    .map(([key, value]) => ({ path: `$.${key}`, op: "equals" as const, value: formatValue(value) }));
}
