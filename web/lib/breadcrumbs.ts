/**
 * The page bar's breadcrumb, derived from the URL. Ids in the path are shown by name
 * when the shell knows it (agents), else shortened. The last crumb is the current page
 * and has no link.
 */

export type Crumb = { label: string; href?: string };

const TOP: Record<string, string> = {
  "": "Overview",
  metrics: "Metrics",
  settings: "Settings",
  runs: "Runs",
  evals: "Evals",
  agents: "Agents",
};

const OVERVIEW: Crumb = { label: "Overview", href: "/app" };

/** `run_0123456789ab` → `run_0123…89ab`, short enough for a header. */
export function shortId(id: string): string {
  const match = /^([a-z]+_)([0-9a-f]{12})$/.exec(id);
  return match ? `${match[1]}${match[2].slice(0, 4)}…${match[2].slice(-4)}` : id;
}

function titleCase(segment: string): string {
  const words = decodeURIComponent(segment).replace(/[-_]+/g, " ").trim();
  return words ? words.charAt(0).toUpperCase() + words.slice(1) : segment;
}

export function crumbsFor(pathname: string, names: Record<string, string> = {}): Crumb[] {
  const path = pathname.replace(/\/+$/, "");
  if (path !== "/app" && !path.startsWith("/app/")) return [];
  const parts = path.split("/").slice(2);
  if (parts.length === 0) return [{ label: "Overview" }];
  const [section, id, ...rest] = parts;

  const crumbs: Crumb[] = [];
  if (section === "agents" && id) {
    crumbs.push(OVERVIEW);
    if (id === "new") {
      crumbs.push({ label: "New agent" });
      return finish(crumbs);
    }
    crumbs.push({ label: names[id] ?? shortId(id), href: `/app/agents/${id}` });
    if (rest[0] === "versions" && rest[1] === "new") crumbs.push({ label: "New version" });
    else for (const segment of rest) crumbs.push({ label: titleCase(segment) });
    return finish(crumbs);
  }
  if (section === "runs" && id) {
    crumbs.push({ label: "Runs", href: "/app/runs" }, { label: shortId(id) });
    return finish(crumbs);
  }
  if (section === "evals" && id) {
    crumbs.push(OVERVIEW, { label: `Eval ${shortId(id)}` });
    return finish(crumbs);
  }
  crumbs.push({ label: TOP[section] ?? titleCase(section), href: `/app/${section}` });
  for (const segment of [id, ...rest].filter(Boolean)) {
    crumbs.push({ label: titleCase(segment) });
  }
  return finish(crumbs);
}

/** The current page is never a link. */
function finish(crumbs: Crumb[]): Crumb[] {
  const last = crumbs.at(-1);
  if (last) crumbs[crumbs.length - 1] = { label: last.label };
  return crumbs;
}

/** An http(s) origin plus path for an outside link, or null for anything else. */
export function externalHref(url: string | null | undefined): string | null {
  if (!url) return null;
  try {
    const parsed = new URL(url);
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return null;
    return parsed.origin + parsed.pathname.replace(/\/+$/, "");
  } catch {
    return null;
  }
}
