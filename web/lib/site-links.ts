/**
 * Public links that depend on the deployment: the source repository and a contact.
 * Unset means hidden, so a private repo or an unconfirmed mailbox never becomes a dead
 * link (AUDIT-2 TPR-24). No imports, so the node test runner can load it as is.
 *
 *   SITE_GITHUB_URL   https URL of the public repository (Source, GitHub, docs links)
 *   SITE_CONTACT      an email address or an https URL (footer Contact, legal pages)
 */

export type SiteEnv = { SITE_GITHUB_URL?: string; SITE_CONTACT?: string };

export type SourceLinks = { github: string; docs: string; readme: string; adrs: string };

function httpsUrl(value: string | undefined): string | null {
  const text = value?.trim();
  if (!text) return null;
  try {
    const url = new URL(text);
    return url.protocol === "https:" ? url.toString().replace(/\/+$/, "") : null;
  } catch {
    return null;
  }
}

/** The repository and its docs pages, or null when no public repository is set. */
export function sourceLinks(env: SiteEnv): SourceLinks | null {
  const github = httpsUrl(env.SITE_GITHUB_URL);
  if (!github) return null;
  return {
    github,
    docs: `${github}#readme`,
    readme: `${github}#readme`,
    adrs: `${github}/tree/main/docs/adr`,
  };
}

const EMAIL = /^[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+$/;

/** A contact link (mailto: or https) and, for an address, the email itself. */
export function contactLinks(env: SiteEnv): { href: string; email: string | null } | null {
  const text = env.SITE_CONTACT?.trim();
  if (!text) return null;
  if (EMAIL.test(text)) return { href: `mailto:${text}`, email: text };
  const url = httpsUrl(text);
  return url ? { href: url, email: null } : null;
}
