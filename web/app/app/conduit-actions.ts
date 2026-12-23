"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { apiDelete, apiGet, apiPost, apiPut, type ApiResult } from "@/lib/api";
import {
  type ConduitConnection,
  type ConduitDrift,
  type ConduitField,
  type ConduitTestResult,
  isConduitField,
} from "@/lib/conduit";
import { requireActionUser } from "@/lib/session";

/**
 * Conduit link actions (Phase 8, W9): the workspace connection and one agent's own,
 * the Conduit sample, spec refresh and "Check Conduit now". The old Conduit actions in
 * settings-actions.ts are replaced by these (the lead removes them at merge).
 */

export type ConduitSaveState = {
  error: string | null;
  /** The form field the error is about. */
  field?: ConduitField | null;
  /** The test failed but saving is still possible (Conduit is down right now, say). */
  canSaveAnyway?: boolean;
  done?: boolean;
  message?: string;
  /** How the pasted URL was changed, when it was. */
  notice?: string | null;
};

export type ConduitTestState = { error: string | null; result?: ConduitTestResult };

export type ConduitSampleState = {
  error: string | null;
  /** conduit_not_granted: the tools to grant, and where. */
  missing?: string[];
  grantsUrl?: string | null;
  /** The agent was made but Conduit's sample documents aren't loaded. */
  agentHref?: string;
  documentsUrl?: string | null;
};

export type ConduitSpecsState = { error: string | null; message?: string; versionHref?: string };

const value = (form: FormData, name: string) => String(form.get(name) ?? "").trim();
const AGENT_ID = /^agt_[0-9a-f]{12}$/;

function agentOf(form: FormData): string | null | "invalid" {
  const id = value(form, "agent_id");
  if (!id) return null;
  return AGENT_ID.test(id) ? id : "invalid";
}

function base(agentId: string | null): string {
  return agentId ? `/agents/${agentId}/conduit` : "/settings/conduit";
}

function refresh(agentId: string | null) {
  revalidatePath("/app/settings");
  if (agentId) revalidatePath(`/app/agents/${agentId}`);
  // The version form lists Conduit tools across the app.
  revalidatePath("/app", "layout");
}

/** The API's message, with a hint where the code says what to do next. */
function failure(result: Extract<ApiResult<unknown>, { ok: false }>): ConduitSaveState {
  if (result.code === "demo_read_only") return { error: "Demo sessions are read-only here. Sign in to connect Conduit." };
  if (result.code === "role_required") return { error: "Only workspace admins can change the Conduit connection." };
  if (result.code === "conduit_disabled") {
    return { error: "This server can't store Conduit credentials yet. Its operator needs to set TRACEBASE_SECRETS_KEY." };
  }
  if (result.status === null) return { error: `${result.error}. Nothing was saved; try again.` };
  return {
    error: result.error,
    field: isConduitField(result.field) ? result.field : null,
    canSaveAnyway: result.extra?.can_save_anyway === true,
    notice: typeof result.extra?.notice === "string" ? result.extra.notice : null,
  };
}

/**
 * Saves a connection: the API tests it first (token and tools/list) and refuses a
 * failing one unless `save_anyway` is set. The secret may be left empty to keep it.
 */
export async function saveConduitConnection(_prev: ConduitSaveState, form: FormData): Promise<ConduitSaveState> {
  const caller = await requireActionUser("/app/settings");
  if ("error" in caller) return { error: caller.error };
  const agentId = agentOf(form);
  if (agentId === "invalid") return { error: "Unknown agent." };
  const url = value(form, "url");
  const clientId = value(form, "client_id");
  const secret = value(form, "client_secret");
  if (!url) return { error: "Enter the gateway URL, or paste a connection string above.", field: "url" };
  if (!clientId || /\s/.test(clientId)) return { error: "Enter the agent's client ID.", field: "client_id" };
  if (secret && (secret.length < 8 || /\s/.test(secret))) {
    return { error: "Paste the whole client secret: at least 8 characters, no spaces.", field: "client_secret" };
  }
  const result = await apiPut<ConduitConnection & { tools: unknown[] | null; notice: string | null }>(
    base(agentId),
    {
      url,
      web_url: value(form, "web_url") || null,
      client_id: clientId,
      client_secret: secret || null,
      save_anyway: value(form, "save_anyway") === "1",
    },
    40_000,
  );
  if (!result.ok) return failure(result);
  refresh(agentId);
  const saved = result.data;
  const count = saved.tools?.length;
  const message =
    count === undefined || saved.tools === null
      ? "Saved without a working test. Runs will fail on Conduit tools until the check passes."
      : `Saved and tested. This Conduit agent is granted ${count} tool${count === 1 ? "" : "s"}.`;
  return { error: null, done: true, message, notice: saved.notice };
}

/** Disconnects (the workspace's, or one agent's): held runs resume with a clear tool error. */
export async function disconnectConduit(_prev: ConduitSaveState, form: FormData): Promise<ConduitSaveState> {
  const caller = await requireActionUser("/app/settings");
  if ("error" in caller) return { error: caller.error };
  const agentId = agentOf(form);
  if (agentId === "invalid") return { error: "Unknown agent." };
  const result = await apiDelete<{ released_holds: number }>(base(agentId), 30_000);
  if (!result.ok && result.status !== 404) return failure(result);
  refresh(agentId);
  const released = result.ok ? (result.data?.released_holds ?? 0) : 0;
  return {
    error: null,
    done: true,
    message:
      released > 0
        ? `Disconnected. ${released} held run${released === 1 ? "" : "s"} resumed with a "Conduit disconnected" tool error, and their calls were withdrawn in Conduit.`
        : "Disconnected.",
  };
}

export async function testConduitConnection(_prev: ConduitTestState, form: FormData): Promise<ConduitTestState> {
  const caller = await requireActionUser("/app/settings");
  if ("error" in caller) return { error: caller.error };
  const agentId = agentOf(form);
  if (agentId === "invalid") return { error: "Unknown agent." };
  const result = await apiPost<ConduitTestResult>(`${base(agentId)}/test`, undefined, 40_000);
  refresh(agentId); // the health line changes either way
  if (!result.ok) return { error: failure(result).error };
  return { error: null, result: result.data };
}

type SampleCheck = { ready: boolean; reason: string | null; message: string | null; documents_url: string | null };

/**
 * Creates (or finds) the IT-triage agent that uses Conduit's tools. Then checks that
 * Conduit's sample documents are loaded (the sample ticket needs invoice INV-5512) and
 * opens the agent, or says to load them first.
 */
export async function loadConduitSampleAgent(_prev: ConduitSampleState, form: FormData): Promise<ConduitSampleState> {
  const caller = await requireActionUser("/app/settings");
  if ("error" in caller) return { error: caller.error };
  const variant = value(form, "variant") === "search" ? "search" : "full";
  const result = await apiPost<{ id: string }>(`/agents/sample/conduit${variant === "search" ? "?variant=search" : ""}`, undefined, 40_000);
  if (!result.ok) {
    if (result.code === "conduit_not_granted") {
      const missing = Array.isArray(result.extra?.missing) ? result.extra.missing.filter((m): m is string => typeof m === "string") : [];
      return {
        error: result.error,
        missing,
        grantsUrl: typeof result.extra?.grants_url === "string" ? result.extra.grants_url : null,
      };
    }
    return { error: failure(result).error };
  }
  revalidatePath("/app", "layout");
  const agentHref = `/app/agents/${result.data.id}?run=prefill`;
  const check = await apiGet<SampleCheck>("/settings/conduit/sample-check");
  if (check.ok && !check.data.ready) {
    return {
      error: check.data.message ?? "Load Conduit's sample documents first.",
      agentHref,
      documentsUrl: check.data.documents_url,
    };
  }
  redirect(agentHref);
}

/** A new version with the Conduit tool specs as they are today (not live until promoted). */
export async function refreshConduitSpecs(_prev: ConduitSpecsState, form: FormData): Promise<ConduitSpecsState> {
  const caller = await requireActionUser("/app");
  if ("error" in caller) return { error: caller.error };
  const agentId = agentOf(form);
  if (!agentId || agentId === "invalid") return { error: "Unknown agent." };
  const result = await apiPost<{ version: { id: string; number: number }; refreshed_from: number }>(
    `/agents/${agentId}/conduit/refresh-specs`,
    undefined,
    40_000,
  );
  if (!result.ok) return { error: failure(result).error };
  revalidatePath(`/app/agents/${agentId}`);
  const { version, refreshed_from: from } = result.data;
  return {
    error: null,
    message: `Created v${version.number}: v${from} with today's Conduit tools. Evaluate it against live, then promote it.`,
    versionHref: `/app/agents/${agentId}`,
  };
}

export type HoldRefresh =
  | { ok: true; held: boolean; polled: boolean; decision: string | null; runStatus: string | null; checkedAt: string | null }
  | { ok: false; error: string };

/**
 * The run page is looking at a held run: `poll` asks Conduit now ("Check Conduit now",
 * or the page becoming visible); without it this is a heartbeat that keeps the hold
 * polled at least every 15 s while the page stays open.
 */
export async function refreshConduitHold(runId: string, poll: boolean): Promise<HoldRefresh> {
  if (!/^run_[0-9a-f]{12}$/.test(runId)) return { ok: false, error: "Unknown run." };
  const caller = await requireActionUser(`/app/runs/${runId}`);
  if ("error" in caller) return { ok: false, error: caller.error };
  const result = await apiPost<{
    held: boolean;
    polled: boolean;
    decision: string | null;
    run_status: string | null;
    checked_at: string | null;
  }>(`/runs/${runId}/conduit/refresh`, { poll }, 15_000);
  if (!result.ok) return { ok: false, error: result.error };
  const d = result.data;
  return { ok: true, held: d.held, polled: d.polled, decision: d.decision, runStatus: d.run_status, checkedAt: d.checked_at };
}

export type DriftResult = { ok: true; drift: ConduitDrift } | { ok: false; error: string; code: string | null };

/** The live version's frozen Conduit tool specs against today's (calls Conduit, so it
 * runs after the page has rendered rather than holding it up). */
export async function loadConduitDrift(agentId: string): Promise<DriftResult> {
  if (!AGENT_ID.test(agentId)) return { ok: false, error: "Unknown agent.", code: null };
  const caller = await requireActionUser(`/app/agents/${agentId}`);
  if ("error" in caller) return { ok: false, error: caller.error, code: null };
  const result = await apiGet<ConduitDrift>(`/agents/${agentId}/conduit/drift`);
  if (!result.ok) return { ok: false, error: result.error, code: result.code };
  return { ok: true, drift: result.data };
}
