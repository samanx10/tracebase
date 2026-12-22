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

Next priorities are provider retries (TB-005/TB-018 and remaining TB-009), unknown-usage accounting (TB-019), whole-job deadlines (remaining TB-016), and replay policy (TB-007). Check remaining findings individually against current code before implementing them. Conduit integration and real Gemini validation remain deferred.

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
