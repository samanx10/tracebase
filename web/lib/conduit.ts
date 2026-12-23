/**
 * Conduit as a tool source (Phase 5). Versions list Conduit tools as `conduit.<tool>`;
 * models, spans, cases and approvals use `conduit__<tool>`, because model providers
 * reject dots in tool names. People always see the dotted form.
 */

export type ToolRisk = "low" | "high";

export type ToolInfo = {
  name: string;
  description: string;
  risk: ToolRisk;
  source: "tracebase" | "conduit";
};

export type ToolsResponse = {
  tools: ToolInfo[];
  conduit: {
    connected: boolean;
    tools: ToolInfo[];
    error: { code: string; message: string } | null;
    web_url: string | null;
    /** Which connection the tools came from: the agent's own or the workspace's. */
    identity?: "agent" | "workspace" | null;
    health?: ConduitHealth | null;
  };
};

/** A connection's health: ok when the last check worked, failing with the error otherwise. */
export type ConduitHealth = {
  state: "ok" | "failing" | "unchecked";
  checked_at: string | null;
  ok_at: string | null;
  error: { code: string; message: string } | null;
};

export type ConnectedConduit = {
  connected: true;
  enabled: boolean;
  url: string;
  web_url: string | null;
  client_id: string;
  secret_last4: string;
  set_by_you: boolean;
  updated_at: string;
  /** Set when this is one agent's own Conduit identity. */
  agent_id: string | null;
  health: ConduitHealth;
  /** What disconnecting would touch (workspace connection only). */
  affected?: { held_runs: number; agents: string[] };
};

export type ConduitConnection = { connected: false; enabled: boolean } | ConnectedConduit;

export type ConduitTestResult = {
  ok: true;
  tools: (ToolInfo & { remote_name: string })[];
  health?: ConduitHealth;
};

/** GET /agents/{id}/conduit: which Conduit identity the agent's calls use. */
export type AgentConduit = {
  enabled: boolean;
  effective: "agent" | "workspace" | "none";
  uses_conduit?: boolean;
  own: { connected: false } | (ConnectedConduit & { held_runs: number });
  workspace?: ConduitConnection | { connected: false };
};

/** GET /agents/{id}/conduit/drift: the live version's frozen Conduit specs against today's. */
export type ConduitDrift = {
  uses_conduit: boolean;
  changed: boolean;
  live_version?: number;
  refreshable?: boolean;
  tools: { name: string; change: "same" | "changed" | "added" | "not_granted"; fields?: string[] }[];
};

// ---------------------------------------------------------------- connection strings

/** What Conduit's "Copy connection string" encodes (contract K4 / A11). */
export type ConnectionFields = {
  gateway_url: string;
  web_url: string | null;
  client_id: string;
  client_secret: string;
};

export const CONNECTION_PREFIX = "conduit-connect:v1:";

function base64UrlDecode(value: string): string {
  const b64 = value.replace(/-/g, "+").replace(/_/g, "/");
  const padded = b64 + "=".repeat((4 - (b64.length % 4)) % 4);
  const binary = atob(padded);
  const bytes = Uint8Array.from(binary, (c) => c.charCodeAt(0));
  return new TextDecoder("utf-8", { fatal: true }).decode(bytes);
}

const isHttpUrl = (value: unknown): value is string => {
  if (typeof value !== "string") return false;
  try {
    const url = new URL(value);
    return url.protocol === "http:" || url.protocol === "https:";
  } catch {
    return false;
  }
};

/**
 * Parses a connection string in the browser (it carries the client secret, which never
 * goes through a server until the form is saved). Accepts surrounding whitespace, a
 * whole deep link (`…#conduit=<string>`), and padded or unpadded base64url.
 */
export function parseConnectionString(raw: string): { ok: true; fields: ConnectionFields } | { ok: false; error: string } {
  let value = raw.trim();
  const marker = value.indexOf("#conduit=");
  if (marker >= 0) value = value.slice(marker + "#conduit=".length);
  try {
    value = decodeURIComponent(value);
  } catch {
    // not percent-encoded: use as is
  }
  value = value.trim();
  if (!value) return { ok: false, error: "Paste the connection string from Conduit." };
  if (!value.startsWith(CONNECTION_PREFIX)) {
    if (value.startsWith("conduit-connect:")) {
      return { ok: false, error: "This connection string is from a newer Conduit. Update Tracebase, or enter the fields by hand." };
    }
    return { ok: false, error: "That isn't a Conduit connection string. It starts with conduit-connect:v1:" };
  }
  let data: unknown;
  try {
    data = JSON.parse(base64UrlDecode(value.slice(CONNECTION_PREFIX.length)));
  } catch {
    return { ok: false, error: "The connection string is incomplete. Copy it again from Conduit, all of it." };
  }
  if (!data || typeof data !== "object") return { ok: false, error: "The connection string is incomplete. Copy it again from Conduit." };
  const d = data as Record<string, unknown>;
  if (!isHttpUrl(d.gateway_url)) return { ok: false, error: "The connection string has no gateway URL." };
  if (typeof d.client_id !== "string" || !d.client_id.trim()) return { ok: false, error: "The connection string has no client ID." };
  if (typeof d.client_secret !== "string" || d.client_secret.trim().length < 8) {
    return { ok: false, error: "The connection string has no client secret." };
  }
  return {
    ok: true,
    fields: {
      gateway_url: d.gateway_url.trim(),
      web_url: isHttpUrl(d.web_url) ? d.web_url.trim() : null,
      client_id: d.client_id.trim(),
      client_secret: d.client_secret.trim(),
    },
  };
}

/** The connection string in a `#conduit=` deep link (Conduit's "Open in Tracebase"), if any. */
export function connectionFromHash(hash: string): string | null {
  const match = /(?:^#|&)conduit=([^&]*)/.exec(hash);
  if (!match || !match[1]) return null;
  try {
    return decodeURIComponent(match[1]);
  } catch {
    return match[1];
  }
}

// ---------------------------------------------------------------- health

const ERROR_PHRASE: Record<string, string> = {
  conduit_auth_failed: "credentials rejected",
  conduit_not_gateway: "not a Conduit gateway",
  conduit_protocol: "unexpected answer",
  conduit_blocked: "address refused",
  conduit_unreachable: "unreachable",
  conduit_rate_limited: "rate limited",
  conduit_secret_unreadable: "secret unreadable",
};

/** "Connected · credentials rejected 3m ago", "Connected · checked 5m ago", "Connected · not checked yet". */
export function healthLine(health: ConduitHealth | undefined, now: number): { text: string; tone: "ok" | "warn" | "muted" } {
  if (!health || health.state === "unchecked") return { text: "Connected · not checked yet", tone: "muted" };
  if (health.state === "failing" && health.error) {
    const what = ERROR_PHRASE[health.error.code] ?? "last check failed";
    const when = health.checked_at ? ` ${formatAgo(health.checked_at, now)}` : "";
    return { text: `Connected · ${what}${when}`, tone: "warn" };
  }
  const when = health.ok_at ? ` ${formatAgo(health.ok_at, now)}` : "";
  return { text: `Connected · working${when ? `, checked${when}` : ""}`, tone: "ok" };
}

/**
 * Whether a failed test's message only repeats what the health line already shows
 * (the test records its failure there), so the form needn't print it twice.
 */
export function repeatsHealth(error: string | null | undefined, health: ConduitHealth | null | undefined): boolean {
  if (!error || !health || health.state !== "failing" || !health.error) return false;
  const plain = (text: string) => text.trim().replace(/\.$/, "");
  return plain(error) === plain(health.error.message);
}

/** One sentence for a failing connection, without a clock: "Conduit's last check failed: credentials rejected." */
export function healthProblem(health: ConduitHealth | null | undefined): string | null {
  if (!health || health.state !== "failing" || !health.error) return null;
  return `Conduit's last check failed: ${ERROR_PHRASE[health.error.code] ?? health.error.message}.`;
}

function formatAgo(iso: string, now: number): string {
  const seconds = Math.max(0, Math.round((now - Date.parse(iso)) / 1000));
  if (seconds < 60) return "just now";
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min ago`;
  if (seconds < 86_400) return `${Math.floor(seconds / 3600)} h ago`;
  return `${Math.floor(seconds / 86_400)} d ago`;
}

/** The form field a save error belongs to (the API names it), for inline messages. */
export type ConduitField = "url" | "web_url" | "client_id" | "client_secret";
export const isConduitField = (value: unknown): value is ConduitField =>
  value === "url" || value === "web_url" || value === "client_id" || value === "client_secret";

const MODEL_PREFIX = "conduit__";

export const isConduitTool = (name: string) => name.startsWith("conduit.") || name.startsWith(MODEL_PREFIX);

/** `conduit__search_documents` (or `tool.conduit__…`) → `conduit.search_documents`. */
export function toolLabel(name: string): string {
  return name.replace(/(^|\.)conduit__/, "$1conduit.");
}

/** What a person types (`conduit.reset_password`) → the name runs record (`conduit__reset_password`). */
export function modelToolName(name: string): string {
  return name.replace(/^conduit\./, MODEL_PREFIX);
}

function origin(webUrl: string | null): string | null {
  if (!webUrl) return null;
  try {
    const url = new URL(webUrl);
    return url.protocol === "http:" || url.protocol === "https:" ? url.origin + url.pathname.replace(/\/$/, "") : null;
  } catch {
    return null;
  }
}

/**
 * Conduit's Approvals page showing just this call, wherever it now is: still
 * pending, or decided, expired or withdrawn (Conduit's `?call=` deep link, the
 * one its own notifications use). A `#call-` fragment only scrolled the pending
 * list, so a withdrawn or decided call landed on a page without it.
 */
export function conduitApprovalHref(webUrl: string | null, callId: string): string | null {
  const base = origin(webUrl);
  return base ? `${base}/app/approvals?${new URLSearchParams({ call: callId })}` : null;
}

/** Conduit's audit log filtered to one Tracebase run (its id is the trace id). */
export function conduitAuditHref(webUrl: string | null, traceId: string): string | null {
  const base = origin(webUrl);
  return base ? `${base}/app/audit?${new URLSearchParams({ trace_id: traceId })}` : null;
}

/** What a Tracebase person sees for a Conduit hold's decision (Conduit decides, never Tracebase). */
export function conduitDecisionLabel(decision: string): string {
  switch (decision) {
    case "pending":
      return "Held in Conduit";
    case "approved":
      return "Approved in Conduit";
    case "rejected":
    case "denied": // stored before Phase 8
      return "Rejected in Conduit";
    case "expired":
      return "Expired in Conduit";
    case "withdrawn":
      return "Withdrawn in Conduit";
    case "cancelled":
      return "Run cancelled in Tracebase";
    case "disconnected":
      return "Conduit disconnected";
    default:
      return decision;
  }
}

export type WithdrawState = "pending" | "done" | "failed" | null;

/** Where withdrawing a cancelled run's hold stands, in Conduit's words. */
export function withdrawLabel(state: WithdrawState, detail: string | null): { text: string; tone: "ok" | "warn" | "muted" } | null {
  switch (state) {
    case "done":
      return { text: detail ? `Withdrawn: ${detail}` : "Withdrawn in Conduit. Nobody can approve it now.", tone: "ok" };
    case "pending":
      return { text: "Withdrawing in Conduit… Tracebase keeps trying until Conduit confirms.", tone: "muted" };
    case "failed":
      return { text: detail ?? "Couldn't withdraw it in Conduit. Reject it there.", tone: "warn" };
    default:
      return null;
  }
}
