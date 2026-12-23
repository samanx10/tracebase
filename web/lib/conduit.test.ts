import assert from "node:assert/strict";
import { test } from "node:test";

import {
  conduitApprovalHref,
  conduitAuditHref,
  conduitDecisionLabel,
  connectionFromHash,
  healthLine,
  healthProblem,
  isConduitTool,
  modelToolName,
  parseConnectionString,
  repeatsHealth,
  toolLabel,
  withdrawLabel,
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
    "http://localhost:3001/app/approvals?call=a3342795-e64b",
  );
  // The id is query-encoded, so nothing in it can change the path or add parameters.
  assert.equal(
    conduitApprovalHref("http://localhost:3001", "a&b=c/../x"),
    "http://localhost:3001/app/approvals?call=a%26b%3Dc%2F..%2Fx",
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
  assert.equal(conduitDecisionLabel("pending"), "Held in Conduit");
  assert.equal(conduitDecisionLabel("denied"), "Rejected in Conduit");
});

// ---------------------------------------------------------------- Phase 8 W9


const encode = (value: unknown, pad = false) => {
  const b64 = Buffer.from(JSON.stringify(value), "utf8").toString("base64url");
  return "conduit-connect:v1:" + (pad ? b64 + "=".repeat((4 - (b64.length % 4)) % 4) : b64);
};

const FIELDS = {
  gateway_url: "https://conduit.example.com",
  web_url: "https://app.conduit.example.com",
  client_id: "agt_0123",
  client_secret: "cs_secret_1234",
};

test("connection strings parse in the browser, padded or not, alone or in a deep link", () => {
  for (const raw of [
    encode(FIELDS),
    `  ${encode(FIELDS, true)}\n`,
    `https://tracebase.example/app/settings#conduit=${encode(FIELDS)}`,
    `https://tracebase.example/app/settings#conduit=${encodeURIComponent(encode(FIELDS))}`,
  ]) {
    const out = parseConnectionString(raw);
    assert.ok(out.ok, raw);
    assert.deepEqual(out.ok && out.fields, FIELDS);
  }
  // A web URL that isn't http(s) is dropped, not trusted.
  const noWeb = parseConnectionString(encode({ ...FIELDS, web_url: "javascript:alert(1)" }));
  assert.ok(noWeb.ok && noWeb.fields.web_url === null);
  // Non-ASCII survives the round trip.
  const utf = parseConnectionString(encode({ ...FIELDS, client_id: "agent-é" }));
  assert.ok(utf.ok && utf.fields.client_id === "agent-é");
});

test("broken connection strings say what is wrong", () => {
  const cases: [string, RegExp][] = [
    ["", /Paste/],
    ["hello", /isn't a Conduit connection string/],
    ["conduit-connect:v2:abc", /newer Conduit/],
    ["conduit-connect:v1:!!!", /incomplete/],
    [encode(FIELDS).slice(0, 40), /incomplete/],
    [encode({ ...FIELDS, gateway_url: "ftp://x" }), /gateway URL/],
    [encode({ ...FIELDS, client_id: "" }), /client ID/],
    [encode({ ...FIELDS, client_secret: "short" }), /client secret/],
  ];
  for (const [raw, says] of cases) {
    const out = parseConnectionString(raw);
    assert.ok(!out.ok, raw);
    assert.match(!out.ok ? out.error : "", says);
  }
});

test("the #conduit= fragment is found among other fragment parts", () => {
  assert.equal(connectionFromHash("#conduit=conduit-connect:v1:abc"), "conduit-connect:v1:abc");
  assert.equal(connectionFromHash("#x=1&conduit=conduit-connect%3Av1%3Aabc"), "conduit-connect:v1:abc");
  assert.equal(connectionFromHash("#conduit"), null);
  assert.equal(connectionFromHash("#conduit="), null);
  assert.equal(connectionFromHash(""), null);
});

test("health reads as one honest line", () => {
  const now = Date.parse("2026-12-23T12:00:00Z");
  assert.deepEqual(healthLine(undefined, now), { text: "Connected · not checked yet", tone: "muted" });
  assert.deepEqual(
    healthLine(
      {
        state: "failing",
        checked_at: "2026-12-23T11:57:00Z",
        ok_at: "2026-12-23T10:00:00Z",
        error: { code: "conduit_auth_failed", message: "Conduit refused" },
      },
      now,
    ),
    { text: "Connected · credentials rejected 3 min ago", tone: "warn" },
  );
  assert.equal(
    healthLine({ state: "ok", checked_at: "2026-12-23T11:59:30Z", ok_at: "2026-12-23T11:59:30Z", error: null }, now).text,
    "Connected · working, checked just now",
  );
});

test("withdraw states read in plain words", () => {
  assert.equal(withdrawLabel(null, null), null);
  assert.equal(withdrawLabel("done", null)?.tone, "ok");
  assert.match(withdrawLabel("done", "It was already rejected in Conduit.")?.text ?? "", /already rejected/);
  assert.match(withdrawLabel("failed", "Conduit had already approved this call")?.text ?? "", /already approved/);
  assert.equal(withdrawLabel("pending", null)?.tone, "muted");
  assert.equal(conduitDecisionLabel("rejected"), "Rejected in Conduit");
  assert.equal(conduitDecisionLabel("denied"), "Rejected in Conduit");
  assert.equal(conduitDecisionLabel("withdrawn"), "Withdrawn in Conduit");
});

test("a failing connection has a clock-free sentence for forms", () => {
  assert.equal(healthProblem(null), null);
  assert.equal(healthProblem({ state: "ok", checked_at: null, ok_at: null, error: null }), null);
  assert.equal(
    healthProblem({ state: "failing", checked_at: null, ok_at: null, error: { code: "conduit_auth_failed", message: "x" } }),
    "Conduit's last check failed: credentials rejected.",
  );
});

test("a failed test isn't printed again when the health line already says it", () => {
  const failing = {
    state: "failing" as const,
    checked_at: "2026-12-24T10:00:00Z",
    ok_at: null,
    error: { code: "conduit_unreachable", message: "Can't reach Conduit at http://localhost:8001/mcp (ConnectError)." },
  };
  assert.equal(repeatsHealth("Can't reach Conduit at http://localhost:8001/mcp (ConnectError).", failing), true);
  assert.equal(repeatsHealth("Can't reach Conduit at http://localhost:8001/mcp (ConnectError)", failing), true);
  // Something the health line doesn't say is shown.
  assert.equal(repeatsHealth("Only workspace admins can change the Conduit connection.", failing), false);
  assert.equal(repeatsHealth("Can't reach Conduit.", { state: "ok", checked_at: null, ok_at: null, error: null }), false);
  assert.equal(repeatsHealth(null, failing), false);
  assert.equal(repeatsHealth("x", null), false);
});
