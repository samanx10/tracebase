import assert from "node:assert/strict";
import { test } from "node:test";

import { countRows, detectFormat, parseCsv, precheck, templateCsv, templateJsonl, toCsv } from "./case-import.ts";

test("CSV: quotes, doubled quotes, newlines in cells, CRLF and a BOM", () => {
  const text = '\ufeffname,input\r\n"A, b","He said ""hi""\nthen left"\r\nC,plain\n\n';
  assert.deepEqual(parseCsv(text), [
    ["name", "input"],
    ["A, b", 'He said "hi"\nthen left'],
    ["C", "plain"],
  ]);
  assert.throws(() => parseCsv('a,"open'), /never closed/);
  assert.deepEqual(parseCsv(toCsv([["x,y", 'q"'], ["1", "2"]])), [["x,y", 'q"'], ["1", "2"]]);
});

test("formats are recognised from the file name or the content", () => {
  assert.equal(detectFormat("anything", "cases.JSONL"), "jsonl");
  assert.equal(detectFormat("anything", "cases.csv"), "csv");
  assert.equal(detectFormat('{"input": "a"}\n{"input": "b"}'), "jsonl");
  assert.equal(detectFormat("name,input\nA,b"), "csv");
  assert.equal(detectFormat('"input",name\nb,A'), "csv");
  assert.equal(detectFormat("printer jammed\nwifi slow"), "lines");
});

test("rows are counted the way the API counts them", () => {
  assert.equal(countRows("name,input\nA,b\nC,d\n", "csv"), 2);
  assert.equal(countRows("a\n\nb\n", "lines"), 2);
  assert.equal(countRows('a,"x', "csv"), null);
  assert.equal(precheck("", "lines"), "Nothing to import yet.");
  assert.equal(precheck("input\n", "csv"), "The CSV has a header but no rows.");
  assert.match(precheck(Array.from({ length: 501 }, (_, i) => `t${i}`).join("\n"), "lines") ?? "", /at most 500/);
  assert.equal(precheck("ok", "lines"), null);
});

test("templates match the agent's contract", () => {
  const triage = parseCsv(templateCsv("triage"));
  assert.deepEqual(triage[0], ["name", "input", "expected_category", "must_call", "must_not_call"]);
  const json = parseCsv(templateCsv("json", { properties: { invoice_number: {}, "due date": {} } }));
  assert.deepEqual(json[0], ["name", "input", "$.invoice_number", "$['due date']"]);
  assert.equal(parseCsv(templateCsv("text"))[0][2], "expectations");
  for (const preset of ["triage", "text", "json"] as const) {
    for (const line of templateJsonl(preset).trim().split("\n")) assert.equal(typeof JSON.parse(line), "object");
  }
  // The JSONL template names the same schema fields as the CSV one.
  const [row] = templateJsonl("json", { properties: { invoice_number: {}, "due date": {} } }).trim().split("\n");
  assert.deepEqual(JSON.parse(row).expectations.checks, [
    { path: "$.invoice_number", op: "exists" },
    { path: "$['due date']", op: "exists" },
  ]);
  // Without a schema, one placeholder field, as before.
  assert.deepEqual(JSON.parse(templateJsonl("json", null)).expectations.checks, [{ path: "$.field", op: "exists" }]);
});
