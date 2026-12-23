"use server";

import { revalidatePath } from "next/cache";

import { apiDelete, apiPost } from "@/lib/api";
import { type CreatedToken, normalizeScopes, parseExpiry, tidyTokenName } from "@/lib/api-tokens";
import { requireActionUser } from "@/lib/session";

export type CreateTokenState = { error: string | null; created?: CreatedToken };
export type RevokeTokenState = { error: string | null; done?: boolean };

export async function createApiToken(_prev: CreateTokenState, form: FormData): Promise<CreateTokenState> {
  const caller = await requireActionUser("/app/settings");
  if ("error" in caller) return { error: caller.error };
  const name = tidyTokenName(String(form.get("name") ?? ""));
  if (!name) return { error: "Name the token (up to 80 characters), for example after the repo or job that uses it." };
  const scopes = normalizeScopes(form.getAll("scopes").map(String));
  if (!scopes) return { error: "Choose at least one scope." };
  const expires = parseExpiry(String(form.get("expires") ?? ""));
  if (expires === undefined) return { error: "Choose when the token expires." };

  const result = await apiPost<CreatedToken>("/settings/api-tokens", { name, scopes, expires_in_days: expires });
  if (!result.ok) {
    if (result.code === "role_required" || result.code === "demo_read_only") {
      return { error: "Only workspace admins can create API tokens." };
    }
    return { error: result.error };
  }
  revalidatePath("/app/settings");
  return { error: null, created: result.data };
}

export async function revokeApiToken(_prev: RevokeTokenState, form: FormData): Promise<RevokeTokenState> {
  const caller = await requireActionUser("/app/settings");
  if ("error" in caller) return { error: caller.error };
  const id = String(form.get("id") ?? "");
  if (!/^[0-9a-f]{16}$/.test(id)) return { error: "Unknown token." };
  const result = await apiDelete(`/settings/api-tokens/${id}`);
  if (!result.ok && result.code !== "token_not_found") return { error: result.error };
  revalidatePath("/app/settings");
  return { error: null, done: true };
}
