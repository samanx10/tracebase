/**
 * Project (organization) names and slugs. A slug is Better Auth's unique handle for an
 * organization; Tracebase never shows it, so a random suffix keeps it unique.
 */

export const PROJECT_NAME_MAX = 60;

/** The name as stored, or an error to show. */
export function checkProjectName(value: string, noun = "project"): { name: string } | { error: string } {
  const name = value.trim().replace(/\s+/g, " ");
  if (name.length === 0) return { error: `Give your ${noun} a name.` };
  if (name.length > PROJECT_NAME_MAX) return { error: `Keep it under ${PROJECT_NAME_MAX} characters.` };
  return { name };
}

/** `IT triage` + `a1b2c3` → `it-triage-a1b2c3`. */
export function projectSlug(name: string, suffix: string): string {
  const base = name
    .normalize("NFKD")
    // Accents split off by NFKD, so "café" becomes "cafe".
    .replace(/\p{M}/gu, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 40)
    .replace(/-+$/, "");
  return `${base || "project"}-${suffix}`;
}
