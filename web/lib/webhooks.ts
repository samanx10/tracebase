/**
 * Webhook shapes and copy (api/app/webhooks.py, api/app/notify.py). Kept free of
 * server-only imports so it can be unit tested.
 */

export const WEBHOOK_EVENTS = ["eval.finished", "approval.requested", "run.failed"] as const;
export type WebhookEvent = (typeof WEBHOOK_EVENTS)[number];

export const EVENT_LABEL: Record<WebhookEvent, { title: string; hint: string }> = {
  "eval.finished": { title: "Eval finished", hint: "A verdict, an error or a cancel, with scores and reasons." },
  "approval.requested": { title: "Approval requested", hint: "A run is waiting for someone to review a tool call." },
  "run.failed": { title: "Run failed", hint: "A run (not an eval trial) ended with an error." },
};

export type WebhookEndpoint = {
  id: string;
  url: string;
  description: string | null;
  events: WebhookEvent[];
  enabled: boolean;
  secret_last4: string;
  created_by: string;
  created_at: string;
  updated_at: string;
  last_attempt_at: string | null;
  last_status: number | null;
  last_error: string | null;
};

export type WebhooksResponse = {
  /** False when the server has no TRACEBASE_SECRETS_KEY to seal signing secrets. */
  enabled: boolean;
  events: WebhookEvent[];
  endpoints: WebhookEndpoint[];
};

/** Returned once, on create and on rotate. */
export type WebhookWithSecret = WebhookEndpoint & { secret: string };

export type WebhookTestResult = { ok: boolean; status: number | null; error: string | null };

export function isWebhookEvent(value: string): value is WebhookEvent {
  return (WEBHOOK_EVENTS as readonly string[]).includes(value);
}

export type WebhookForm =
  | { ok: true; url: string; events: WebhookEvent[]; description: string | null }
  | { ok: false; error: string };

/** The add/edit form, checked before it reaches the API (which checks again). */
export function readWebhookForm(input: { url: string; events: string[]; description?: string }): WebhookForm {
  const url = input.url.trim();
  let parsed: URL;
  try {
    parsed = new URL(url);
  } catch {
    return { ok: false, error: "Enter the full URL, starting with https://." };
  }
  if (parsed.protocol !== "https:" && parsed.protocol !== "http:") {
    return { ok: false, error: "The URL must start with https://." };
  }
  if (parsed.username || parsed.password) return { ok: false, error: "Leave credentials out of the URL." };
  if (url.length > 500) return { ok: false, error: "Keep the URL under 500 characters." };
  const events = [...new Set(input.events)].filter(isWebhookEvent);
  if (events.length === 0) return { ok: false, error: "Pick at least one event to send." };
  const description = (input.description ?? "").replace(/\s+/g, " ").trim();
  if (description.length > 200) return { ok: false, error: "Keep the description under 200 characters." };
  return { ok: true, url, events: WEBHOOK_EVENTS.filter((e) => events.includes(e)), description: description || null };
}

/** One line on the endpoint's latest delivery, for the list. */
export function lastDelivery(endpoint: Pick<WebhookEndpoint, "last_attempt_at" | "last_status" | "last_error">): {
  tone: "pass" | "fail" | "none";
  text: string;
} {
  if (!endpoint.last_attempt_at) return { tone: "none", text: "Nothing sent yet" };
  if (!endpoint.last_error) return { tone: "pass", text: `Delivered (${endpoint.last_status ?? "ok"})` };
  return { tone: "fail", text: endpoint.last_error };
}

/** The result of "Send test", as a sentence. */
export function describeTest(result: WebhookTestResult): string {
  if (result.ok) return `Test event delivered. The endpoint answered ${result.status}.`;
  return result.error ?? "The test event wasn't delivered.";
}

/** How a receiver checks the signature; shown under the secret. */
export const SIGNATURE_HELP =
  "Each request has X-Tracebase-Signature: t=<unix time>,v1=<HMAC-SHA256 of \"t.body\" with this secret>. Reject old t values, and de-duplicate on X-Tracebase-Delivery.";
