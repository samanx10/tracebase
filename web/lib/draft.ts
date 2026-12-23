/**
 * Unsaved version drafts, kept in localStorage so a half-typed prompt survives a
 * reload, a closed tab or a stray Escape. One draft per agent and base version.
 * Pure apart from the Storage it's given, so node can test it.
 */

export type VersionDraft = {
  systemPrompt: string;
  model: string;
  tools: string[];
  maxSteps: number;
  outputPreset: "triage" | "text" | "json";
  schema: string;
  savedAt: number;
};

type StorageLike = Pick<Storage, "getItem" | "setItem" | "removeItem">;

const PREFIX = "tracebase:draft:";
// Drafts older than this are dropped when read: they describe a version long gone.
const MAX_AGE_MS = 30 * 24 * 60 * 60 * 1000;

export function draftKey(agentId: string, baseVersion: number): string {
  return `${PREFIX}${agentId}:v${baseVersion}`;
}

export function readDraft(storage: StorageLike | null, key: string, now = Date.now()): VersionDraft | null {
  if (!storage) return null;
  let raw: string | null;
  try {
    raw = storage.getItem(key);
  } catch {
    return null;
  }
  if (!raw) return null;
  try {
    const value = JSON.parse(raw) as Partial<VersionDraft>;
    if (
      typeof value.systemPrompt !== "string" ||
      typeof value.model !== "string" ||
      !Array.isArray(value.tools) ||
      typeof value.maxSteps !== "number" ||
      typeof value.savedAt !== "number"
    ) {
      storage.removeItem(key);
      return null;
    }
    if (now - value.savedAt > MAX_AGE_MS) {
      storage.removeItem(key);
      return null;
    }
    return {
      systemPrompt: value.systemPrompt,
      model: value.model,
      tools: value.tools.filter((t): t is string => typeof t === "string"),
      maxSteps: value.maxSteps,
      outputPreset: value.outputPreset === "text" || value.outputPreset === "json" ? value.outputPreset : "triage",
      schema: typeof value.schema === "string" ? value.schema : "",
      savedAt: value.savedAt,
    };
  } catch {
    storage.removeItem(key);
    return null;
  }
}

/** False when the browser refuses (private mode, quota): the editor says so. */
export function writeDraft(storage: StorageLike | null, key: string, draft: VersionDraft): boolean {
  if (!storage) return false;
  try {
    storage.setItem(key, JSON.stringify(draft));
    return true;
  } catch {
    return false;
  }
}

export function clearDraft(storage: StorageLike | null, key: string): void {
  try {
    storage?.removeItem(key);
  } catch {
    // Nothing to do: the draft simply stays.
  }
}

/** Whether the form differs from the version it started from. */
export function isDirty(draft: Omit<VersionDraft, "savedAt">, base: Omit<VersionDraft, "savedAt">): boolean {
  return (
    draft.systemPrompt !== base.systemPrompt ||
    draft.model !== base.model ||
    draft.maxSteps !== base.maxSteps ||
    draft.outputPreset !== base.outputPreset ||
    (draft.outputPreset === "json" && normalizeSchema(draft.schema) !== normalizeSchema(base.schema)) ||
    [...draft.tools].sort().join(",") !== [...base.tools].sort().join(",")
  );
}

function normalizeSchema(text: string): string {
  try {
    return JSON.stringify(JSON.parse(text));
  } catch {
    return text.trim();
  }
}
