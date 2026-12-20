# Tracebase handoff

## Start here

Read this file, STATUS.md and docs/DEVELOPMENT.md, then check git status and recent commits. Preserve unrelated untracked files. The user prefers substantial verified commits, Bun or pnpm, targeted tests and simple changes. Use ~/.agents/skills/banger-ui/SKILL.md for UI work, resolving resources relative to that file. Never commit credentials or environment files.

## Current state

Phases A, B and C are implemented locally. Phase D work independent of Conduit is implemented. The reset_password tool is an opt-in simulation for acme.test targets. Human review parks the job and checkpoint without holding a worker lease. Approval or denial resumes the run. Cancellation ends it. Unknown high-risk execution outcomes are never retried automatically.

The first dashboard pass improved Overview, review controls and Metrics. The second pass adds live and saved version comparison, prompt change highlighting, responsive case and release history, eval case filters, trace filters and span evidence. Cached traces retain navigation to the evaluation being inspected. Saved cases are recognized after reload. Failed case and version submissions preserve drafts, and unchanged prompts normalize browser line endings. The API supplies the actual rollback destination and dashboard rollback submits the expected live version. Release actions refresh the shared layout so sidebar and page versions agree.

Multiple prompt edits use one replacement range between the first and last changed token. Expand full prompts for all context. API clients that omit the optional rollback body retain the previous behavior. The dashboard always sends the expected version guard.

## Git and delivery

The user requested pushing existing work before dashboard pass two. All 12 earlier commits through 07ebb1d were pushed to origin/main. The second dashboard pass is commit 20302c3 and has been pushed to origin/main. Audit fixes are subsequent local commits. Check git log and origin/main for their exact push state. This session does not authorize deployment.

The user-owned untracked CLAUDE.md, Tracebase + Conduit 7-Day Parallel Build Plan (2).md and docs/AUDIT.md were excluded from commits. CLAUDE.md contains stale implementation status. Use current code and this handoff. Read docs/AUDIT.md before deployment and triage its findings against current code. Its reported provider-spend issue for signed-in users remains outside this UI pass.

## Verification and evidence

The second pass passed 138 API tests on temporary Postgres databases, 21 web tests, Ruff, formatting, Pyright, ESLint, TypeScript and a production build. Browser checks cover agent, passing and failing evals and traces across six widths. Form checks exercised validation, duplicate versions, successful saves and reload. Local fixtures use fake-triage and incur no provider charges.

Review evidence is stored locally under /Users/samanpandey/.codex/visualizations/2026/12/13/01a26daa-353d-72e2-9e73-649a9bb3437b/dashboard-2. See reviews, evidence/round-1 and design. The visual review scored 85.9/100. Initial QA found sidebar contrast and stale version labels. The final script asserts sidebar v2 after promotion and v1 after rollback. Check final-results.txt and the latest QA report. Empty filters, cache return paths and keyboard controls were checked. Loading and API-error states received source review. No assistive technology or production performance claims are made.

## Local setup

API code is in api/app, SQL migrations in api/migrations and web code in web. Local Postgres uses docker compose and port 15432. Use the existing api/.venv. Run API tests with cd api and .venv/bin/pytest -q --tb=short. Database access may require sandbox escalation. A passing test command with skipped database tests is insufficient.

For web checks use cd web, pnpm lint, pnpm exec tsc --noEmit and pnpm test. pnpm build may need network access for configured fonts. Never print environment file contents. Temporary browser harnesses bind to loopback on web 14302 and API 14800 and create a disposable database. Harness paths and fixture IDs change each run. Do not reuse stale URLs. Stop task-created servers and test containers after verification.

## Remaining work

- Conduit MCP integration, remote grants and audit correlation.
- Real Gemini cost, output and nondeterminism calibration, deferred by the user.
- Audit remediation, especially provider spend controls, before production rollout.
- Cloud Run streaming, durability, scale-to-zero behavior and deployment validation.
- Phase E proof, final benchmarks and demo.

Apply migrations through 008 before starting updated workers. Stop old writers first. Migration 008 widens span durations and can lock or rewrite a large spans table. Deployment requires a reviewed maintenance plan. No production migration was performed here.

## Audit remediation in progress

Dashboard commit 20302c3 has been pushed to origin/main. Current local audit work addresses TB-001 by applying the existing shared daily reservation budget to all paid callers and rejecting unpriced models before dispatch. The setting and ledger retain their existing DEMO_DAILY_BUDGET_USD and demo_spend names for compatibility. No paid calls or price validation were performed.

TB-003 and TB-004 now propagate transient connection and pool timeout exceptions through run and eval execution to worker retry/backoff. Focused tests inject a checkpoint disconnect after a tool finishes and verify recovery without repeating it. The database-error portion of TB-009 is covered, while provider retries remain open. TB-011 and TB-014 are addressed by ignoring deploy/gcp/.db-password. The audit source stays untracked and unchanged. TB-015 and TB-017 now close abandoned eval child runs and preserve recorded usage on give-up. See docs/AUDIT-PROGRESS.md for the finding ledger and remaining priorities.

Audit batch verification passed 145 API tests on isolated Postgres, Ruff, formatting
and Pyright. Seven new regression cases cover paid-caller limits, connection-blip
recovery and run/eval exhaustion accounting. No schema migration was needed.
The audit source remains an untracked user document, while AUDIT-PROGRESS.md is
the maintained remediation ledger. Remaining findings are explicitly open.

Shutdown remediation for TB-002/TB-010 is verified locally. The API entrypoint now
signals the worker and closes progress subscriptions at signal receipt. Both
local execution and Docker use this entrypoint, with a bounded HTTP drain and a
six-second worker grace. A regression test exercised a real HTTP stream and a blocked model, then verified
shutdown within five seconds and job handback without consuming an attempt.
Use python -m app.serve in deployments to retain the signal hook. The raw uvicorn
entrypoint cannot notify the embedded worker at signal receipt.
