import assert from "node:assert/strict";
import { test } from "node:test";

import {
  conduitApprovalHref,
  conduitAuditHref,
  conduitDecisionLabel,
  isConduitTool,
  modelToolName,
  toolLabel,
} from "./conduit.ts";

test("model-facing names read as dotted Conduit tools", () => {
  assert.equal(toolLabel("conduit__search_documents"), "conduit.search_documents");
  assert.equal(toolLabel("tool.conduit__reset_password"), "tool.conduit.reset_password");
  assert.equal(toolLabel("search_runbooks"), "search_runbooks");
  assert.equal(toolLabel("tool.search_runbooks"), "tool.search_runbooks");
  assert.ok(isConduitTool("conduit.reset_password") && isConduitTool("conduit__reset_password"));
  assert.ok(!isConduitTool("reset_password"));
  assert.equal(modelToolName("conduit.reset_password"), "conduit__reset_password");
  assert.equal(modelToolName("reset_password"), "reset_password");
});

test("links go to the Conduit web origin, never anywhere else", () => {
  assert.equal(
    conduitApprovalHref("http://localhost:3001/", "a3342795-e64b"),
    "http://localhost:3001/app/approvals#call-a3342795-e64b",
  );
  assert.equal(
    conduitAuditHref("https://conduit.example.com", "run_0123456789ab"),
    "https://conduit.example.com/app/audit?trace_id=run_0123456789ab",
  );
  assert.equal(conduitAuditHref(null, "run_x"), null);
  assert.equal(conduitAuditHref("javascript:alert(1)", "run_x"), null);
  assert.equal(conduitApprovalHref("not a url", "c"), null);
});

test("decisions are attributed to Conduit", () => {
  assert.equal(conduitDecisionLabel("pending"), "Awaiting approval in Conduit");
  assert.equal(conduitDecisionLabel("denied"), "Rejected in Conduit");
});
