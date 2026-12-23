"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { apiDelete, apiPatch, apiPost } from "@/lib/api";
import { modelToolName } from "@/lib/conduit";
import { fromRows, type CheckRow } from "@/lib/expectations";
import { parseModelRef } from "@/lib/models";
import { CATEGORIES, type Category, type EvalCase, type ImportReport } from "@/lib/release";
import { requireActionUser } from "@/lib/session";

import type { ActionState } from "./run-actions";

// Ids are checked here too, so nothing user-typed lands in an API path unvalidated.
const AGENT_ID = /^agt_[0-9a-f]{12}$/;
const RUN_ID = /^run_[0-9a-f]{12}$/;
const VERSION_ID = /^ver_[0-9a-f]{12}$/;
const EVAL_ID = /^evr_[0-9a-f]{12}$/;
const CASE_ID = /^case_[0-9a-f]{12}$/;
const TOOL = /^[a-zA-Z0-9_.-]{1,100}$/;
const IDEMPOTENCY_KEY = /^[!-~]{1,200}$/;

const field = (form: FormData, name: string) => String(form.get(name) ?? "").trim();

function idempotency(form: FormData): Record<string, string> {
  const key = field(form, "idempotencyKey");
  return IDEMPOTENCY_KEY.test(key) ? { "Idempotency-Key": key } : {};
}

function toolList(form: FormData, name: string): string[] | { error: string } {
  const names = form.getAll(name).flatMap((v) => String(v).split(",")).map((n) => modelToolName(n.trim())).filter(Boolean);
  const unique = [...new Set(names)];
  if (unique.length > 10 || unique.some((n) => !TOOL.test(n))) return { error: "Choose up to ten tools." };
  return unique;
}

/**
 * What a correct answer looks like, from the case form: the category (triage agents)
 * or JSON-path check rows (sent as JSON), plus required and forbidden tools.
 */
function expectationBody(form: FormData): Record<string, unknown> | { error: string } {
  const required = toolList(form, "required");
  if ("error" in required) return required;
  const forbidden = toolList(form, "forbidden");
  if ("error" in forbidden) return forbidden;
  if (forbidden.some((name) => required.includes(name))) {
    return { error: "A tool cannot be both required and forbidden." };
  }
  const body: Record<string, unknown> = { must_call: required, must_not_call: forbidden };
  if (form.has("checks")) {
    let rows: CheckRow[];
    try {
      rows = JSON.parse(field(form, "checks")) as CheckRow[];
    } catch {
      return { error: "Couldn't read the checks. Reload and try again." };
    }
    const parsed = fromRows(Array.isArray(rows) ? rows : []);
    if (!parsed.ok) return { error: parsed.error };
    if (!parsed.checks.length && !required.length && !forbidden.length) {
      return { error: "Add a check or a tool rule, so the case can fail." };
    }
    body.expectations = { checks: parsed.checks };
  } else {
    const category = field(form, "category") as Category;
    if (!CATEGORIES.includes(category)) return { error: "Choose the correct category." };
    body.expected_category = category;
  }
  return body;
}

/** F6: a run becomes a regression case with what a correct answer says. */
export async function saveCase(_prev: ActionState, form: FormData): Promise<ActionState> {
  const agentId = field(form, "agentId");
  const runId = field(form, "runId");
  const caller = await requireActionUser(`/app/runs/${runId}`);
  if ("error" in caller) return { error: caller.error };
  if (!AGENT_ID.test(agentId) || !RUN_ID.test(runId)) return { error: "Unknown run." };
  const expectation = expectationBody(form);
  if ("error" in expectation) return { error: expectation.error as string };
  const name = field(form, "name");
  if (name.length > 120) return { error: "Keep the name under 120 characters." };

  const result = await apiPost(`/agents/${agentId}/cases`, {
    run_id: runId,
    ...expectation,
    ...(name ? { name } : {}),
    input_only: form.get("inputOnly") === "true",
  });
  if (!result.ok) return { error: result.error, code: result.code };
  revalidatePath(`/app/runs/${runId}`);
  revalidatePath(`/app/agents/${agentId}`);
  return { error: null, done: true };
}

/** Rename a case or change what it expects. Gates that included it go stale. */
export async function updateCase(_prev: ActionState, form: FormData): Promise<ActionState> {
  const agentId = field(form, "agentId");
  const caseId = field(form, "caseId");
  const caller = await requireActionUser(`/app/agents/${agentId}`);
  if ("error" in caller) return { error: caller.error };
  if (!AGENT_ID.test(agentId) || !CASE_ID.test(caseId)) return { error: "Unknown case." };
  const name = field(form, "name");
  if (!name || name.length > 120) return { error: "A case needs a name of up to 120 characters." };
  const expectation = expectationBody(form);
  if ("error" in expectation) return { error: expectation.error as string };
  const result = await apiPatch<EvalCase & { staled_evals: number }>(`/agents/${agentId}/cases/${caseId}`, {
    name,
    ...expectation,
  });
  if (!result.ok) return { error: result.error };
  revalidatePath(`/app/agents/${agentId}`);
  revalidatePath("/app/evals", "layout");
  return { error: null, done: true };
}

export type ImportState = ActionState & { report?: ImportReport | null };

/** Bulk import. `dryRun` checks every row and saves nothing; the sheet shows the report. */
export async function importCases(_prev: ImportState, form: FormData): Promise<ImportState> {
  const agentId = field(form, "agentId");
  const caller = await requireActionUser(`/app/agents/${agentId}`);
  if ("error" in caller) return { error: caller.error };
  if (!AGENT_ID.test(agentId)) return { error: "Unknown agent." };
  const format = field(form, "format");
  if (!["jsonl", "csv", "lines"].includes(format)) return { error: "Choose a format." };
  const content = String(form.get("content") ?? "");
  if (!content.trim()) return { error: "Nothing to import yet." };
  const body: Record<string, unknown> = { format, content, dry_run: form.get("dryRun") === "true" };
  if (format === "lines") {
    const category = field(form, "category");
    if (category) {
      if (!CATEGORIES.includes(category as Category)) return { error: "Choose a category." };
      body.expected_category = category;
    }
  }
  const result = await apiPost<ImportReport>(`/agents/${agentId}/cases/import`, body, 30_000);
  if (!result.ok) return { error: result.error };
  if (!result.data.dry_run && result.data.created) revalidatePath(`/app/agents/${agentId}`);
  return { error: null, done: !result.data.dry_run, report: result.data };
}

/** Parses the version form. Returns the API body or the first problem. */
function versionBody(form: FormData): Record<string, unknown> | { error: string } {
  const systemPrompt = field(form, "systemPrompt").replace(/\r\n?/g, "\n");
  const model = field(form, "model");
  const maxSteps = Number(field(form, "maxSteps"));
  const tools = form.getAll("tools").map(String);
  const preset = field(form, "outputPreset") || "triage";
  const base = field(form, "baseVersionId");
  if (!systemPrompt) return { error: "The prompt can't be empty." };
  if (!model.includes(":") || !parseModelRef(model)) {
    return { error: "Pick a provider and enter a model id (letters, digits and . _ : / @ + -)." };
  }
  if (!Number.isInteger(maxSteps) || maxSteps < 1 || maxSteps > 20) {
    return { error: "Max steps must be between 1 and 20." };
  }
  const body: Record<string, unknown> = { system_prompt: systemPrompt, model, tools, max_steps: maxSteps };
  if (base && VERSION_ID.test(base)) body.base_version_id = base;
  if (preset === "text") body.output_schema = { preset: "text" };
  else if (preset === "json") {
    const raw = field(form, "schema");
    if (raw) {
      let schema: unknown;
      try {
        schema = JSON.parse(raw);
      } catch {
        return { error: "The JSON Schema isn't valid JSON." };
      }
      if (typeof schema !== "object" || schema === null || Array.isArray(schema)) {
        return { error: "The JSON Schema must be an object." };
      }
      body.output_schema = { preset: "json", schema };
    } else {
      body.output_schema = { preset: "json" };
    }
  } else if (preset !== "triage") {
    return { error: "Choose an output format." };
  }
  return body;
}

export type VersionState = ActionState & { versionId?: string; number?: number };

/**
 * F7: a new immutable version. It isn't live until it passes an eval and is promoted.
 * With `then=eval`, the eval against live starts straight away and the page goes there.
 */
export async function createVersion(_prev: VersionState, form: FormData): Promise<VersionState> {
  const agentId = field(form, "agentId");
  const caller = await requireActionUser(`/app/agents/${agentId}`);
  if ("error" in caller) return { error: caller.error };
  if (!AGENT_ID.test(agentId)) return { error: "Unknown agent." };
  const body = versionBody(form);
  if ("error" in body) return { error: body.error as string };

  const result = await apiPost<{ id: string; number: number }>(`/agents/${agentId}/versions`, body);
  if (!result.ok) return { error: result.error, code: result.code };
  revalidatePath(`/app/agents/${agentId}`);
  if (field(form, "then") === "eval") {
    const ev = await apiPost<{ id: string }>(
      `/agents/${agentId}/evals`,
      { candidate_version_id: result.data.id, use_cache: true },
      undefined,
      idempotency(form),
    );
    if (!ev.ok) {
      // The version is saved; say why the eval didn't start.
      return {
        error: `Saved v${result.data.number}, but the eval didn't start: ${ev.error}`,
        done: true,
        versionId: result.data.id,
        number: result.data.number,
      };
    }
    redirect(`/app/evals/${ev.data.id}`);
  }
  return { error: null, done: true, versionId: result.data.id, number: result.data.number };
}

/** F8: eval a candidate against the live version. Lands on the eval page. */
export async function startEval(_prev: ActionState, form: FormData): Promise<ActionState> {
  const agentId = field(form, "agentId");
  const versionId = field(form, "versionId");
  const caller = await requireActionUser(`/app/agents/${agentId}`);
  if ("error" in caller) return { error: caller.error };
  if (!AGENT_ID.test(agentId) || !VERSION_ID.test(versionId)) return { error: "Unknown version." };

  const result = await apiPost<{ id: string }>(
    `/agents/${agentId}/evals`,
    { candidate_version_id: versionId, use_cache: field(form, "fresh") !== "true" },
    undefined,
    idempotency(form),
  );
  if (!result.ok) return { error: result.error, code: result.code };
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
  redirect(`/app/agents/${agentId}?promoted=1`);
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
  if (!AGENT_ID.test(agentId) || !CASE_ID.test(caseId)) return { error: "Unknown case." };
  const result = await apiDelete(`/agents/${agentId}/cases/${caseId}`);
  if (!result.ok) return { error: result.error };
  revalidatePath(`/app/agents/${agentId}`);
  revalidatePath("/app/runs", "layout");
  revalidatePath("/app/evals", "layout");
  return { error: null, done: true };
}
