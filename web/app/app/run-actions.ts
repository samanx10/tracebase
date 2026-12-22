"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { apiPost } from "@/lib/api";
import type { Agent } from "@/lib/runs";
import { requireActionUser, requireUser } from "@/lib/session";

export type ActionState = { error: string | null; done?: boolean };

export async function loadSampleAgent(): Promise<void> {
  await requireUser("/app");
  const result = await apiPost<Agent>("/agents/sample");
  // On failure, /app shows the API state itself; nothing to add here.
  if (result.ok) revalidatePath("/app", "layout");
  redirect(result.ok ? "/app" : "/app?error=sample");
}

const AGENT_ID = /^agt_[0-9a-f]{12}$/;

export async function startRun(_prev: ActionState, formData: FormData): Promise<ActionState> {
  const caller = await requireActionUser("/app");
  if ("error" in caller) return { error: caller.error };
  const agentId = String(formData.get("agentId") ?? "");
  const ticket = String(formData.get("ticket") ?? "").trim();
  if (!AGENT_ID.test(agentId)) return { error: "Unknown agent." };
  if (!ticket) return { error: "Describe the ticket first." };
  if (ticket.length > 4000) return { error: "Keep the ticket under 4,000 characters." };

  const result = await apiPost<{ id: string }>(`/agents/${agentId}/runs`, { ticket });
  if (!result.ok) return { error: result.error };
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
