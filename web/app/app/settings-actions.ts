"use server";

import { revalidatePath } from "next/cache";

import { apiDelete, apiPost, apiPut, type ApiResult } from "@/lib/api";
import {
  isKeyProvider,
  type KeyScope,
  type KeySummary,
  MODEL_ID_PATTERN,
  parseSpendCap,
  type SpendResponse,
  type VerifyResult,
} from "@/lib/models";
import type { ReleaseAccess } from "@/lib/roles";
import { requireActionUser } from "@/lib/session";

export type SettingsState = {
  error: string | null;
  done?: boolean;
  message?: string;
  /** saveModelKey: the check run right after saving (null when it couldn't run). */
  verify?: VerifyResult | null;
  /** The key's provider and scope, when `verify` is set. */
  saved?: { provider: string; scope: KeyScope };
};

const field = (form: FormData, name: string) => String(form.get(name) ?? "").trim();
const isScope = (value: string): value is KeyScope => value === "workspace" || value === "personal";

/** The API's message, with a hint where the code says what to do next. */
function failure(result: Extract<ApiResult<unknown>, { ok: false }>): SettingsState {
  if (result.code === "demo_read_only") return { error: "Demo sessions are read-only here. Sign in to add your own key." };
  if (result.code === "byok_disabled") return { error: "This server can't store model keys yet. Its operator needs to set TRACEBASE_SECRETS_KEY." };
  return { error: result.error };
}

function refresh() {
  // Keys change what the version form and runs can use across the app.
  revalidatePath("/app", "layout");
}

export async function saveModelKey(_prev: SettingsState, form: FormData): Promise<SettingsState> {
  const caller = await requireActionUser("/app/settings");
  if ("error" in caller) return { error: caller.error };
  const provider = field(form, "provider");
  const scope = field(form, "scope");
  const key = field(form, "key");
  const baseUrl = field(form, "base_url");
  if (!isKeyProvider(provider)) return { error: "Unknown provider." };
  if (!isScope(scope)) return { error: "Choose who can use this key: the workspace or just you." };
  if (key.length < 8 || /\s/.test(key)) return { error: "Paste the whole key: at least 8 characters, no spaces." };
  if (baseUrl && provider !== "openai") return { error: "Only OpenAI-compatible keys take a base URL." };

  const model = field(form, "model");
  if (model && !MODEL_ID_PATTERN.test(model)) return { error: "That model id has characters a provider won't accept." };

  const result = await apiPut<KeySummary>(`/settings/model-keys/${provider}`, {
    key,
    scope,
    base_url: baseUrl || null,
  });
  if (!result.ok) return failure(result);
  refresh();
  const saved = `Saved. Only the last four characters (${result.data.last4}) are shown from now on.`;
  // Check it straight away (one tiny call billed to the key), so a typo shows now rather
  // than when a run fails. A compatible endpoint needs a model id it actually serves.
  if (baseUrl && !model) {
    return { error: null, done: true, message: `${saved} Verify it with a model id this endpoint serves.`, verify: null };
  }
  const query = new URLSearchParams({ scope, ...(model ? { model } : {}) });
  const check = await apiPost<VerifyResult>(`/settings/model-keys/${provider}/verify?${query}`, undefined, 40_000);
  return {
    error: null,
    done: true,
    message: saved,
    verify: check.ok ? check.data : null,
    saved: { provider, scope },
  };
}

export async function clearModelKey(_prev: SettingsState, form: FormData): Promise<SettingsState> {
  const caller = await requireActionUser("/app/settings");
  if ("error" in caller) return { error: caller.error };
  const provider = field(form, "provider");
  const scope = field(form, "scope");
  if (!isKeyProvider(provider) || !isScope(scope)) return { error: "Unknown key." };
  const result = await apiDelete(`/settings/model-keys/${provider}?scope=${scope}`);
  if (!result.ok && result.code !== "key_not_found") return failure(result);
  refresh();
  return { error: null, done: true };
}

export type VerifyState = { error: string | null; result?: VerifyResult };

export async function verifyModelKey(_prev: VerifyState, form: FormData): Promise<VerifyState> {
  const caller = await requireActionUser("/app/settings");
  if ("error" in caller) return { error: caller.error };
  const provider = field(form, "provider");
  const scope = field(form, "scope");
  const model = field(form, "model");
  if (!isKeyProvider(provider) || !isScope(scope)) return { error: "Unknown key." };
  if (model && !MODEL_ID_PATTERN.test(model)) return { error: "That model id has characters a provider won't accept." };
  const query = new URLSearchParams({ scope, ...(model ? { model } : {}) });
  const result = await apiPost<VerifyResult>(`/settings/model-keys/${provider}/verify?${query}`, undefined, 40_000);
  if (!result.ok) {
    if (result.code === "key_not_found") return { error: "That key was cleared. Refresh the page." };
    return failure(result);
  }
  return { error: null, result: result.data };
}

export async function saveSpendCap(_prev: SettingsState, form: FormData): Promise<SettingsState> {
  const caller = await requireActionUser("/app/settings");
  if ("error" in caller) return { error: caller.error };
  const remove = field(form, "intent") === "remove";
  const parsed = remove ? { cap: null } : parseSpendCap(field(form, "cap"));
  if (!parsed) return { error: "Enter an amount in dollars above 0 and up to 100,000, with at most two decimals." };
  const result = await apiPut<SpendResponse>("/settings/spend", { daily_spend_cap_usd: parsed.cap });
  if (!result.ok) return failure(result);
  revalidatePath("/app/settings");
  return { error: null, done: true, message: parsed.cap === null ? "No cap. Paid turns are not limited by Tracebase." : "Cap saved." };
}

// ---------------------------------------------------------------- release access

export async function saveReleaseAccess(_prev: SettingsState, form: FormData): Promise<SettingsState> {
  const caller = await requireActionUser("/app/settings");
  if ("error" in caller) return { error: caller.error };
  const allowed = form.get("members_may_promote") === "on";
  const result = await apiPut<ReleaseAccess>("/settings/release-access", { members_may_promote: allowed });
  if (!result.ok) return failure(result);
  // Promote and roll back buttons across the app read this.
  refresh();
  return {
    error: null,
    done: true,
    message: allowed ? "Saved. Members can now promote and roll back." : "Saved. Only admins can promote and roll back.",
  };
}
