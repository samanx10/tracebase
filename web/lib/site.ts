// Single source for site-wide URLs and identity. Kit components (footer, legal
// pages, robots, sitemap) read `name`, `url`, `links`, `author` and `legal`.
const github = "https://github.com/SamanPandey-in/tracebase"; // TODO(user): confirm the repo name once it's public.

export const site = {
  name: "Tracebase",
  title: "Tracebase: regression gates for AI agents",
  description:
    "Tracebase runs agents durably, traces every step with cost, and blocks a new version unless regression evals pass.",
  // Canonical origin for metadataBase, sitemap and legal pages. Override with SITE_URL.
  url: process.env.SITE_URL ?? "https://tracebase.samanp.xyz", // TODO(user): confirm the subdomain.
  // Browser UI tint. Keep in sync with --color-bg in app/globals.css.
  themeColor: "#0b0c0e",
  links: {
    demo: "/login",
    signIn: "/login",
    features: "/#loop",
    github,
    docs: `${github}#readme`,
    readme: `${github}#readme`,
    adrs: `${github}/tree/main/docs/adr`,
    contact: "mailto:tracebase@samanp.xyz", // TODO(user): confirm this mailbox exists.
  },
  author: { name: "Saman Pandey", url: "https://github.com/SamanPandey-in" },
  // Bump when /privacy or /terms change materially (ISO date).
  legal: { updated: "2026-11-23", email: "tracebase@samanp.xyz" },
} as const;
