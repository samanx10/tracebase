/**
 * "New agent" (plan A8): the templates the API offers (GET /agents/templates) and the
 * small rules the form applies to them. Pure, so node can test it.
 */

import type { ProviderId, ProvidersResponse } from "./models.ts";

export type TemplateExample = { label: string; input: string };

export type AgentTemplate = {
  slug: string;
  name: string;
  description: string;
  system_prompt: string;
  /** The offline model it runs on without a key. */
  model: string;
  tools: string[];
  max_steps: number;
  /** null: the triage contract. */
  output_schema: { preset: "text" } | { preset: "json"; schema?: Record<string, unknown> } | null;
  sample_input: string | Record<string, unknown>;
  examples: TemplateExample[];
  starter_case_count: number;
  needs_conduit: boolean;
};

export type TemplatesResponse = { templates: AgentTemplate[] };

/** The short name an agent gets from its display name, as the API makes it. */
export function slugify(name: string): string {
  const slug = name
    .toLowerCase()
    .normalize("NFKD")
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 56)
    .replace(/-+$/g, "");
  return slug || "agent";
}

/** `base`, or `base-N` with the lowest N not taken. */
export function nextSlug(base: string, taken: Iterable<string>): string {
  const used = new Set(taken);
  if (!used.has(base)) return base;
  let n = 2;
  while (used.has(`${base}-${n}`)) n += 1;
  return `${base}-${n}`;
}

/** Real providers in the order the form prefers them when more than one is usable. */
const PREFERENCE: ProviderId[] = ["anthropic", "openai", "gemini", "vertex"];

/**
 * The model a new agent starts on: the provider the person asked for (from "Try it" in
 * Settings) or the first one they can use, with its first suggested model; otherwise
 * the template's offline model. JSON and text templates keep working on any real model;
 * the offline models only know their own template.
 */
export function defaultModel(
  template: Pick<AgentTemplate, "model">,
  providers: ProvidersResponse | null | undefined,
  preferred?: string | null,
): string {
  const usable = (providers?.providers ?? []).filter(
    (p) => p.kind !== "offline" && p.available && p.suggested_models.length > 0,
  );
  const pick =
    usable.find((p) => p.id === preferred) ??
    PREFERENCE.map((id) => usable.find((p) => p.id === id)).find(Boolean);
  return pick ? `${pick.id}:${pick.suggested_models[0]}` : template.model;
}

/** A sample input as the run form's text box shows it. */
export function sampleText(sample: string | Record<string, unknown> | null | undefined): string {
  if (sample === null || sample === undefined) return "";
  return typeof sample === "string" ? sample : JSON.stringify(sample, null, 2);
}

export type InputMode = "text" | "json";

/**
 * What the run form sends. In JSON mode the text must be a JSON object; in text mode it
 * is sent as is. Returns the value or a sentence saying what's wrong.
 */
export function parseRunInput(
  text: string,
  mode: InputMode,
): { ok: true; value: string | Record<string, unknown> } | { ok: false; error: string } {
  if (!text.trim()) return { ok: false, error: "Enter an input first." };
  if (mode === "text") {
    if (text.length > 20_000) return { ok: false, error: "Keep the input under 20,000 characters." };
    return { ok: true, value: text };
  }
  let value: unknown;
  try {
    value = JSON.parse(text);
  } catch (err) {
    const reason = err instanceof Error ? err.message.replace(/^JSON\.parse: /, "") : "invalid JSON";
    return { ok: false, error: `That isn't valid JSON: ${reason}` };
  }
  if (typeof value !== "object" || value === null || Array.isArray(value)) {
    return { ok: false, error: "JSON input must be an object, like {\"question\": \"…\"}." };
  }
  if (Object.keys(value).length === 0) return { ok: false, error: "The JSON object is empty." };
  if (JSON.stringify(value).length > 16_384) return { ok: false, error: "Keep the JSON input under 16 KB." };
  return { ok: true, value: value as Record<string, unknown> };
}

/** Which mode the form starts in for an agent's sample. */
export function inputModeOf(sample: string | Record<string, unknown> | null | undefined): InputMode {
  return sample !== null && typeof sample === "object" ? "json" : "text";
}

export const PRESET_LABEL: Record<"triage" | "text" | "json", string> = {
  triage: "Triage result",
  text: "Free text",
  json: "JSON",
};
