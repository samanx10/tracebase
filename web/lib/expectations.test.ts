import assert from "node:assert/strict";
import { test } from "node:test";

import { describe, fromRows, isPath, parseValue, suggestRows, toRows } from "./expectations.ts";

test("paths use the API's JSONPath subset", () => {
  for (const ok of ["$", "$.a", "$.items[0].name", "$['due date']"]) assert.equal(isPath(ok), true, ok);
  for (const bad of ["a", "$.", "$..a", "$[x]", ".a"]) assert.equal(isPath(bad), false, bad);
});

test("typed values become JSON where they parse", () => {
  assert.equal(parseValue("5"), 5);
  assert.equal(parseValue("null"), null);
  assert.equal(parseValue('"5"'), "5");
  assert.equal(parseValue("INV-1"), "INV-1");
});

test("rows round-trip to checks and report the first problem", () => {
  const rows = [
    { path: "$.total", op: "equals" as const, value: "1240" },
    { path: "$.currency", op: "one_of" as const, value: "USD, EUR" },
    { path: "$.vendor", op: "contains" as const, value: "Northwind" },
    { path: "$.due_date", op: "exists" as const, value: "" },
    { path: "", op: "equals" as const, value: "" },
  ];
  const parsed = fromRows(rows);
  assert.deepEqual(parsed, {
    ok: true,
    checks: [
      { path: "$.total", op: "equals", value: 1240 },
      { path: "$.currency", op: "one_of", value: ["USD", "EUR"] },
      { path: "$.vendor", op: "contains", value: "Northwind" },
      { path: "$.due_date", op: "exists" },
    ],
  });
  if (parsed.ok) assert.deepEqual(toRows(parsed.checks), rows.slice(0, 4));
  assert.deepEqual(fromRows([{ path: "total", op: "equals", value: "1" }]).ok, false);
  assert.match((fromRows([{ path: "$.a", op: "equals", value: "" }]) as { error: string }).error, /value/);
});

test("expectations read as short lines", () => {
  assert.deepEqual(describe({ category: "network", must_call: ["search_runbooks"] }), [
    "category = network",
    "calls search_runbooks",
  ]);
  assert.deepEqual(describe({ checks: [{ path: "$", op: "exists" }], must_not_call: ["reset_password"] }), [
    "valid output",
    "never calls reset_password",
  ]);
});

test("suggestions come from the run's output", () => {
  assert.deepEqual(suggestRows({ invoice_number: "INV-1", total: 5, lines: [] }), [
    { path: "$.invoice_number", op: "equals", value: "INV-1" },
    { path: "$.total", op: "equals", value: "5" },
  ]);
  assert.deepEqual(suggestRows("The invoice is due soon"), [{ path: "$", op: "contains", value: "The invoice is" }]);
  assert.deepEqual(suggestRows(null), [{ path: "$", op: "exists", value: "" }]);
});
