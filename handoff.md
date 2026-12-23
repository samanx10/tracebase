# Tracebase handoff

_Updated 2026-12-24, after Phase 8. `main` = `c0d23e6` (Phase 5, pushed). Phase 8 is on
`phase-8/merge` (worktree `~/inCoding/nextgen/p8/tracebase-merge`), not squashed or pushed yet._

## Start here

Read this file, STATUS.md, SETUP.md and docs/DEVELOPMENT.md, then `git status` and the recent
log. Phase 8's plan, audit and leftovers are in `docs/phase-8/`. Keep unrelated untracked files
(CLAUDE.md, local plans). Prefer pnpm, targeted tests and simple changes. Never commit
credentials or env files. Commit only when the user says so. Never add AI attribution lines.

## What shipped in Phase 8

The squash message is drafted in `~/inCoding/nextgen/p8/plan/commit-tracebase.txt`.

- **Authoring:** new agent from templates (IT triage local or via Conduit, Docs Q&A via
  Conduit, JSON extractor, Blank); generic input (`ticket` kept as an alias); output contracts
  `triage`, `text` or JSON Schema (RE2 patterns); playground "Try"; full-page version editor
  with draft, diff and save-and-eval; rename and archive.
- **Cases at scale:** JSONL/CSV import with dry run and per-row report, export, edit, JSON-path
  expectations.
- **Runs and evals:** runs list with filters and keyset paging; split-pane run page with
  `trace.json`; cancel, rerun and resume; provider retries with Retry-After; run, eval and tool
  deadlines; fair claim across projects and quotas; hold polling in its own loop; per-agent
  release policy (1/3/5 trials, tolerance).
- **Teams and security:** projects are Better Auth organizations (owner/admin/member,
  invitations, switcher); admin-only keys, Conduit link, spend cap and promote; settings
  activity log; API tokens (`tbk_`) for CI (`docs/CI-GATE.md`); webhooks; safe HTTP transport
  (`app/net.py`); Conduit's auth hardening ported, with `scripts/check-shared-auth.sh`.
- **Conduit link:** paste a connection string or follow the `#conduit=` deep link; cancel
  withdraws the hold (`withdraw_call`); per-agent Conduit identities; tool specs in the
  version hash; contract fixtures from Conduit; scheduled joint workflow.
- **Shell:** one-click `/demo`, command palette, in-shell error page, toasts.
- Migrations 012 to 018.

After the merge, the sign-in files Conduit's Phase 8 changed were ported (T-L37): sign-in
pages send a signed-in user to the destination and `/app` routes someone without a project to
onboarding; the organization HTTP endpoints are closed (`ORGANIZATION_PATHS` in
`web/lib/auth.ts`); the lock is recorded at Conduit `8209972`.

## Run and check

- Setup from a clean machine, the joint stack with Conduit, the full check and ports:
  `SETUP.md` (in the main checkout, not committed yet).
- Day-to-day detail: `docs/DEVELOPMENT.md`. Hosting: `docs/DEPLOYMENT.md`.
- Local Postgres is container `tracebase-db-1` on port 15432. API: `cd api && uv run pytest -q`
  (database tests must run, not skip). Web, from `web/`:
  `pnpm install --frozen-lockfile && pnpm lint && pnpm next typegen && pnpm exec tsc --noEmit && pnpm test`,
  then `pnpm build` with `BETTER_AUTH_URL` and a 32+ character `BETTER_AUTH_SECRET`.
- Shared auth: `CONDUIT_DIR=<conduit checkout> scripts/check-shared-auth.sh`; after porting or
  explaining a Conduit change, `--update` and commit the lock.
- On the Mac, pnpm is in `~/Library/pnpm/bin`.
- Last results (2026-12-24, merge branch): API 626 passed (2 opt-in live Conduit tests
  skipped), ruff, format, pyright 0; web lint, tsc, 139 tests, build; docs-lint; shared auth
  against Conduit `phase-8/merge`.

## Open

All in `docs/phase-8/LEFTOVERS.md`. The ones to look at first:

- **T-L35:** contract fixtures came from a scratch merge of Conduit W2+W3+W9. After Conduit's
  merge, regenerate there and run `scripts/sync-conduit-contracts.sh` here.
- **T-L38:** not exercised before merge: real email, Slack and webhook delivery, container
  images and `compose --profile full` (image builds fail over SSH), a GitHub CI run.
- **T-L13:** the 3-minute demo video is still to record.
- Deferred with reasons: LLM-judge scoring (T-L24), scheduled evals (T-L21), hard delete
  (T-L22), email for approvals (T-L23), `EMAIL_LOG_LINKS` vs Conduit's `EMAIL_LOG_ONLY`
  (T-L31), member changes not in `settings_events` (T-L30), no live provider call (T-L25).
- Shared auth checks against Conduit `main` fail until Conduit's Phase 8 reaches `main`.

## Decisions

- Phase 8 assumptions A1 to A16 in `docs/phase-8/PLAN.md` section 1 stand. The ones that shape
  Tracebase: a project is a Better Auth organization and the workspace claim keeps its value
  (A1); roles owner/admin/member, demo read-only (A2); admin+ manages workspace keys, the
  Conduit link, spend cap, webhooks, tokens and members, and promotes unless the project lets
  members promote (A4); templates as in A8; the `conduit-connect:v1:` string with the secret
  only in the URL fragment (A11); webhooks now, email later (A12); generic I/O, no LLM judge
  yet (A14); no paid provider calls in tests or CI (A15); retention opt-in (A16).
- From Phase 5, still in force: approval happens in Conduit only; evals replay recorded
  Conduit results and an unrecorded call blocks promotion; local only, hosting decided later.
- BYOK stays the spend model (ADR-003): the platform pays for no model call.

## Git workflow

- One squashed commit per phase on branch `phase-N`, then fast-forward `main`. For Phase 8:
  squash `phase-8/merge` onto `main` as one commit on `phase-8` with
  `plan/commit-tracebase.txt`, fast-forward `main`, push when the user says.
- Vercel deploys `main` only. CI must be green before `main` moves.
- Conventional Commits, written as the user's own. Never add AI attribution or co-author lines.
- Worktrees per workstream live in `~/inCoding/nextgen/p8/`; the main checkout
  `~/inCoding/nextgen/tracebase` stays on `main`.
