"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { apiDelete, apiPost } from "@/lib/api";
import { modelToolName } from "@/lib/conduit";
import { parseModelRef } from "@/lib/models";
import { CATEGORIES, type Category } from "@/lib/release";
import { requireActionUser } from "@/lib/session";

import type { ActionState } from "./run-actions";

// Ids are checked here too, so nothing user-typed lands in an API path unvalidated.
const AGENT_ID = /^agt_[0-9a-f]{12}$/;
const RUN_ID = /^run_[0-9a-f]{12}$/;
const VERSION_ID = /^ver_[0-9a-f]{12}$/;
const EVAL_ID = /^evr_[0-9a-f]{12}$/;

const field = (form: FormData, name: string) => String(form.get(name) ?? "").trim();

/** F6: a run becomes a regression case with the category a correct answer has. */
export async function saveCase(_prev: ActionState, form: FormData): Promise<ActionState> {
  const agentId = field(form, "agentId");
  const runId = field(form, "runId");
  const category = field(form, "category") as Category;
  const caller = await requireActionUser(`/app/runs/${runId}`);
  if ("error" in caller) return { error: caller.error };
  if (!AGENT_ID.test(agentId) || !RUN_ID.test(runId)) return { error: "Unknown run." };
  if (!CATEGORIES.includes(category)) return { error: "Pick a category." };

  const required = form.getAll("required").map(String);
  const forbidden = field(form, "forbidden").split(",").map((name) => modelToolName(name.trim())).filter(Boolean);
  if (forbidden.length > 10 || forbidden.some((name) => !/^[a-zA-Z0-9_.-]{1,100}$/.test(name))) {
    return { error: "Enter up to ten comma-separated tool names." };
  }
  if (forbidden.some((name) => required.includes(name))) {
    return { error: "A tool cannot be both required and forbidden." };
  }
  const result = await apiPost(`/agents/${agentId}/cases`, {
    run_id: runId,
    expected_category: category,
    must_call: required,
    must_not_call: forbidden,
  });
  if (!result.ok) return { error: result.error };
  revalidatePath(`/app/runs/${runId}`);
  revalidatePath(`/app/agents/${agentId}`);
  return { error: null, done: true };
}

/** F7: a new immutable version. It isn't live until it passes an eval and is promoted. */
export async function createVersion(_prev: ActionState, form: FormData): Promise<ActionState> {
  const agentId = field(form, "agentId");
  const caller = await requireActionUser(`/app/agents/${agentId}`);
  if ("error" in caller) return { error: caller.error };
  if (!AGENT_ID.test(agentId)) return { error: "Unknown agent." };
  const systemPrompt = field(form, "systemPrompt").replace(/\r\n?/g, "\n");
  const model = field(form, "model");
  const maxSteps = Number(field(form, "maxSteps"));
  const tools = form.getAll("tools").map(String);
  if (!systemPrompt) return { error: "The prompt can't be empty." };
  if (!model.includes(":") || !parseModelRef(model)) {
    return { error: "Pick a provider and enter a model id (letters, digits and . _ : / @ + -)." };
  }
  if (!Number.isInteger(maxSteps) || maxSteps < 1 || maxSteps > 20) {
    return { error: "Max steps must be between 1 and 20." };
  }

  const result = await apiPost(`/agents/${agentId}/versions`, {
    system_prompt: systemPrompt,
    model,
    tools,
    max_steps: maxSteps,
  });
  if (!result.ok) return { error: result.error };
  revalidatePath(`/app/agents/${agentId}`);
  return { error: null, done: true };
}

/** F8: eval a candidate against the live version. Lands on the eval page. */
export async function startEval(_prev: ActionState, form: FormData): Promise<ActionState> {
  const agentId = field(form, "agentId");
  const versionId = field(form, "versionId");
  const caller = await requireActionUser(`/app/agents/${agentId}`);
  if ("error" in caller) return { error: caller.error };
  if (!AGENT_ID.test(agentId) || !VERSION_ID.test(versionId)) return { error: "Unknown version." };

  const result = await apiPost<{ id: string }>(`/agents/${agentId}/evals`, {
    candidate_version_id: versionId,
    use_cache: field(form, "fresh") !== "true",
  });
  if (!result.ok) return { error: result.error };
  redirect(`/app/evals/${result.data.id}`);
}

/** F10: flip the live pointer to a candidate that passed the gate. */
export async function promote(_prev: ActionState, form: FormData): Promise<ActionState> {
  const agentId = field(form, "agentId");
  const evalId = field(form, "evalId");
  const caller = await requireActionUser(`/app/evals/${evalId}`);
  if ("error" in caller) return { error: caller.error };
  if (!AGENT_ID.test(agentId) || !EVAL_ID.test(evalId)) return { error: "Unknown eval." };

  const result = await apiPost(`/agents/${agentId}/promote`, { eval_id: evalId });
  if (!result.ok) return { error: result.error };
  revalidatePath("/app", "layout");
  redirect(`/app/agents/${agentId}`);
}

/** F10: undo the promotion that made the current version live. */
export async function rollback(_prev: ActionState, form: FormData): Promise<ActionState> {
  const agentId = field(form, "agentId");
  const caller = await requireActionUser(`/app/agents/${agentId}`);
  if ("error" in caller) return { error: caller.error };
  if (!AGENT_ID.test(agentId)) return { error: "Unknown agent." };

  const expected = field(form, "expected_live_version_id");
  if (!VERSION_ID.test(expected)) return { error: "Refresh to check the live version." };
  const result = await apiPost(`/agents/${agentId}/rollback`, { expected_live_version_id: expected });
  if (!result.ok) return { error: result.error };
  revalidatePath("/app", "layout");
  revalidatePath(`/app/agents/${agentId}`);
  return { error: null, done: true };
}


export async function removeCase(_prev: ActionState, form: FormData): Promise<ActionState> {
  const agentId = field(form, "agentId");
  const caseId = field(form, "caseId");
  const caller = await requireActionUser(`/app/agents/${agentId}`);
  if ("error" in caller) return { error: caller.error };
  if (!AGENT_ID.test(agentId) || !/^case_[0-9a-f]{12}$/.test(caseId)) return { error: "Unknown case." };
  const result = await apiDelete(`/agents/${agentId}/cases/${caseId}`);
  if (!result.ok) return { error: result.error };
  revalidatePath(`/app/agents/${agentId}`);
  revalidatePath("/app/runs", "layout");
  revalidatePath("/app/evals", "layout");
  return { error: null, done: true };
}
