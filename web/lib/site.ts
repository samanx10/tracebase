import { contactLinks, sourceLinks } from "@/lib/site-links";

// Single source for site-wide URLs and identity. Kit components (footer, legal
// pages, robots, sitemap) read `name`, `url`, `links`, `author` and `legal`.
// The repository and contact come from the deployment (lib/site-links.ts) and are
// hidden when unset; the server reads them at build and request time.
const env = { SITE_GITHUB_URL: process.env.SITE_GITHUB_URL, SITE_CONTACT: process.env.SITE_CONTACT };
const source = sourceLinks(env);
const contact = contactLinks(env);

export const site = {
  name: "Tracebase",
  title: "Tracebase: regression gates for AI agents",
  description:
    "Tracebase runs agents durably, traces every step with cost, and blocks a new version unless regression evals pass.",
  // Canonical origin for metadataBase, sitemap and legal pages. Override with SITE_URL.
  url: process.env.SITE_URL ?? "https://tracebase.samanp.xyz",
  // Browser UI tint. Keep in sync with --color-bg in app/globals.css.
  themeColor: "#0b0c0e",
  links: {
    demo: "/demo",
    signIn: "/login",
    features: "/#loop",
    /** Null when the repository isn't public (SITE_GITHUB_URL unset): hide the link. */
    github: source?.github ?? null,
    docs: source?.docs ?? null,
    readme: source?.readme ?? null,
    adrs: source?.adrs ?? null,
    /** Null without SITE_CONTACT: hide the link. */
    contact: contact?.href ?? null,
  },
  author: { name: "Saman Pandey", url: "https://github.com/samanx10" },
  // Bump when /privacy or /terms change materially (ISO date). The legal pages name a
  // contact address: SITE_CONTACT when it is one, else this default.
  legal: { updated: "2026-11-24", email: contact?.email ?? "tracebase@samanp.xyz" },
} as const;
