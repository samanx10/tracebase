# Audit remediation progress

Source findings are in the local docs/AUDIT.md review against 07ebb1d. This ledger records verified changes without rewriting that review. IDs with overlapping reports are grouped. No deployment or paid-provider validation is included.

| Finding | State | Change and evidence |
| --- | --- | --- |
| TB-001 | Resolved by design (branch `byok`, uncommitted) | The platform no longer pays for model calls (ADR-003). Real models run only on users' own keys (BYOK); without a key, only the free fake models run. The shared daily reservation (DEMO_DAILY_BUDGET_USD, demo_spend) now gates only optional server-funded Vertex turns, which the GCP deploy leaves off (`ENABLE_VERTEX=false`); unpriced Vertex models still fail before dispatch. BYOK calls never touch it; their unpriced models run with cost unknown. An optional per-project daily cap bounds a workspace's own spend. Earlier fix (all paid callers reserved against the shared ceiling) is kept for Vertex. Tests: zero-budget and concurrent reservations on Vertex, BYOK spend recorded per project and never in demo_spend, cap enforcement. |
| TB-002, TB-010 | Fixed locally | Signal-aware server entrypoint stops claims, wakes progress streams and hands blocked jobs back. Real HTTP stream regression verifies shutdown within five seconds and a queued job with no consumed attempt. Docker uses the same entrypoint. Cloud Run validation remains pending. |
| TB-003, TB-004 | Fixed locally | OperationalError, InterfaceError and PoolTimeout reach worker retry/backoff from both run and eval execution. Checkpoint fault tests verify recovery without repeated completed tool calls. |
| TB-006 | Fixed locally | MODEL_CALL_TIMEOUT_SECONDS bounds the complete asynchronous model operation. Blocked-model tests verify cancellation, terminal model_timeout and eval interruption without a verdict. No live provider calls were made. |
| TB-016 | Partially fixed | Stalled model generation is bounded. There is no separate whole-job deadline for arbitrary tools or infrastructure stalls. |
| TB-008 | Fixed locally | Scoped case deletion retains frozen snapshots and traces, stales prior passing gates and excludes the case from future suites. Saving a run from an older live version returns 409. Agent locking serializes removal and saves with promotion. API and browser tests verify removal confirmation and persistence. |
| TB-009 | Partially fixed | Database failures retry. Provider failures now map to terminal codes (model_auth_failed, model_rate_limited, model_not_found, model_bad_request, model_refused, model_error) after the SDKs' own two retries; evals stop without a verdict on operational codes. Interrupted-trial recovery after provider failures remains open. |
| TB-011, TB-014 | Fixed locally | Root ignore rule covers deploy/gcp/.db-password. File is absent from the current tracked index. This does not establish whether any historical credential needs rotation. |
| TB-012, TB-013 | Fixed locally | Anonymous API projects derive from the verified subject. Cross-identity read and mutation tests pass. Existing shared demo rows are retained but no longer visible to anonymous identities. |
| TB-031 | Fixed locally | Removed unsupported nightly-reset claims. Retention behavior remains unchanged. |
| TB-034 | Fixed locally | Onboarding sample button invokes the existing load-sample server action. |
| TB-015 | Fixed locally | Exhausted eval jobs and fatal eval handlers close unfinished child runs and open spans within the fenced transaction. Exhaustion tests cover run and eval state. |
| TB-019 | Fixed for newly dispatched paid calls | Persisted token allowance prevents interrupted paid calls from receiving another full allowance. Confirmed usage remains actual usage and uncertain paid cost stays unknown. Offline fake calls retain crash recovery. Existing historical spans without reservation metadata cannot be reconstructed. |
| TB-025 | Fixed locally | Promotion evidence is single-use. Used evals stay non-promotable after rollback, and the locked API path rejects reuse. A new evaluation can still promote. No migration was required. |
| TB-026 | Claim corrected, live calibration deferred | STATUS now describes deterministic offline comparisons as release-logic checks, not a measured false-failure rate for sampling providers. Zero tolerance remains uncalibrated for live models. |
| TB-023 | Fixed locally | Migration 009 adds pending approval deadlines, worker expiry cleanup, and locked late-decision rejection. Expiry cancels the waiting run/job without tool execution. Defaults are 24 hours regular and one hour demo. Old pending rows use requested_at plus 24 hours. |
| TB-024 | Partially fixed | Token exhaustion now scores as failed behavior with forbidden-tool evidence retained. spend_cap and usage_unknown interrupt evals operationally. Provider refusal classification remains open. |
| TB-027 | Partially fixed by prior recovery work | Connection/pool errors while closing spans reach job retry. Paid unknown usage is conservatively reserved. Lost returned usage cannot be reconstructed after a failed write and process loss. |
| TB-028 | Fixed by prior TB-017 accounting | Exhausted run and eval cleanup preserves confirmed span usage and known costs. |
| TB-020 | Fixed locally | Tool requests on the last model step fail before tool execution or approval. Invalid final output retains invalid_output. Tests cover low-risk and high-risk tools and final invalid JSON. |
| TB-017 | Fixed locally | Normal completion and give-up share span-based usage totals. Exhaustion tests verify recorded tokens and known cost persist. |
| TB-032 | Fixed in 20302c3 | Version submissions normalize browser line endings. Unchanged version rejected in browser verification. |
| TB-033 | Fixed in 20302c3 | Failed case and version submissions retain drafts. Verified with invalid rules and duplicate versions. |
| TB-059 | Fixed in 20302c3 | Agent details expose the actual rollback destination, guard the expected live version and distinguish section load failures from empty results. |
| TB-060 | Fixed locally | FastAPI validation arrays retain field-specific messages, bounded to three issues and excluding submitted values. Parser regression tests pass. |
| TB-062 | Fixed in 20302c3 | Run details expose saved_case_id and replace the save form after reload. |

Provider retries (TB-005, TB-018, the rest of TB-009), whole-job deadlines (the rest of TB-016) and the replay policy (TB-007) shipped in Phase 8 (below). Still open: provider refusal classification (TB-024), lost usage after a failed write plus process loss (TB-027, accepted), historical spans without reservation metadata (TB-019, accepted), and real Gemini validation.

Verification for the latest batches passed 150 API tests and 23 web tests, Ruff,
formatting, Pyright, ESLint, TypeScript and production build. Browser checks used
disposable offline fixtures. Demo isolation, sample creation and onboarding were
exercised at 375 and 1440. See the local audit-demo evidence directory referenced
in handoff.md. A streamed Next not-found page can return HTTP 200, while the API
returns 404 for cross-identity reads. Existing data was retained.

Case-maintenance and model-deadline batches passed 154 API tests. Case removal
passed browser confirmation, keyboard and reload tests with four clean axe scans.
A sidebar refresh gap after sample loading found by QA was corrected by
revalidating the shared layout. A final Chrome check verified the loaded agent
appears immediately in navigation. No production case data was removed.

Approval-expiry and budget-classification batch passed 161 API tests, 23 web tests,
Ruff, formatting, Pyright, ESLint, TypeScript and production build. A worker-driven
expiry browser check verified Request expired and absence of decision controls,
with clean axe and overflow checks at 375 and 1440. All migrations and fixtures
were local and disposable. No Conduit or live Gemini validation was performed.

## Phase 8 (audit 2)

Findings are in `docs/phase-8/AUDIT.md` (audit 2, 2026-12-23); the plan is
`docs/phase-8/PLAN.md`, and what didn't ship is in `docs/phase-8/LEFTOVERS.md`. Merged on
`phase-8/merge` from W8 (foundation), W7 (runtime), W6 (authoring) and W9 (Conduit link).
Checks on the merge: 614 API tests passed (2 opt-in live Conduit tests skipped), ruff,
format, pyright 0 errors; 137 web tests, ESLint, TypeScript and a production build; the
shared-auth and docs-lint scripts. No browser walkthrough of the merged UI, no GitHub CI
run and no paid provider call were made. Cross-product rows list the Tracebase side; the
Conduit side is tracked in Conduit's ledger.

Final fixes after QA and code review (2026-12-24), each with tests: a cancel that lands
while a Conduit `tools/call` is in flight now ends the run and records the hold as
cancelled, then withdraws it (before, the hold stayed pending and approvable in Conduit),
and a cancel just before a local review stops without a request; the run page keeps Cancel
for a run waiting for approval. A save that keeps the stored Conduit secret needs the same
client ID and gateway URL (the secret is never tested against a new host), and changing who
calls Conduit is refused (409 `conduit_holds_pending`) while holds made through the current
identity are pending. `refresh-specs` keeps the live version's output contract and records
it as the base. Output schemas: `pattern` is matched with RE2, `patternProperties` and
patterns RE2 can't run are refused, answers are capped at 100,000 characters, and the
```json fence is removed without a regex (the old pattern backtracked cubically on long
whitespace, in the triage path too). Cancel takes a run's pending approvals before its job,
the order the review route, the expiry sweep and the Conduit resolver use. Case import
stops reading at 501 rows and turns over-deep JSON into row errors. Web: the Conduit test
error isn't printed twice, the JSONL template follows the agent's schema, and the hidden
file input is out of the accessibility tree. Checks: 626 API tests passed (2 opt-in
skipped), ruff, format, pyright; 139 web tests, ESLint, TypeScript and a production build;
docs-lint; shared-auth against Conduit `main`, plus `app.migrate` on a fresh database.
The 8 sign-in files Conduit's Phase 8 merge changed were then ported or explained, and
shared-auth passes against that merge (LEFTOVERS T-L37).

| Finding | State | Change and evidence |
| --- | --- | --- |
| TUX-01, TPR-01 | Fixed | `/app/agents/new` from templates (`app/templates.py`, `GET /agents/templates`), slug suffix, provider default, starter cases. `tests/test_authoring.py` |
| TPR-02, TBE-02, TUX-02 | Fixed | Generic input (`input`, `ticket` alias) and output contracts (`triage`, `text`, `json` with a schema; `runtime/output.py`), JSON-path expectations (`runtime/expectations.py`), per-agent sample input. Old versions keep their hashes. `test_output_contracts.py`, `test_authoring.py` (the JSON extractor template runs its sample to valid JSON offline) |
| TUX-03 | Fixed | Run form on the agent page with the sample prefilled, example chips, `?run=prefill` |
| TUX-13 | Fixed | First-run checklist with "Try a bad change" and "Add a risky tool" preset versions |
| TUX-22, TPR-17 | Fixed | `PATCH /agents/{id}` rename and archive, "Show archived"; Overview is a compact agent list |
| TBE-11 | Fixed (rename, archive, retention); hard delete deferred | Archive (W6) and `RUN_RETENTION_DAYS` sweep keeping eval-referenced runs (`app/retention.py`) |
| TPR-03 | Fixed | `version_id` on runs, playground runs excluded from metrics and live counts, version picker |
| TUX-04, TUX-05, TUX-09 | Fixed | Full-page version editor from any version, local draft, dirty-close confirm, live line diff, "Save and eval against live" |
| TPR-16 | Partly fixed | Multi-hunk diff; arbitrary `?a=&b=` comparison deferred |
| TUX-08 | Fixed | Promote and Roll back confirm with the evidence |
| TUX-19 | Fixed | Toaster in the shell, toasts on save, promote, rollback, case and key actions |
| TPR-14 | Fixed (policy); calibration deferred | Per-agent release policy `{trials, tolerance}` copied into each eval; live calibration needs live model runs |
| TPR-07, XDX-23 | Fixed (Tracebase side) | Tool-spec hash in `content_hash` (old formula in `equivalent_hashes`) and in the eval cache key; drift banner and refresh; risk from `_meta conduit/risk` with the readOnlyHint fallback |
| TPR-06, TUX-07 | Fixed | Case import (JSONL, CSV, lines; 500 rows; dry run), `PATCH` cases, export that round-trips, Add-cases sheet. `test_cases_io.py` |
| TUX-06, TUX-20 | Fixed | `is_live_version` gating, input-only saves from older versions, SaveCaseForm with a required category, tool checkboxes and a name |
| TPR-21 | Fixed | `cases/export.jsonl` and `trace.json` downloads |
| TPR-09 | Fixed | Provider 429, 5xx and timeouts re-enqueue the eval with backoff and Retry-After; scored trials are kept. `test_run_control.py` |
| TPR-10, TBE-08 | Fixed | Bounded trial concurrency (default 4, per project) with deterministic aggregation; eval cancel and resume |
| TPR-11 | Fixed | Replay matches by tool and arguments anywhere; low-risk local tools fall back to live and are reported as a change |
| TUX-26, TUX-27 | Fixed | "Rerun without cache" only after an error or failure, with a cost confirm; eval header shows the agent and created time |
| TPR-15 | Fixed | Known cost plus unpriced count, eval spend, daily series |
| TPR-20 | Deferred | Scheduled evals and drift checks (LEFTOVERS T-L21) |
| TPR-05, TUX-10, TBE-10 | Fixed | `GET /runs` filters and keyset cursor, `/app/runs`, approvals cursor, evals and promotions paging, LATERAL agent counts. `test_runs_list.py` |
| TBE-01, TPR-04, TUX-11 | Fixed | `POST /runs/{id}/cancel`, `/rerun`, `/evals/{id}/cancel`, `/resume`; RunControls and EvalControls on the run and eval pages |
| TPR-08, XDX-05 | Fixed (Tracebase side) | Cancel calls `holds.withdraw` (Conduit `withdraw_call`) after the cancel commits, `withdraw_state` retried by the poller; a cancel that lands during the `tools/call` is seen when the hold is parked, which records it cancelled and withdraws it (`test_a_cancel_during_the_held_call_cancels_the_hold_and_withdraws_it`); needs Conduit's W3 |
| TUX-12, TUX-18 | Fixed | Overview poller while anything is active; approval expiry countdown and inline Approve/Deny |
| TUX-24, TUX-23 | Fixed | Copy, wrap and raw toggles, span depth, `#span-<id>` links; `<TimeAgo>` |
| TPR-22 | Fixed | `ToolContext.idempotency_key` for local tools and `_meta.idempotency_key` on Conduit calls; exactly-once is not promised |
| TBE-04 | Fixed | Hold polling and expiry in their own housekeeping loop; `poll_due` 5 at a time with a 5 s timeout. `test_worker_loop.py` (blackholed Conduit) |
| TBE-09 | Fixed | Runs retry provider errors on early attempts; 402 and insufficient quota are terminal (`model_quota_exceeded`) |
| TPR-12 | Fixed | `RUN_DEADLINE_SECONDS`, `EVAL_DEADLINE_SECONDS`, `TOOL_TIMEOUT_SECONDS`. Deadlines restart on each claim |
| TBE-05 | Fixed | Per-row savepoints in `expire_pending`; poison-row test |
| TBE-06 | Fixed (soft cap) | `jobs.project_id`, fair claim, backlog cap, creation token bucket (`app/quotas.py`). `test_quotas.py` |
| TBE-07 | Fixed | Dedicated worker pool; lease at least 3 x pool timeout, checked at start |
| TBE-14, TBE-15 | Fixed | Refuses to start on pending migrations, `/readyz`, JSON logs with request, job, run and eval ids. `test_ops.py` |
| TBE-21 | Fixed | SSE lifetime with `event: reauth`, per-user stream cap (per process) |
| TPR-19 | Fixed (webhooks); email deferred | Webhook endpoints, sealed secrets, HMAC, outbox with retries. `test_webhooks.py` |
| XDX-17 | Fixed | Token route disabled, placeholder secrets refused on public origins, shared `client-ip.ts`, `scripts/check-shared-auth.sh` |
| TBE-03, TPR-13 | Fixed | `tbk_` API tokens with scopes; `docs/CI-GATE.md` and `scripts/tracebase-gate.sh`. `test_api_tokens.py` |
| TBE-13 | Fixed | Roles, `require_role`, admin-only settings, members-may-promote toggle, `settings_events`. `test_roles.py` |
| TPR-18, TUX-15 | Fixed | Better Auth organizations, invitations, Members, project switcher, Project rename; teammate copy now true |
| TBE-16, XDX-22 | Fixed | `app/net.py` connect-time peer check for model clients, ConduitClient and webhooks. `test_net.py` |
| TBE-12 | Fixed | `Idempotency-Key` on runs, evals and versions with unique partial indexes. Rerun has none yet |
| TBE-17, TBE-18 | Fixed | Model-key preflight (409 `model_key_missing`); Conduit snapshot taken outside the DB connection (`conduit.routes.snapshot`, shared by agent and version creation) |
| TBE-19 | Fixed | Malformed token JSON is `conduit_protocol` |
| TBE-20 | Fixed | `tests/test_authz_matrix.py` over every route (Phase 8 routes included at merge) |
| TUX-14 | Fixed | `/demo` |
| TUX-16 | Fixed | Default scope, prefix warnings, verify on save, "Try it" |
| TUX-21 | Fixed | Page bar, split-pane run page, command palette |
| TUX-25 | Fixed | `app/app/error.tsx` |
| TPR-24 | Fixed (env); values are the owner's decision | `SITE_GITHUB_URL`, `SITE_CONTACT`, passed by `deploy/gcp/deploy.sh` when set |
| TPR-23 | Fixed (STATUS, AUDIT-PROGRESS, docs); handoff.md not rewritten in this merge | |
| XDX-01, XDX-09, XDX-10, TUX-17 | Fixed (Tracebase side) | Paste or `#conduit=` link, URL normalisation, test before save with "Save anyway", health line, disconnect confirm, secret optional on update |
| XDX-02, XDX-18 | Fixed (Tracebase side); joint workflow not yet run on GitHub | `up.sh seed/docs/token`, contract fixtures and `test_conduit_contract.py`, `.github/workflows/joint.yml` |
| XDX-04, XDX-21 | Fixed (Tracebase side) | Sample check for `INV-5512`, structured `conduit_not_granted` with a grants link, search-only sample variant |
| XDX-07 | Fixed (Tracebase side) | `_meta.trace_url` and `caller` on every call |
| XDX-08 | Fixed | `POST /runs/{id}/conduit/refresh`, "Check Conduit now", 15 s cap while viewed |
| XDX-12, XDX-13 | Fixed (Tracebase side) | Retry by risk, Retry-After up to 5 s, `conduit_transient` spans not saved as cases |
| XDX-15 | Fixed | Per-agent Conduit identity |
| XDX-16 | Fixed | Disconnect resolves holds as `conduit_disconnected` after one withdraw attempt |
| XDX-19 | Fixed | README and DEVELOPMENT lines corrected; `scripts/docs-lint.sh` |
| XDX-20 | Fixed (Tracebase side) | Settings says when `CONDUIT_URL_ALLOW_PRIVATE` is needed and that localhost means the Tracebase server |
| XDX-24 | Fixed | `docs/GLOSSARY.md`; Conduit outcomes stored as `rejected` |
| XDX-25 | Fixed (Tracebase side); shared UI kit deferred | Sidebar Conduit link when connected; auth drift check |
| XDX-03, XDX-06, XDX-11, XDX-14 | Conduit side | Tracked in Conduit's ledger |
