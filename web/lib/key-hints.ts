/**
 * Model key checks the Settings form makes while you type: a key pasted under the wrong
 * provider is the commonest mistake, and otherwise shows up only when a run fails.
 * Warnings, never refusals: providers change formats, and compatible endpoints vary.
 */
import type { KeyProvider } from "./models.ts";

const LOOKS_LIKE: { prefix: string; provider: string }[] = [
  { prefix: "sk-ant-", provider: "an Anthropic key" },
  { prefix: "AIza", provider: "a Google AI Studio (Gemini) key" },
  { prefix: "sk-or-", provider: "an OpenRouter key" },
  { prefix: "gsk_", provider: "a Groq key" },
];

/** A warning about the key's shape for this provider, or null when it looks right. */
export function keyPrefixWarning(provider: KeyProvider, key: string, hasBaseUrl = false): string | null {
  const value = key.trim();
  if (value.length < 4) return null;
  const other = LOOKS_LIKE.find((l) => value.startsWith(l.prefix));
  if (provider === "anthropic") {
    if (value.startsWith("sk-ant-")) return null;
    return other ? `This looks like ${other.provider}, not an Anthropic key (those start with sk-ant-).` : "Anthropic keys start with sk-ant-. Check you copied the whole key.";
  }
  if (provider === "gemini") {
    if (value.startsWith("AIza")) return null;
    return other ? `This looks like ${other.provider}, not a Gemini key (those start with AIza).` : "Google AI Studio keys start with AIza. Check you copied the whole key.";
  }
  // OpenAI, or any OpenAI-compatible endpoint.
  if (value.startsWith("sk-ant-") || value.startsWith("AIza")) {
    return `This looks like ${other?.provider}. Add it under its own provider instead.`;
  }
  if (hasBaseUrl) return null;
  if (other) return `This looks like ${other.provider}. Set that provider's base URL below, or check the key.`;
  return value.startsWith("sk-") ? null : "OpenAI keys start with sk-. For another provider, also set its base URL.";
}

/** Where "Try it" goes after a key works: a new version, with that provider picked. */
export function tryItHref(provider: KeyProvider, agentId: string | null): string {
  const query = new URLSearchParams({ provider });
  return agentId
    ? `/app/agents/${encodeURIComponent(agentId)}/versions/new?${query}`
    : `/app/agents/new?${query}`;
}
