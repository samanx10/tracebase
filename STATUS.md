# Status

What is real today, step by step. Honest levels, updated as things change. Resume and
landing-page claims only use steps at **R** or above.

**Levels** (working definitions until PRODUCT.md settles them):
**S** stub: the step works end to end but is deliberately simplified and labelled `STUB` in the code.
**N** naive: a real implementation with known gaps. **R** real: production-shaped, tested on its
failure paths. **H** hardened: measured, load- and failure-tested.

_Updated 2026-12-22 (Phase 5: Conduit tools over MCP, held calls approved in Conduit, joint local stack; branch `phase-5`, uncommitted)._

## Release loop (F1–F11)

| Step | What | Level | Where it stands |
| --- | --- | --- | --- |
| F1 | Create agent and immutable versions | N | Agents, versions with content hashes, live pointer (deferred FK). Sample agent loads idempotently with 3 seeded cases |
| F2 | Durable run | R | Postgres job queue (ADR-002): enqueued with the run in one transaction, `SKIP LOCKED` claims, leases with heartbeat, fencing tokens, retries with backoff, give-up after 3 attempts, graceful shutdown hands jobs back. Checkpoint per model turn; tool calls recorded by `(run, step, call)` so finished ones replay instead of re-running; high-risk tools with an unknown outcome are not retried. Status machines enforced by a trigger. Evals resume without re-running scored cases. Tested by crashing at exact points (10 tests) and by `kill -9` on a real worker process: killed after the tool finished, a second worker resumed and the tool ran once. Not yet run against the deployed service |
| F3 | Model and tool calls | N | Provider-neutral `ModelClient` with `provider:model` refs (ADR-003, branch `byok`, uncommitted): offline `fake:triage`, and on users' own keys (BYOK) Anthropic, OpenAI or any compatible endpoint, Gemini (AI Studio); Vertex AI optional and server-side. Keys sealed per workspace or per user, resolved every model turn; adapters tested against local HTTP servers only, never live. Structured `TriageResult`, one output retry, confirmed token usage across attempts, conservative reserved allowance for interrupted paid calls, `max_steps`, bad tool args sent back to the model, ungranted tools refused |
| F4 | Trace view | N | Model and tool spans inherit parents through contextvars. Tested nested parallel branches, exception cleanup, recovery and stale-worker rejection. Live waterfall via SSE with polling fallback, per-model usage and cost, and time to first visible output on streamed turns. [Local measurements](docs/DEVELOPMENT.md#tracing-overhead) |
| F5 | Approval pause | N | High-risk requests park the checkpoint and job until approval, denial or cancellation. Pending requests expire after configurable deadlines. Local reset simulation only. Review history and exact arguments recorded. Low-risk tools still run automatically |
| F6 | Save as case | N | Finished runs snapshot completed tool calls and the expected category. Both sides replay matching calls. Unrecorded calls block promotion. Seeded cases still use live tools |
| F7 | New version | N | Edit prompt, model, tools, steps; identical content refused; numbered under a row lock |
| F8 | Evals | N | Category and schema checks plus optional required and forbidden tools. Per-check evidence stored. [Offline regression suite](docs/DEVELOPMENT.md#regression-suite) covers 25 cases. Frozen suites and three resumable trials per side. Matching results reuse the original trace. Fresh reruns can bypass the cache |
| F9 | Gate | N | Rejects failed safety trials, replay mismatches, 3/3 to 0/3 regressions and mean drops above tolerance. Deterministic offline A/A checks validate release logic only. Zero tolerance is uncalibrated for live model variance |
| F10 | Promote and roll back | N | Promotion needs an unused passing eval against the current live version and suite with three trials per side; compare-and-set pointer flip; append-only history; rollback undoes the last promotion |
| F11 | Metrics | S | Per-version runs, success rate, p50/p95, tokens, cost (unknown stays unknown), computed on read over a window. Later: rollups |

## Platform

| Area | Level | Where it stands |
| --- | --- | --- |
| Auth (Google, GitHub, email + password, demo) | R | Better Auth, enumeration-safe, rate-limited, verified-email linking. Tested in the browser locally |
| API tests | N | 161 pytest tests against real Postgres (schema constraints and status transitions, every failure path above, crash and resume, project isolation, demo caps) |
| Types and lint | N | ruff + pyright (app, tests and benchmarks, 0 errors) |
| App UI | N | Overview with review queue and recent tickets, run decisions and trace, version editor, evals and per-version latency comparison |
| CI | N | `.github/workflows/ci.yml`: API lint, format, types, tests on Postgres 17; web lint, types, tests, build; both images build. Passed at b15d576, before the Phase A closeout |
| Deploy | N | Live on Cloud Run (web at tracebase.samanp.xyz) via `deploy/gcp/*.sh`. The queue worker runs inside the API process, so the API keeps `--no-cpu-throttling` |
| Conduit integration | N | _2026-12-22, Phase 5._ A project connects one Conduit agent (Settings: gateway URL, web URL for links, client id, secret sealed with AES-256-GCM like model keys, write-only; Test lists the granted tools). Versions list Conduit tools as `conduit.<tool>` and freeze their specs when saved; models see `conduit__<tool>`. Calls go over MCP (stateless JSON-RPC, cached client-credentials token, one refresh on 401) with the run id as `trace_id`; spans carry Conduit's audit id, decision and round trip, and link to Conduit's audit filtered to the run. Refusals reach the model as tool errors. Approval happens in Conduit only: a `PENDING_APPROVAL` parks the run, the worker polls `get_call_status` (5 s doubling to 60 s, never re-sends the call), and resumes with the result, a `REJECTED` error (rejected or expired), or `conduit_stuck` (approved but not run for a minute). Evals replay recorded Conduit results only; an unrecorded call is `replay_mismatch`. Offline demo: the fake model follows a planted instruction in retrieved text, so Conduit's hold is visible without a model key. 16 tests against a stand-in gateway plus an opt-in live test against the real one (`CONDUIT_LIVE`, passes). Joint stack: `deploy/joint/up.sh`. Measured locally (joint stack in Docker Desktop on a Mac, 100 paced `search_documents` calls, `benchmarks/conduit_latency.py`): client round trip p50 8.70 ms / p95 10.82 ms, of which Conduit's gateway is p50 2.87 ms and its pipeline excl. execute p50 1.36 ms. **Gap:** cancelling a run here leaves the hold pending in Conduit; Conduit tool specs aren't part of the version hash |
| Budget alert | S | Created by `setup.sh`; not re-checked since deploy |

## Known gaps, worst first

Audit remediation is tracked in `docs/AUDIT-PROGRESS.md`. Paid-model reservations now
cover all callers. Database blips retry, and exhausted evals close child runs.
Signal-aware shutdown releases blocked jobs. Anonymous API data is isolated by identity.

1. Conduit integration runs locally only (joint compose stack); hosting is deferred. The
   local `reset_password` is still a simulation; Conduit's acts on its mock accounts.
2. Streaming was verified through the standalone web server and API locally. Cloud Run
   streaming and real provider timing remain unverified. Apply migrations through 009 before starting the new workers.
3. Durability hasn't been exercised on the deployed service yet (the `kill -9` test ran locally).
   A run queued while every Cloud Run instance is scaled to zero waits for the next request.
4. A low-risk tool interrupted mid-call runs again on resume (at-least-once). Only high-risk tools
   are at-most-once. Unknown outcomes require manual verification.
5. Real provider first-answer validity and pricing checks pending (Anthropic, OpenAI,
   Gemini, Vertex: no live call has been made). The offline benchmark exercises the parser
   only. The platform pays for no model calls: BYOK turns use the user's key, the shared
   daily reservation applies only to optional server-funded Vertex turns, and an optional
   per-project daily cap applies to all paid turns. Prices in prices.toml are dated
   estimates to check before relying on.
6. Runs anywhere: compose `full` profile (db, migrate, api, web) and any container host
   plus Postgres 17 (docs/DEPLOYMENT.md). GCP scripts are one option; Vertex is off unless
   `ENABLE_VERTEX=true`. Apply migrations through 010 and set `TRACEBASE_SECRETS_KEY`
   before enabling BYOK. Web: Settings (keys per workspace or just me, verify, daily cap),
   provider picker in the version form, and a no-key hint beside "Eval against live".
   The compose `full` stack (db, migrate, auth-migrate, api, web) was brought up from a
   clean volume: email sign-up, sample agent and a `fake:triage` run succeeded through the
   containers, and axe found no serious or critical issues on BYOK pages.
