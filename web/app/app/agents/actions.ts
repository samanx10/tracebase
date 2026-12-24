"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import type { ActionState } from "@/app/app/run-actions";
import { apiPatch, apiPost } from "@/lib/api";
import { parseModelRef } from "@/lib/models";
import type { Agent } from "@/lib/runs";
import { requireActionUser } from "@/lib/session";
import { parseRunInput } from "@/lib/templates";

const AGENT_ID = /^agt_[0-9a-f]{12}$/;
const TEMPLATE = /^[a-z0-9][a-z0-9-]{0,62}$/;

const field = (form: FormData, name: string) => String(form.get(name) ?? "").trim();

/** "New agent": the template's first version with the person's name, model and tools. */
export async function createAgent(_prev: ActionState, form: FormData): Promise<ActionState> {
  const caller = await requireActionUser("/app/agents/new");
  if ("error" in caller) return { error: caller.error };
  const name = field(form, "name");
  const template = field(form, "template");
  const model = field(form, "model");
  const tools = form.getAll("tools").map(String);
  if (!name) return { error: "Give the agent a name." };
  if (name.length > 80) return { error: "Keep the name under 80 characters." };
  if (!TEMPLATE.test(template)) return { error: "Choose a template." };
  if (!parseModelRef(model)) return { error: "Pick a provider and enter a model id." };

  const result = await apiPost<Agent>("/agents", {
    name,
    template,
    model,
    tools,
    starter_cases: form.get("starterCases") === "on",
  });
  if (!result.ok) return { error: result.error };
  revalidatePath("/app", "layout");
  redirect(`/app/agents/${result.data.id}?run=prefill&created=1`);
}

export type AgentChange = "rename" | "archive" | "restore" | "sample" | "policy";

/** Rename, archive, restore, sample input or release policy: one PATCH each. */
export async function updateAgent(_prev: ActionState, form: FormData): Promise<ActionState> {
  const agentId = field(form, "agentId");
  const caller = await requireActionUser(`/app/agents/${agentId}`);
  if ("error" in caller) return { error: caller.error };
  if (!AGENT_ID.test(agentId)) return { error: "Unknown agent." };
  const change = field(form, "change") as AgentChange;
  let body: Record<string, unknown>;
  switch (change) {
    case "rename": {
      const name = field(form, "name");
      if (!name) return { error: "An agent needs a name." };
      if (name.length > 80) return { error: "Keep the name under 80 characters." };
      body = { name };
      break;
    }
    case "archive":
      body = { archived: true };
      break;
    case "restore":
      body = { archived: false };
      break;
    case "sample": {
      const text = String(form.get("sample") ?? "");
      if (!text.trim()) {
        body = { sample_input: null };
        break;
      }
      const parsed = parseRunInput(text, field(form, "mode") === "json" ? "json" : "text");
      if (!parsed.ok) return { error: parsed.error };
      body = { sample_input: parsed.value };
      break;
    }
    case "policy": {
      const trials = Number(field(form, "trials"));
      const tolerance = Number(field(form, "tolerance")) / 100;
      if (![1, 3, 5].includes(trials)) return { error: "Choose 1, 3 or 5 trials." };
      if (!Number.isFinite(tolerance) || tolerance < 0 || tolerance > 0.5) {
        return { error: "Tolerance is between 0 and 50 points." };
      }
      // Empty means no limit, which the API takes as null.
      const cost = field(form, "cost");
      const costLimit = cost === "" ? null : Number(cost) / 100;
      if (costLimit !== null && !(costLimit >= 0 && costLimit <= 10)) {
        return { error: "The cost increase limit is between 0 and 1000%, or empty for no limit." };
      }
      body = {
        release_policy: {
          trials,
          tolerance: Math.round(tolerance * 1000) / 1000,
          max_cost_increase: costLimit === null ? null : Math.round(costLimit * 10_000) / 10_000,
        },
      };
      break;
    }
    default:
      return { error: "Unknown change." };
  }
  const result = await apiPatch<Agent>(`/agents/${agentId}`, body);
  if (!result.ok) return { error: result.error };
  revalidatePath("/app", "layout");
  revalidatePath(`/app/agents/${agentId}`);
  return { error: null, done: true };
}
