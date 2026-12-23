/**
 * The command palette's fixed entries and its "g then a letter" shortcuts (UI overhaul
 * plan, TUX-21). Pure, so node can test it; components/app/CommandPalette.tsx renders it.
 */

export type PaletteLink = { label: string; href: string; keywords?: string[]; shortcut?: string };

/** g o, g r, g m, g s: Overview, Runs, Metrics, Settings. */
export const GO_KEYS: Record<string, string> = {
  o: "/app",
  r: "/app/runs",
  m: "/app/metrics",
  s: "/app/settings",
};

export const NAVIGATION: PaletteLink[] = [
  { label: "Overview", href: GO_KEYS.o, keywords: ["home", "dashboard"], shortcut: "G O" },
  { label: "Runs", href: GO_KEYS.r, keywords: ["traces", "history"], shortcut: "G R" },
  { label: "Metrics", href: GO_KEYS.m, keywords: ["cost", "latency", "spend"], shortcut: "G M" },
  { label: "Settings", href: GO_KEYS.s, keywords: ["preferences"], shortcut: "G S" },
  { label: "New agent", href: "/app/agents/new", keywords: ["create", "add"] },
];

/** Settings sections, by their anchors on /app/settings. */
export const SETTINGS: PaletteLink[] = [
  { label: "Project name", href: "/app/settings#project", keywords: ["rename", "workspace"] },
  { label: "Members and invitations", href: "/app/settings#members", keywords: ["team", "invite", "people", "roles"] },
  { label: "Model keys", href: "/app/settings#keys", keywords: ["api key", "anthropic", "openai", "gemini", "byok"] },
  { label: "Conduit connection", href: "/app/settings#conduit", keywords: ["tools", "gateway"] },
  { label: "Spend cap", href: "/app/settings#spend", keywords: ["budget", "cost", "limit"] },
  { label: "Release access", href: "/app/settings#release", keywords: ["promote", "permissions"] },
  { label: "API tokens", href: "/app/settings#api-tokens", keywords: ["ci", "token", "github"] },
  { label: "Webhooks", href: "/app/settings#webhooks", keywords: ["notifications", "slack", "events"] },
  { label: "Settings activity", href: "/app/settings#activity", keywords: ["audit", "log", "history", "changes"] },
];

/** How long after "g" the second key still counts. */
export const CHORD_MS = 1200;

export type Chord = { key: string; at: number } | null;

/**
 * Feed every plain key press (no modifiers, not typing in a field). Returns the next
 * chord state and, when "g" then a known letter arrived in time, where to go.
 */
export function chordStep(prev: Chord, key: string, at: number): { chord: Chord; href: string | null } {
  const lower = key.toLowerCase();
  if (prev?.key === "g" && at - prev.at <= CHORD_MS) {
    const href = GO_KEYS[lower] ?? null;
    if (href) return { chord: null, href };
  }
  return { chord: lower === "g" ? { key: "g", at } : null, href: null };
}

/** Elements where a key press is text, not a shortcut. */
export function isTypingTarget(target: { tagName?: string; isContentEditable?: boolean } | null): boolean {
  if (!target) return false;
  if (target.isContentEditable) return true;
  return ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName ?? "");
}
