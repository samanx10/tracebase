"use server";

import { redirect } from "next/navigation";

import { apiPost } from "@/lib/api";
import type { Agent } from "@/lib/runs";
import { requireUser } from "@/lib/session";

export type ActionState = { error: string | null; done?: boolean };

export async function loadSampleAgent(): Promise<void> {
  await requireUser("/app");
  const result = await apiPost<Agent>("/agents/sample");
  // On failure, /app shows the API state itself; nothing to add here.
  redirect(result.ok ? "/app" : "/app?error=sample");
}

const AGENT_ID = /^agt_[0-9a-f]{12}$/;

export async function startRun(_prev: ActionState, formData: FormData): Promise<ActionState> {
  await requireUser("/app");
  const agentId = String(formData.get("agentId") ?? "");
  const ticket = String(formData.get("ticket") ?? "").trim();
  if (!AGENT_ID.test(agentId)) return { error: "Unknown agent." };
  if (!ticket) return { error: "Describe the ticket first." };
  if (ticket.length > 4000) return { error: "Keep the ticket under 4,000 characters." };

  const result = await apiPost<{ id: string }>(`/agents/${agentId}/runs`, { ticket });
  if (!result.ok) return { error: result.error };
  redirect(`/app/runs/${result.data.id}`);
}
