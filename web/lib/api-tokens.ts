/**
 * Project API tokens (tbk_...): for CI and scripts that call the Tracebase API without a
 * browser session. Created by admins in Settings; the API is api/app/api_tokens.py.
 */

export type TokenScope = "read" | "runs:write" | "evals:write" | "admin";

export const TOKEN_SCOPES: { value: TokenScope; label: string; detail: string }[] = [
  { value: "read", label: "Read", detail: "Agents, runs, traces, evals and metrics." },
  { value: "runs:write", label: "Start runs", detail: "Start, cancel and rerun runs." },
  {
    value: "evals:write",
    label: "Evals and versions",
    detail: "New versions, cases and evals. Promote when Release access lets members.",
  },
  { value: "admin", label: "Admin", detail: "Everything above, plus agents and workspace settings." },
];

export function isTokenScope(value: string): value is TokenScope {
  return TOKEN_SCOPES.some((s) => s.value === value);
}

export type ApiToken = {
  id: string;
  name: string;
  scopes: TokenScope[];
  prefix: string;
  created_by: string;
  created_at: string;
  expires_at: string | null;
  last_used_at: string | null;
  revoked_at: string | null;
  revoked_by: string | null;
  status: "active" | "expired" | "revoked";
};

export type ApiTokensResponse = { tokens: ApiToken[] };
export type CreatedToken = ApiToken & { token: string };

/** Expiry choices in days; "never" maps to null. The API allows 1 to 365. */
export const EXPIRY_CHOICES = [
  { value: "30", label: "30 days" },
  { value: "90", label: "90 days" },
  { value: "365", label: "1 year" },
  { value: "never", label: "Never" },
] as const;

export const DEFAULT_EXPIRY = "90";

/** The form's expiry value as days, null for never, or undefined when it isn't a choice. */
export function parseExpiry(value: string): number | null | undefined {
  if (value === "never") return null;
  if (!EXPIRY_CHOICES.some((c) => c.value === value)) return undefined;
  return Number(value);
}

/** A token name as the API stores it: whitespace collapsed, 1 to 80 characters. */
export function tidyTokenName(value: string): string | null {
  const name = value.trim().replace(/\s+/g, " ");
  return name.length >= 1 && name.length <= 80 ? name : null;
}

/**
 * The scopes as the API stores them, in canonical order and without repeats, or null
 * when none (or an unknown one) is chosen.
 */
export function normalizeScopes(values: string[]): TokenScope[] | null {
  if (values.length === 0 || !values.every(isTokenScope)) return null;
  return TOKEN_SCOPES.map((s) => s.value).filter((s) => values.includes(s));
}

/** A first request to try with a new token, in bash. */
export function curlExample(apiUrl: string, token: string): string {
  const base = apiUrl.replace(/\/+$/, "");
  return [`export TRACEBASE_TOKEN='${token}'`, `curl -sS -H "Authorization: Bearer $TRACEBASE_TOKEN" ${base}/agents`].join(
    "\n",
  );
}
