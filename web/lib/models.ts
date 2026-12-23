// Model references, providers and model keys (docs/BYOK-API.md, ADR-003).
// Tracebase is not tied to one model vendor: a version names `provider:model`, and
// paid providers run on a key the workspace or the person brings. Pure functions only,
// so the browser, the server and the unit tests share them.

export const PROVIDER_IDS = ["fake", "anthropic", "openai", "gemini", "vertex"] as const;
export type ProviderId = (typeof PROVIDER_IDS)[number];

export const KEY_PROVIDERS = ["anthropic", "openai", "gemini"] as const;
export type KeyProvider = (typeof KEY_PROVIDERS)[number];

export type KeyScope = "workspace" | "personal";

/** Fallback labels; the API's `label` wins when it is available. */
export const PROVIDER_LABEL: Record<ProviderId, string> = {
  fake: "Offline models",
  anthropic: "Anthropic",
  openai: "OpenAI-compatible",
  gemini: "Google Gemini",
  vertex: "Vertex AI",
};

/** One line on what each provider is, for the settings page and the version form. */
export const PROVIDER_HINT: Record<ProviderId, string> = {
  fake: "Deterministic offline models. No network, no key, no cost. They run the whole demo.",
  anthropic: "Messages API with your Anthropic key.",
  openai: "Chat completions with your key: OpenAI, or any compatible endpoint at a base URL you choose (OpenRouter, Groq, Together, Ollama, vLLM).",
  gemini: "Gemini API with a Google AI Studio key.",
  vertex: "Server-side credentials set up by whoever runs this server. No key needed from you.",
};

export type LegacyAliases = Record<string, string>;

/** What a server without a GCP project answers; `gemini-` maps to `vertex:gemini-` on one with it. */
export const DEFAULT_LEGACY_ALIASES: LegacyAliases = { "fake-": "fake:", "gemini-": "gemini:gemini-" };

export const MODEL_ID_PATTERN = /^[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,127}$/;
/** The same rule for an HTML `pattern` attribute (implicitly anchored, `v`-flag safe). */
export const MODEL_ID_HTML_PATTERN = "[A-Za-z0-9][A-Za-z0-9._:\\/@+\\-]{0,127}";

export type ModelRef = { provider: ProviderId; model: string; legacy: boolean };

export function isProviderId(value: string): value is ProviderId {
  return (PROVIDER_IDS as readonly string[]).includes(value);
}

export function isKeyProvider(value: string): value is KeyProvider {
  return (KEY_PROVIDERS as readonly string[]).includes(value);
}

/**
 * `anthropic:claude-sonnet-5-6` → { provider, model }. Splits on the first `:` (model ids
 * may contain `:` and `/`). Legacy names without a colon (`fake-triage`, `gemini-3.5-flash`)
 * resolve through the server's aliases and come back with `legacy: true`. Null if malformed.
 */
export function parseModelRef(ref: string, aliases: LegacyAliases = DEFAULT_LEGACY_ALIASES): ModelRef | null {
  let value = ref.trim();
  let legacy = false;
  if (!value.includes(":")) {
    const prefix = Object.keys(aliases).find((p) => value.startsWith(p));
    if (!prefix) return null;
    value = aliases[prefix] + value.slice(prefix.length);
    legacy = true;
  }
  const split = value.indexOf(":");
  const provider = value.slice(0, split);
  const model = value.slice(split + 1);
  if (!isProviderId(provider) || !MODEL_ID_PATTERN.test(model)) return null;
  return { provider, model, legacy };
}

export function formatModelRef(provider: ProviderId, model: string): string {
  return `${provider}:${model.trim()}`;
}

/**
 * How a stored model name is shown: legacy names as their resolved form. A run knows which
 * provider actually served it, which settles `gemini-…` on any server. Unparseable names
 * are shown as stored.
 */
export function displayModel(ref: string, aliases: LegacyAliases = DEFAULT_LEGACY_ALIASES, provider?: string | null): string {
  const parsed = parseModelRef(ref, aliases);
  if (!parsed) return ref;
  const actual = provider && isProviderId(provider) && parsed.legacy ? provider : parsed.provider;
  return formatModelRef(actual, parsed.model);
}

export type RunKeyScope = KeyScope | "server";

/** Which credential paid for a run, in words. Null when nothing needs saying. */
export function keyScopeLabel(scope: string | null | undefined, provider?: string | null): string | null {
  if (scope === "workspace") return "Workspace key";
  if (scope === "personal") return "Personal key";
  if (scope === "server") return "Server credentials";
  if (provider === "fake") return "Offline, no key";
  return null;
}

export type SettingsTarget = "keys" | "spend" | "conduit";

export type RunErrorInfo = {
  title: string;
  hint: string;
  /** Where in Settings the fix lives, if it lives there. */
  settings: SettingsTarget | null;
};

const RUN_ERRORS: Record<string, RunErrorInfo> = {
  model_key_missing: {
    title: "No model key for this provider",
    hint: "A run uses its creator's personal key, else the workspace key. Neither exists for this provider. Add one in Settings, then run again.",
    settings: "keys",
  },
  model_unavailable: {
    title: "Provider not available on this server",
    hint: "This server can't run that provider. Save a new version with another provider.",
    settings: null,
  },
  model_auth_failed: {
    title: "The provider rejected the key",
    hint: "Check or replace the key in Settings. Verify there makes one tiny call to test it.",
    settings: "keys",
  },
  model_rate_limited: {
    title: "The provider kept rate-limiting",
    hint: "The provider asked Tracebase to slow down. It waited and retried on its own, and this run used up its retries. Run it again later, or check the account's rate limits.",
    settings: null,
  },
  model_not_found: {
    title: "Model not found",
    hint: "The provider doesn't serve this model id to this key. Check the id and save a new version.",
    settings: null,
  },
  model_bad_request: {
    title: "The provider rejected the request",
    hint: "The provider's reason is below.",
    settings: null,
  },
  model_refused: {
    title: "The model declined to answer",
    hint: "A refusal or a safety filter stopped the answer. Evals count this as a behaviour failure.",
    settings: null,
  },
  model_timeout: {
    title: "The model call timed out",
    hint: "The call ran past its deadline. Try again later.",
    settings: null,
  },
  model_error: {
    title: "Provider error",
    hint: "The provider failed. Its message is below.",
    settings: null,
  },
  model_quota_exceeded: {
    title: "The provider account is out of credit",
    hint: "The provider refused for billing or quota (402, or an insufficient-quota 429). Waiting won't help: top up or raise the account's quota, then run again.",
    settings: null,
  },
  cancelled: {
    title: "Cancelled",
    hint: "Someone stopped this run. The trace shows how far it got.",
    settings: null,
  },
  run_deadline_exceeded: {
    title: "The run took too long",
    hint: "It ran past the server's run deadline (RUN_DEADLINE_SECONDS) and was stopped. Check the trace for the step that stalled.",
    settings: null,
  },
  tool_timeout: {
    title: "A tool call timed out",
    hint: "A tool didn't finish within its time limit (TOOL_TIMEOUT_SECONDS). Whether it had an effect is unknown; check before running again.",
    settings: null,
  },
  eval_deadline_exceeded: {
    title: "The eval took too long",
    hint: "It ran past the server's eval deadline. Scored trials are kept: resume the eval to finish it.",
    settings: null,
  },
  spend_cap: {
    title: "Daily spend cap reached",
    hint: "The project's daily cap (or the server's budget for server-paid models) stopped this run before its next paid model turn. Raise or remove the cap in Settings, or wait for the next UTC day.",
    settings: "spend",
  },
};

/** Plain-language reading of a run error code; null for codes without a model-specific reading. */
export function runErrorInfo(code: string | null | undefined): RunErrorInfo | null {
  return code ? (RUN_ERRORS[code] ?? null) : null;
}

/** Evals that stop on a model error say so as `… interrupted by <code>`. */
export function evalErrorCode(message: string | null | undefined): string | null {
  const match = message?.match(/interrupted by ([a-z_]+)/);
  return match ? match[1] : null;
}

export function settingsHref(target: SettingsTarget): string {
  return `/app/settings#${target}`;
}

// API shapes (api/app/model_keys.py).

export type ProviderInfo = {
  id: ProviderId;
  label: string;
  kind: "offline" | "byok" | "server";
  needs_key: boolean;
  needs_base_url: boolean;
  suggested_models: string[];
  verify_model: string | null;
  keys: { workspace: boolean; personal: boolean };
  available: boolean;
  unavailable_reason: string | null;
};

export type ProvidersResponse = {
  byok_enabled: boolean;
  providers: ProviderInfo[];
  legacy_aliases: LegacyAliases;
};

export type KeySummary = {
  provider: KeyProvider;
  scope: KeyScope;
  last4: string;
  base_url: string | null;
  set_by_you: boolean;
  updated_at: string;
};

export type ModelKeysResponse = { byok_enabled: boolean; insecure_dev_key: boolean; keys: KeySummary[] };

export type VerifyResult = {
  provider: KeyProvider;
  scope: KeyScope;
  model: string;
  ok: boolean;
  code: string | null;
  message: string | null;
  latency_ms?: number;
};

export type SpendResponse = {
  daily_spend_cap_usd: number | null;
  today: { day: string; known_usd: number; unknown_cost_calls: number };
};

/** `5`, `0.5`, `12.25` → a cap in dollars; `""` → no cap. Null when invalid. */
export function parseSpendCap(raw: string): { cap: number | null } | null {
  const value = raw.trim().replace(/^\$/, "");
  if (!value) return { cap: null };
  if (!/^\d+(\.\d{1,2})?$/.test(value)) return null;
  const cap = Number(value);
  return cap > 0 && cap <= 100_000 ? { cap } : null;
}

/**
 * The caller's provider entry when runs of `model` would stop for want of a key or
 * server credentials, so a form can say so before anything starts. Null when the
 * provider is usable, offline, unknown, or the provider list couldn't be loaded.
 */
export function unavailableProvider(model: string, providers: ProvidersResponse | null | undefined): ProviderInfo | null {
  if (!providers) return null;
  const ref = parseModelRef(model, providers.legacy_aliases);
  if (!ref) return null;
  const info = providers.providers.find((p) => p.id === ref.provider);
  return info && !info.available && info.kind !== "offline" ? info : null;
}
