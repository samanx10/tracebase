"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { apiPost } from "@/lib/api";
import type { Agent } from "@/lib/runs";
import { requireActionUser, requireUser } from "@/lib/session";
import { parseRunInput } from "@/lib/templates";

/** `code` lets a form branch on the API's reason (model_key_missing links to Settings). */
export type ActionState = { error: string | null; done?: boolean; code?: string | null };

export async function loadSampleAgent(): Promise<void> {
  await requireUser("/app");
  const result = await apiPost<Agent>("/agents/sample");
  // On failure, /app shows the API state itself; nothing to add here.
  if (result.ok) revalidatePath("/app", "layout");
  redirect(result.ok ? `/app/agents/${result.data.id}?run=prefill` : "/app?error=sample");
}

const AGENT_ID = /^agt_[0-9a-f]{12}$/;
const VERSION_ID = /^ver_[0-9a-f]{12}$/;
// The form sends a fresh UUID per submit, so a double click or a retried request makes one run.
const IDEMPOTENCY_KEY = /^[!-~]{1,200}$/;

export async function startRun(_prev: ActionState, formData: FormData): Promise<ActionState> {
  const caller = await requireActionUser("/app");
  if ("error" in caller) return { error: caller.error };
  const agentId = String(formData.get("agentId") ?? "");
  const versionId = String(formData.get("versionId") ?? "");
  const key = String(formData.get("idempotencyKey") ?? "");
  const mode = formData.get("mode") === "json" ? "json" : "text";
  if (!AGENT_ID.test(agentId)) return { error: "Unknown agent." };
  if (versionId && !VERSION_ID.test(versionId)) return { error: "Unknown version." };
  const parsed = parseRunInput(String(formData.get("input") ?? ""), mode);
  if (!parsed.ok) return { error: parsed.error };

  const result = await apiPost<{ id: string }>(
    `/agents/${agentId}/runs`,
    { input: parsed.value, ...(versionId ? { version_id: versionId } : {}) },
    undefined,
    IDEMPOTENCY_KEY.test(key) ? { "Idempotency-Key": key } : {},
  );
  if (!result.ok) return { error: result.error, code: result.code };
  redirect(`/app/runs/${result.data.id}`);
}

export async function reviewRequest(_prev: ActionState, data: FormData): Promise<ActionState> {
  const caller = await requireActionUser("/app");
  if ("error" in caller) return { error: caller.error };
  const run = String(data.get("run"));
  const request = String(data.get("request"));
  const decision = String(data.get("decision"));
  if (!/^run_[0-9a-f]{12}$/.test(run) || !/^apr_[0-9a-f]{12}$/.test(request)
    || !["approved", "denied", "cancelled"].includes(decision)) {
    return { error: "Invalid request. Refresh the run and try again." };
  }
  const result = await apiPost(`/runs/${run}/approvals/${request}`, { decision });
  if (!result.ok && result.status !== 409) {
    return { error: `${result.error}. Refresh the run to check the decision.` };
  }
  revalidatePath("/app");
  revalidatePath(`/app/runs/${run}`);
  return { error: result.ok ? null : result.error, done: true };
}
