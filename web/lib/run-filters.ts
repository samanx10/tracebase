/**
 * The runs list's filters as URL query (`/app/runs?agent=…&status=failed&q=vpn`) and as
 * the API query (`/runs?agent_id=…&status=failed&q=vpn`). Pure, so node can test it.
 */

import type { RunStatus } from "./runs.ts";

export const STATUS_FILTERS: { value: RunStatus; label: string }[] = [
  { value: "failed", label: "Failed" },
  { value: "succeeded", label: "Succeeded" },
  { value: "running", label: "Running" },
  { value: "queued", label: "Queued" },
  { value: "waiting_approval", label: "Needs review" },
  { value: "cancelled", label: "Cancelled" },
];

export type RunFilters = { agent: string | null; status: RunStatus[]; version: string | null; q: string | null };

const AGENT = /^agt_[0-9a-f]{12}$/;
const VERSION = /^ver_[0-9a-f]{12}$/;
const STATUSES = new Set(STATUS_FILTERS.map((s) => s.value));

type Params = Record<string, string | string[] | undefined>;

function one(value: string | string[] | undefined): string | null {
  return typeof value === "string" ? value : Array.isArray(value) ? (value[0] ?? null) : null;
}

/** What the page shows; anything malformed is dropped rather than sent on. */
export function parseFilters(params: Params): RunFilters {
  const agent = one(params.agent);
  const version = one(params.version);
  const q = one(params.q)?.trim().slice(0, 200) || null;
  const status = (one(params.status) ?? "")
    .split(",")
    .filter((s): s is RunStatus => STATUSES.has(s as RunStatus));
  return {
    agent: agent && AGENT.test(agent) ? agent : null,
    status: [...new Set(status)],
    // A version only makes sense within its agent.
    version: agent && AGENT.test(agent) && version && VERSION.test(version) ? version : null,
    q,
  };
}

export function apiQuery(filters: RunFilters, before?: string | null, limit = 25): string {
  const query = new URLSearchParams();
  if (filters.agent) query.set("agent_id", filters.agent);
  for (const s of filters.status) query.append("status", s);
  if (filters.version) query.set("version_id", filters.version);
  if (filters.q) query.set("q", filters.q);
  if (before) query.set("before", before);
  query.set("limit", String(limit));
  return `/runs?${query}`;
}

/** The page URL with one filter changed (null removes it). Changing the agent clears the version. */
export function pageHref(filters: RunFilters, change: Partial<RunFilters>): string {
  const next = { ...filters, ...change };
  if ("agent" in change && change.agent !== filters.agent) next.version = null;
  const query = new URLSearchParams();
  if (next.agent) query.set("agent", next.agent);
  if (next.status.length) query.set("status", next.status.join(","));
  if (next.version) query.set("version", next.version);
  if (next.q) query.set("q", next.q);
  const text = query.toString();
  return text ? `/app/runs?${text}` : "/app/runs";
}

export function toggleStatus(current: RunStatus[], value: RunStatus): RunStatus[] {
  return current.includes(value) ? current.filter((s) => s !== value) : [...current, value];
}
