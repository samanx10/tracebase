# Audit remediation progress

Source findings are in the local docs/AUDIT.md review against 07ebb1d. This ledger records verified changes without rewriting that review. IDs with overlapping reports are grouped. No deployment or paid-provider validation is included.

| Finding | State | Change and evidence |
| --- | --- | --- |
| TB-001 | Fixed locally | All paid callers now reserve against the existing shared daily ceiling. Unpriced models fail before dispatch. Tests cover signed-in and demo callers at zero budget, plus concurrent reservations. Existing setting DEMO_DAILY_BUDGET_USD and demo_spend ledger are retained for compatibility. |
| TB-002, TB-010 | Fixed locally | Signal-aware server entrypoint stops claims, wakes progress streams and hands blocked jobs back. Real HTTP stream regression verifies shutdown within five seconds and a queued job with no consumed attempt. Docker uses the same entrypoint. Cloud Run validation remains pending. |
| TB-003, TB-004 | Fixed locally | OperationalError, InterfaceError and PoolTimeout reach worker retry/backoff from both run and eval execution. Checkpoint fault tests verify recovery without repeated completed tool calls. |
| TB-009 | Partially fixed | Database failures retry. Provider failures and interrupted-trial recovery after provider failures remain open. |
| TB-011, TB-014 | Fixed locally | Root ignore rule covers deploy/gcp/.db-password. File is absent from the current tracked index. This does not establish whether any historical credential needs rotation. |
| TB-012, TB-013 | Fixed locally | Anonymous API projects derive from the verified subject. Cross-identity read and mutation tests pass. Existing shared demo rows are retained but no longer visible to anonymous identities. |
| TB-031 | Fixed locally | Removed unsupported nightly-reset claims. Retention behavior remains unchanged. |
| TB-034 | Fixed locally | Onboarding sample button invokes the existing load-sample server action. |
| TB-015 | Fixed locally | Exhausted eval jobs and fatal eval handlers close unfinished child runs and open spans within the fenced transaction. Exhaustion tests cover run and eval state. |
| TB-020 | Fixed locally | Tool requests on the last model step fail before tool execution or approval. Invalid final output retains invalid_output. Tests cover low-risk and high-risk tools and final invalid JSON. |
| TB-017 | Fixed locally | Normal completion and give-up share span-based usage totals. Exhaustion tests verify recorded tokens and known cost persist. |
| TB-032 | Fixed in 20302c3 | Version submissions normalize browser line endings. Unchanged version rejected in browser verification. |
| TB-033 | Fixed in 20302c3 | Failed case and version submissions retain drafts. Verified with invalid rules and duplicate versions. |
| TB-059 | Fixed in 20302c3 | Agent details expose the actual rollback destination, guard the expected live version and distinguish section load failures from empty results. |
| TB-060 | Fixed locally | FastAPI validation arrays retain field-specific messages, bounded to three issues and excluding submitted values. Parser regression tests pass. |
| TB-062 | Fixed in 20302c3 | Run details expose saved_case_id and replace the save form after reload. |

Next priorities are model-call deadlines and retries (TB-005/TB-006/TB-016/TB-018), and case maintenance/replay policy (TB-007/TB-008). Check remaining findings individually against current code before implementing them. Conduit integration and real Gemini validation remain deferred.

Verification for the latest batches passed 150 API tests and 23 web tests, Ruff,
formatting, Pyright, ESLint, TypeScript and production build. Browser checks used
disposable offline fixtures. Demo isolation, sample creation and onboarding were
exercised at 375 and 1440. See the local audit-demo evidence directory referenced
in handoff.md. A streamed Next not-found page can return HTTP 200, while the API
returns 404 for cross-identity reads. Existing data was retained.
