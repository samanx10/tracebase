/**
 * Which run and eval controls apply, and how a run's input is edited for "Edit and
 * run" (api/app/run_control.py). Kept free of server-only imports so it can be unit
 * tested.
 */

import type { EvalStatus } from "./release";
import type { RunStatus } from "./runs";

/** The API's limits on an edited input (RerunBody). */
export const MAX_INPUT_TEXT = 4000;
export const MAX_INPUT_JSON = 16_384;

export type RunControlSet = {
  /** Queued, running or waiting for approval: it can be stopped. */
  cancel: boolean;
  /** Finished: it can run again with the same input. */
  rerun: boolean;
  /** Finished on a version that isn't live: it can run again on the live one. */
  rerunLive: boolean;
};

export function runControls(status: RunStatus, opts: { isEvalRun: boolean; versionIsLive: boolean }): RunControlSet {
  // Eval trial runs are controlled from their eval: cancel or resume the eval.
  if (opts.isEvalRun) return { cancel: false, rerun: false, rerunLive: false };
  const active = status === "queued" || status === "running" || status === "waiting_approval";
  return { cancel: active, rerun: !active, rerunLive: !active && !opts.versionIsLive };
}

export type EvalControlSet = { cancel: boolean; resume: boolean };

export function evalControls(status: EvalStatus): EvalControlSet {
  return {
    cancel: status === "queued" || status === "running",
    resume: status === "error" || status === "cancelled",
  };
}

/**
 * Whether the run page shows "Stopping after the current step" instead of Cancel. A run
 * that is waiting for approval has no current step: if it parked after a cancel was
 * asked for, Cancel stays, so the pending request can be cancelled and withdrawn.
 */
export function showsStopping(status: RunStatus, cancelRequested: boolean, asked: { done?: boolean; message?: string | null }): boolean {
  if (status === "waiting_approval") return false;
  return cancelRequested || (Boolean(asked.done) && asked.message !== "Run cancelled.");
}

/** What a confirm says before stopping, by state. */
export function cancelPrompt(status: RunStatus): string {
  if (status === "waiting_approval") return "Cancel this run? The pending request is withdrawn and nothing more runs.";
  if (status === "queued") return "Cancel this run before it starts?";
  return "Stop this run? It stops before its next model call or tool call. The trace so far is kept.";
}

export type InputKind = "text" | "json";

/** The input as the person sees it in the editor, and how to read it back. */
export function editableInput(input: unknown): { text: string; kind: InputKind } {
  const value = inputValue(input);
  if (typeof value === "string") return { text: value, kind: "text" };
  return { text: JSON.stringify(value, null, 2), kind: "json" };
}

/** The value a run was given: `input` (string or object), the legacy `ticket`, or the whole object. */
export function inputValue(input: unknown): unknown {
  if (input && typeof input === "object" && !Array.isArray(input)) {
    const record = input as Record<string, unknown>;
    if ("input" in record) return record.input;
    const keys = Object.keys(record);
    if (keys.length === 1 && keys[0] === "ticket" && typeof record.ticket === "string") return record.ticket;
  }
  return input;
}

export type ParsedInput = { ok: true; value: string | Record<string, unknown> } | { ok: false; error: string };

/** Reads the editor back: text stays text; JSON must be an object within the API's limit. */
export function parseEditedInput(text: string, kind: InputKind): ParsedInput {
  const trimmed = text.trim();
  if (!trimmed) return { ok: false, error: "The input can't be empty." };
  if (kind === "text") {
    if (trimmed.length > MAX_INPUT_TEXT) {
      return { ok: false, error: `Keep the input under ${MAX_INPUT_TEXT.toLocaleString("en-US")} characters.` };
    }
    return { ok: true, value: trimmed };
  }
  let value: unknown;
  try {
    value = JSON.parse(trimmed);
  } catch {
    return { ok: false, error: "That isn't valid JSON. Check the brackets and quotes." };
  }
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    return { ok: false, error: "Enter a JSON object, like {\"field\": \"value\"}." };
  }
  if (JSON.stringify(value).length > MAX_INPUT_JSON) {
    return { ok: false, error: "That input is too large (16 KB of JSON at most)." };
  }
  return { ok: true, value: value as Record<string, unknown> };
}
