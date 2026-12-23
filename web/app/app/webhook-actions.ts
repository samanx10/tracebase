"use server";

import { revalidatePath } from "next/cache";

import { apiDelete, apiPost, apiPut, type ApiResult } from "@/lib/api";
import { readWebhookForm, type WebhookEndpoint, type WebhookTestResult, type WebhookWithSecret, describeTest } from "@/lib/webhooks";
import { requireActionUser } from "@/lib/session";

/** Webhook endpoints (api/app/webhooks.py). Admins only; the API enforces it too. */

export type WebhookState = {
  error: string | null;
  done?: boolean;
  message?: string;
  /** Shown once, after create or rotate. */
  secret?: string;
  /** Which endpoint the secret or message is about. */
  endpointId?: string;
};

const ENDPOINT_ID = /^whk_[0-9a-f]{12}$/;
const field = (form: FormData, name: string) => String(form.get(name) ?? "").trim();

function failure(result: Extract<ApiResult<unknown>, { ok: false }>): WebhookState {
  if (result.code === "role_required" || result.code === "demo_read_only") {
    return { error: "Only workspace admins can change webhooks." };
  }
  if (result.code === "webhooks_disabled") {
    return { error: "This server can't sign webhooks yet. Its operator needs to set TRACEBASE_SECRETS_KEY." };
  }
  return { error: result.error };
}

function refresh() {
  revalidatePath("/app/settings");
}

export async function createWebhook(_prev: WebhookState, form: FormData): Promise<WebhookState> {
  const caller = await requireActionUser("/app/settings");
  if ("error" in caller) return { error: caller.error };
  const parsed = readWebhookForm({
    url: field(form, "url"),
    events: form.getAll("events").map(String),
    description: field(form, "description"),
  });
  if (!parsed.ok) return { error: parsed.error };
  const result = await apiPost<WebhookWithSecret>("/settings/webhooks", {
    url: parsed.url,
    events: parsed.events,
    description: parsed.description,
  });
  if (!result.ok) return failure(result);
  refresh();
  return { error: null, done: true, secret: result.data.secret, endpointId: result.data.id };
}

/** Saves the endpoint's URL, events, description and on/off state. */
export async function saveWebhook(_prev: WebhookState, form: FormData): Promise<WebhookState> {
  const caller = await requireActionUser("/app/settings");
  if ("error" in caller) return { error: caller.error };
  const id = field(form, "id");
  if (!ENDPOINT_ID.test(id)) return { error: "Unknown webhook." };
  const parsed = readWebhookForm({
    url: field(form, "url"),
    events: form.getAll("events").map(String),
    description: field(form, "description"),
  });
  if (!parsed.ok) return { error: parsed.error };
  const result = await apiPut<WebhookEndpoint>(`/settings/webhooks/${id}`, {
    url: parsed.url,
    events: parsed.events,
    description: parsed.description,
    enabled: field(form, "enabled") === "true",
  });
  if (!result.ok) return failure(result);
  refresh();
  return { error: null, done: true, endpointId: id, message: result.data.enabled ? "Sending events." : "Paused." };
}

export async function rotateWebhookSecret(_prev: WebhookState, form: FormData): Promise<WebhookState> {
  const caller = await requireActionUser("/app/settings");
  if ("error" in caller) return { error: caller.error };
  const id = field(form, "id");
  if (!ENDPOINT_ID.test(id)) return { error: "Unknown webhook." };
  const result = await apiPost<WebhookWithSecret>(`/settings/webhooks/${id}/rotate`);
  if (!result.ok) return failure(result);
  refresh();
  return { error: null, done: true, secret: result.data.secret, endpointId: id };
}

export async function deleteWebhook(_prev: WebhookState, form: FormData): Promise<WebhookState> {
  const caller = await requireActionUser("/app/settings");
  if ("error" in caller) return { error: caller.error };
  const id = field(form, "id");
  if (!ENDPOINT_ID.test(id)) return { error: "Unknown webhook." };
  const result = await apiDelete(`/settings/webhooks/${id}`);
  if (!result.ok) return failure(result);
  refresh();
  return { error: null, done: true, endpointId: id, message: "Webhook removed." };
}

export async function testWebhook(_prev: WebhookState, form: FormData): Promise<WebhookState> {
  const caller = await requireActionUser("/app/settings");
  if ("error" in caller) return { error: caller.error };
  const id = field(form, "id");
  if (!ENDPOINT_ID.test(id)) return { error: "Unknown webhook." };
  // The API waits for the endpoint (up to WEBHOOK_TIMEOUT_SECONDS, 10 s by default).
  const result = await apiPost<WebhookTestResult>(`/settings/webhooks/${id}/test`, undefined, 20_000);
  if (!result.ok) return failure(result);
  refresh();
  const message = describeTest(result.data);
  return result.data.ok ? { error: null, done: true, endpointId: id, message } : { error: message, endpointId: id };
}
