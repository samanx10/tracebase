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

Apply migrations through 009 before starting updated workers. Stop old writers first. Migration 008 widens span durations and can lock or rewrite a large spans table. Deployment requires a reviewed maintenance plan. No production migration was performed here.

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

Demo isolation remediation for TB-012/TB-013 now derives the API project from the
verified anonymous subject. The auth workspace marker remains unchanged. Existing
demo sessions receive isolated API data on their next request. Legacy shared demo
data remains in the database but is not exposed to demo identities through the
new scope. No deletion or migration was performed. Tests cover cross-identity
reads and mutation attempts, sample seeding, approvals and session budgets.

The nightly-reset claim has been removed from interface and policy text because
there is no scheduled reset. Data retention behavior itself was not changed.
Onboarding now invokes the existing load-sample server action instead of linking
to a query parameter that never seeded anything. Browser verification confirmed real sample creation and redirect.

Current audit verification passed 147 API tests, including the shutdown and demo
isolation additions. Interface copy and onboarding pass lint, types, 21 web tests
and production build. Disposable browser checks verified those surfaces.

TB-020 now stops pending tools at the model step limit before tool execution or
human review. Invalid output on the final step reports invalid_output without
queueing an impossible repair turn. Twenty focused step-limit and run tests pass.

Browser verification confirmed two empty demos become separate seeded workspaces,
with distinct agent IDs and a not-found page for cross-identity navigation. API
tests assert the actual 404 authorization response. Next streamed not-found pages
can have HTTP 200 at the web layer. A disposable non-demo onboarding fixture
confirmed Load sample agent creates a real agent and redirects to Overview.
Empty and loaded dashboards passed axe at 375 and 1440 after fixing invalid empty
sidebar list markup. A login logo accessible-name mismatch was also corrected.

TB-060 now formats FastAPI validation arrays into field-specific messages, capped
at three issues, without exposing submitted input. Two parser tests cover valid,
malformed and oversized issue arrays. Web tests now total 23. The step-limit
addition brings API tests to 150. Audit changes through f0f9563 are pushed. Subsequent case-maintenance and deadline commits are local.

Audit browser evidence is local at
/Users/samanpandey/.codex/visualizations/2026/12/13/01a26daa-353d-72e2-9e73-649a9bb3437b/audit-demo/report.md.
No sessions, credentials or fixture databases are retained as project assets.
No automatic demo retention cleanup was added. The policy text correction has
not received legal review. Legacy shared demo data requires a separately reviewed
retention/deletion decision.

Final login browser scans passed axe with no overflow at 375 and 1440. The initial
accessible-name finding is resolved. All final scanned surfaces have no remaining
non-exempt axe findings. Shared demo rows were retained, and no production changes
or Conduit/Gemini validation were performed.

## Current case-maintenance audit batch

The three audit commits through f0f9563 are pushed to origin/main. TB-008 is addressed with scoped case removal and stale-source rejection in commit 0cd866d. Removal
locks the agent, deletes only its active case, and preserves frozen evaluation
snapshots and trial traces. Prior passing evaluations become stale. Saves from
runs made on an older live version return 409. The dashboard uses an explicit
confirmation before removal. No production data or schema was changed.

Case-maintenance verification passed 25 focused API tests. Browser QA confirmed
that opening the removal confirmation keeps all three cases, explicit confirmation
removes only the chosen case, and the remaining two persist after reload. Four
axe scans at 375 and 1440 passed with no console errors or overflow. Evidence is
local under the visualization workspace audit-cases directory.

A provider-independent model-call deadline is verified with blocked offline models. It wraps the
entire asynchronous generate operation, including token counting and streaming,
with MODEL_CALL_TIMEOUT_SECONDS (default 120). Timeout ends a run with model_timeout
and interrupts an eval without a verdict. No paid-provider validation is involved.
Ambiguous timeouts keep their monetary reservation. Returned usage counters still
cannot reconstruct tokens consumed before a worker crash or interrupted stream.

Final API suite passed 154 tests. Deadline regression tests verified cancellation
and terminal job state for both runs and evals. The default is 120 seconds and
MODEL_CALL_TIMEOUT_SECONDS accepts values greater than zero up to 3600. This is
a call deadline, not a whole-job or tool deadline. Provider retry semantics remain
open. The sample-loading action now refreshes the shared layout. A final Chrome
check verified that IT triage appears in the sidebar immediately after loading
the sample, with no stale No agents yet message. Evidence is in audit-cases/sidebar.cjs
and sample-sidebar-final.png under the local visualization workspace.

## Interrupted paid-call accounting work

Paid calls now persist reserved_tokens on their model span before dispatch.
Recovery charges uncertain spans against the remaining run allowance. Recorded
usage stays actual returned usage, and cost becomes unknown if any paid call has
no confirmed outcome. Fake models retain offline crash recovery without a paid
reservation. This deliberately favors the run limit over automatically issuing
another potentially billed call after an ambiguous failure. Verification passed 31 focused budget, durability and deadline tests with scripted
paid adapters and no external model calls. Historical spans without reservation
metadata cannot retrospectively enforce this allowance.

One-use promotion evidence for TB-025 passed release regression tests. Eval responses expose
promotion_used, and the locked promotion path rejects an eval already referenced
by promotion history. Rollback no longer makes the old eval promotable again.
A fresh eval is allowed, using the existing cache policy. This does not invalidate
all cached trials or permanently ban the rolled-back version.

The complete API suite passed 157 tests after uncertain usage accounting and
single-use promotion changes. Ruff, formatting, Pyright and web lint/types passed.
STATUS now describes offline calibration as deterministic release-logic validation;
live false-failure calibration remains deferred. No tolerance was changed.

The final offline browser flow created a version, evaluated it, promoted it,
rolled it back and reopened the original eval. The page explained that its
evidence was already used and exposed no Promote action. Axe and overflow checks
passed at 375 and 1440 with no page errors. Local evidence is under
/Users/samanpandey/.codex/visualizations/2026/12/13/01a26daa-353d-72e2-9e73-649a9bb3437b/audit-promotion.

## Approval expiry and eval failure classification batch

The user requested multiple related fixes in one commit. This batch adds migration
009 and configurable pending approval lifetimes. Defaults chosen are 24 hours for
regular workspaces and one hour for demos. Existing rows receive requested_at plus
24 hours, so already-old pending approvals will cancel after workers start. No
production migration has run. Only pending requests expire; an approval already
recorded remains durable across queue delays. Workers sweep batches of 100, and
late decisions cancel atomically before returning 409, even without a worker.

Run token exhaustion keeps budget_exceeded and now scores as a behavior failure
in evals. Monetary reservation refusal uses spend_cap and interrupts the eval.
Uncertain paid-call allowance exhaustion uses usage_unknown and remains an
operational interruption. Forbidden tool requests survive scoring when the run
subsequently exhausts its token budget. Provider refusal classification and
retry semantics remain open, with live Gemini validation deferred.

This combined batch passed 161 API tests, 23 web tests, all lint/type/format checks
and a production build. Browser evidence under the local audit-expiry directory
confirmed automatic expiry removes decision controls and renders Request expired,
with clean axe and overflow at 375 and 1440. No production migration ran.
Error codes changed for monetary refusal (spend_cap) and uncertain paid allowance
(usage_unknown). Clients should distinguish those from behavior budget_exceeded.
The separate untracked docs/PROVIDER-NEUTRAL-PLAN.md is a user plan. It was read for
context and not implemented or modified. Conduit and live Gemini validation remain
deferred. All related fixes in this batch are bundled into one commit as requested.

## BYOK (uncommitted, branch byok)

Worktree ~/inCoding/nextgen/tracebase-byok, branch `byok` from main 1d07dd5. Nothing is
committed: the user asked for no commits until they say so. Plan:
docs/PROVIDER-NEUTRAL-PLAN.md (decisions confirmed 2026-12-22). Design: docs/adr/003-provider-neutral-byok.md.
Web contract: docs/BYOK-API.md.

Backend done (T1, T2, T3, T5, T6):
- `provider:model` refs (fake, anthropic, openai incl. compatible base URLs, gemini via
  AI Studio key, vertex optional/server-side). Legacy `fake-*`/`gemini-*` resolve by alias;
  no stored row is rewritten. Sample agent now uses `fake:triage`.
- ModelRouter resolves per run and per model turn: creator's personal key, else workspace
  key, else `model_key_missing` (terminal, no model call). Rotation applies next turn;
  deletion stops the run at its next turn. Eval trials use the eval creator.
- Adapters on the official SDKs (anthropic, openai, google-genai), tested only against
  local HTTP servers (pytest-httpserver). Checkpoint codec registry; checkpoint.py imports
  no SDK; old `gemini` checkpoints decode. Errors mapped and redacted (tested).
- Migration 010: project_model_keys (AES-256-GCM under TRACEBASE_SECRETS_KEY, AAD
  project|provider|scope|owner), project_settings (daily cap), project_spend, runs.provider
  and runs.key_scope. Routes: /settings/model-keys (GET, PUT, DELETE, POST verify),
  /models/providers, /settings/spend (GET, PUT). Demo sessions: 403 on writes.
- Spend: platform pays nothing. demo_spend reservation only for Vertex. BYOK unpriced
  models run with cost unknown. Optional per-project daily cap.
- Deploy: compose `full` profile; docs/DEPLOYMENT.md leads with any container host plus
  Postgres 17; GCP setup creates `tracebase-secrets-key`; deploy.sh enables Vertex only
  with ENABLE_VERTEX=true.

Web (T4) and leftovers, done:
- Settings page (keys per workspace or just me, verify, clear, daily spend cap), version
  form provider picker with an inline no-key hint, and the same hint beside "Eval against
  live" on the agent page when the candidate's provider isn't `available` for the caller
  (`unavailableProvider` in web/lib/models.ts, unit tested).
- Server actions (settings, release, startRun, reviewRequest) use `requireActionUser`: an
  unreachable session store returns a form error instead of the app error page
  (web/lib/action-session.ts, unit tested). Page loads still throw to the error page.
- API test: a priced BYOK run's spend reaching the project daily cap stops the next run
  with `spend_cap` before any provider call (test_byok.py).
- Compose `full` profile verified end to end from a clean volume (project `tracebase-full`):
  migrate and the new `auth-migrate` service exit 0, API /healthz 200, landing and /login
  200, email sign-up via the link in the web log (`EMAIL_LOG_LINKS=true`, compose only),
  sample agent loaded, `fake:triage` run succeeded. Fixes: auth tables were never created,
  production-mode email threw with no provider, `api` image pull error (`pull_policy: never`),
  `BETTER_AUTH_SECRET` now overridable.
- axe (WCAG 2.0/2.1 A, AA) on /login, /app, /app/settings (key forms open), a run page and
  an agent page (version dialog open): clean. Remaining: `color-contrast` on the landing
  footer's decorative aria-hidden wordmark (incidental text, left as designed).
- README updated for BYOK (badge, diagram, stack table, BYOK section, prices.toml).

Not done / not verified: no live provider call was made; prices for OpenAI and the Gemini
API are unverified estimates. Base-URL private-address checks run at save time only.
