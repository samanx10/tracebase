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
  };
};

export type ConduitConnection =
  | { connected: false; enabled: boolean }
  | {
      connected: true;
      enabled: boolean;
      url: string;
      web_url: string | null;
      client_id: string;
      secret_last4: string;
      set_by_you: boolean;
      updated_at: string;
    };

export type ConduitTestResult = { ok: true; tools: (ToolInfo & { remote_name: string })[] };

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

/** Conduit's Approvals page, scrolled to the held call. */
export function conduitApprovalHref(webUrl: string | null, callId: string): string | null {
  const base = origin(webUrl);
  return base ? `${base}/app/approvals#call-${encodeURIComponent(callId)}` : null;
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
      return "Awaiting approval in Conduit";
    case "approved":
      return "Approved in Conduit";
    case "denied":
      return "Rejected in Conduit";
    case "expired":
      return "Expired in Conduit";
    case "cancelled":
      return "Run cancelled in Tracebase";
    default:
      return decision;
  }
}
