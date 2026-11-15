# Tracebase web

Marketing landing page (and, later, the app UI) for Tracebase: an agent runtime that runs agents durably, traces every step with cost, and blocks a new version unless regression evals pass.

Next.js 16 (App Router, Cache Components), React 19, Tailwind CSS 4, TypeScript.

## Run

```bash
pnpm install
pnpm dev      # http://localhost:3000
pnpm lint
pnpm build && pnpm start   # production build on :3000
```

## Where things live

- `app/globals.css`: design tokens (`@theme`). Colors, radii and type sizes are defined only here.
- `lib/site.ts`: every external or placeholder URL (GitHub, README, ADRs, demo). Set `SITE_URL` in production.
- `lib/status.ts`: the "What is real today" matrix. Mirrors `STATUS.md`; update it when a step changes level.
- `lib/sample-*.ts`: illustrative sample trace and gate verdict shown on the page. Not measured data.
- `components/landing/`: one file per page section.
