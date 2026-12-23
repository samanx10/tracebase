"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { apiPost, type ApiResult } from "@/lib/api";
import { type InputKind, parseEditedInput } from "@/lib/run-control";
import { requireActionUser } from "@/lib/session";

/** Run and eval controls (api/app/run_control.py): cancel, rerun, resume. */

export type ControlState = { error: string | null; done?: boolean; message?: string };

const RUN_ID = /^run_[0-9a-f]{12}$/;
const EVAL_ID = /^evr_[0-9a-f]{12}$/;

const field = (form: FormData, name: string) => String(form.get(name) ?? "").trim();

function failure(result: Extract<ApiResult<unknown>, { ok: false }>): ControlState {
  if (result.code === "quota_exceeded") return { error: `${result.error} (Retry in a little while.)` };
  if (result.code === "demo_limit") return { error: result.error };
  // 409: the run or eval moved on meanwhile (it finished, or someone else acted).
  if (result.status === 409) return { error: `${result.error} Refresh to see where it is now.` };
  return { error: result.error };
}

export async function cancelRun(_prev: ControlState, form: FormData): Promise<ControlState> {
  const runId = field(form, "runId");
  const caller = await requireActionUser(`/app/runs/${runId}`);
  if ("error" in caller) return { error: caller.error };
  if (!RUN_ID.test(runId)) return { error: "Unknown run." };
  const result = await apiPost<{ status: "cancelled" | "cancelling" }>(`/runs/${runId}/cancel`);
  if (!result.ok) return failure(result);
  revalidatePath(`/app/runs/${runId}`);
  revalidatePath("/app", "layout");
  return {
    error: null,
    done: true,
    message: result.data.status === "cancelled" ? "Run cancelled." : "Stopping after the current step…",
  };
}

/** Run again: same input (or the edited one), on the same version or the live one. */
export async function rerunRun(_prev: ControlState, form: FormData): Promise<ControlState> {
  const runId = field(form, "runId");
  const caller = await requireActionUser(`/app/runs/${runId}`);
  if ("error" in caller) return { error: caller.error };
  if (!RUN_ID.test(runId)) return { error: "Unknown run." };
  const version = field(form, "version") === "live" ? "live" : "same";
  const body: { version: "same" | "live"; input?: string | Record<string, unknown> } = { version };
  if (form.has("input")) {
    const kind: InputKind = field(form, "kind") === "json" ? "json" : "text";
    const parsed = parseEditedInput(String(form.get("input") ?? ""), kind);
    if (!parsed.ok) return { error: parsed.error };
    body.input = parsed.value;
  }
  const result = await apiPost<{ id: string }>(`/runs/${runId}/rerun`, body);
  if (!result.ok) return failure(result);
  revalidatePath("/app", "layout");
  redirect(`/app/runs/${result.data.id}`);
}

export async function cancelEval(_prev: ControlState, form: FormData): Promise<ControlState> {
  const evalId = field(form, "evalId");
  const caller = await requireActionUser(`/app/evals/${evalId}`);
  if ("error" in caller) return { error: caller.error };
  if (!EVAL_ID.test(evalId)) return { error: "Unknown eval." };
  const result = await apiPost<{ status: "cancelled" | "cancelling" }>(`/evals/${evalId}/cancel`);
  if (!result.ok) return failure(result);
  revalidatePath(`/app/evals/${evalId}`);
  revalidatePath("/app", "layout");
  return {
    error: null,
    done: true,
    message:
      result.data.status === "cancelled"
        ? "Eval cancelled. Scored trials are kept."
        : "Stopping: trials in progress finish their current step first…",
  };
}

export async function resumeEval(_prev: ControlState, form: FormData): Promise<ControlState> {
  const evalId = field(form, "evalId");
  const caller = await requireActionUser(`/app/evals/${evalId}`);
  if ("error" in caller) return { error: caller.error };
  if (!EVAL_ID.test(evalId)) return { error: "Unknown eval." };
  const result = await apiPost(`/evals/${evalId}/resume`);
  if (!result.ok) return failure(result);
  revalidatePath(`/app/evals/${evalId}`);
  revalidatePath("/app", "layout");
  return { error: null, done: true, message: "Resumed. Scored trials are reused; the rest run now." };
}
