# Tracebase: local development

Runs agents durably, traces every step with cost, and blocks a new version unless regression evals pass.

| Dir | What |
| --- | --- |
| `web/` | Next.js 16 app: landing page, sign-in (Better Auth), onboarding, protected `/app` |
| `api/` | FastAPI service: agents, versions, runs and their traces (`app/server.py`), the agent runtime (`app/runtime/`), tools (`app/tools/`), SQL migrations (`migrations/`). Auth (`app/auth.py`, `app/main.py`) comes from the kit |
| `docs/adr/` | Architecture decisions |

Auth code in `web/` and `api/` comes from the shared kit (`../kit`); see its README before editing it.

## Run locally

Needs Docker, Node 22+, pnpm 10, uv.

```bash
docker compose up -d --wait                 # Postgres on 127.0.0.1:15432

cd web
cp .env.example .env.local                  # then set BETTER_AUTH_SECRET
pnpm install
pnpm auth:migrate                           # creates the auth tables
pnpm dev                                    # http://localhost:3002

cd ../api
uv sync
uv run python -m app.migrate                # applies migrations/*.sql
uv run python -m app.serve                  # http://localhost:8000 (healthz, me, agents, runs)
```

## Sign-in setup

Email + password and "Continue as demo" work with no extra setup. Confirmation and reset links are printed to the `pnpm dev` log until an email provider is set.

| Method | What to set in `web/.env.local` |
| --- | --- |
| Google | `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`. Redirect URI `http://localhost:3002/api/auth/callback/google`, scopes `openid email profile` |
| GitHub | `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET`. Callback `http://localhost:3002/api/auth/callback/github`, one OAuth app per environment |
| Email delivery | `RESEND_API_KEY`, `EMAIL_FROM` (a domain verified in Resend). Required in production |

Buttons for a provider appear once both of its values are set. Restart `pnpm dev` after editing the file.

Auth code lives in the shared kit (`../kit`). Edit it there, then run `node ../kit/sync.mjs .` from the repo root.

## The model

Runs use `fake:triage` by default: a deterministic offline model that searches the runbooks and returns a valid `TriageResult`. No network, no cost, same trace every time.

Real models run on your own key (BYOK, ADR-003). Versions name a model as `provider:model` (`anthropic:claude-sonnet-5-6`, `openai:gpt-5-mini`, `openai:llama3.1:8b` against a local Ollama, `gemini:gemini-3.5-flash`). To store keys locally, set in `api/.env` either a real sealing key or the dev flag:

```
TRACEBASE_SECRETS_KEY=<openssl rand -base64 32>
# or, local only: TRACEBASE_INSECURE_DEV_SECRETS=true
# for a local OpenAI-compatible server: MODEL_BASE_URL_ALLOW_PRIVATE=true
```

then add a key in Settings (workspace or personal). The API contract is docs/BYOK-API.md. Vertex AI stays available as a server-side provider (`vertex:gemini-…`) with `GOOGLE_CLOUD_PROJECT` and `gcloud auth application-default login`. Models priced in `app/runtime/prices.toml` report cost; any other model shows cost "unknown" rather than $0 until you add it.

The fake reads two lines of the system prompt, so prompt changes can make it better or worse offline: it only searches when the prompt mentions runbooks, and only uses the categories the prompt names. Removing `security|` from the sample prompt is the quickest way to watch the eval gate fail.

## Runs and the job queue

Starting a run or an eval only queues it (a row in `jobs`, written with the run). A worker executes it: by default one runs inside the API process, so `uv run python -m app.serve` is all you need. To run workers separately, set `WORKER_ENABLED=false` in `api/.env` and start any number of `uv run python -m app.worker`. Kill a worker mid-run and another resumes the run from its last checkpoint once the lease expires (`JOB_LEASE_SECONDS`, default 30). Design: [ADR-002](adr/002-postgres-job-queue.md).

## The release loop

`/app/agents/<id>` is where a change ships: **New version** (immutable), **Eval against live** (every case on both versions), then **Promote** if the gate passes, or **Roll back**. Save any run as a case from its page. `/app/metrics` shows per-version numbers from real runs. What's stubbed and what's real is in [`STATUS.md`](../STATUS.md).

After pulling, apply new migrations: `cd api && uv run python -m app.migrate`.

## App UI

The signed-in app is built from shadcn/ui components (`web/components/ui/`) themed with the tokens in `web/app/globals.css`. Read `../APP-UI-GUIDE.md` (workspace root) before changing any `/app` screen. Add a component with `pnpm dlx shadcn@latest add <name>`, then rename `bg-muted`/`bg-accent` in it to `bg-raised` (the guide explains why).

## Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| Sign-in returns `INVALID_ORIGIN` | `BETTER_AUTH_URL` doesn't match the origin the app is served from (port included) | Set it to the exact URL in the browser bar, restart `pnpm dev` |
| Google shows `redirect_uri_mismatch` | The OAuth client's redirect URI differs from `<BETTER_AUTH_URL>/api/auth/callback/google` | Add the exact URI in the Google Cloud console |
| Sign-up fails in production with "Email is not configured" | `RESEND_API_KEY` or `EMAIL_FROM` missing. This is deliberate: dropping confirmation links silently would lock every new user out | Set both; `EMAIL_FROM` must use a domain verified in Resend |
| A page shows "Something went wrong", console says `ECONNREFUSED 127.0.0.1:15432` | The Postgres container stopped (it happens when Docker's VM is shut down under memory pressure) | `docker compose up -d --wait`. Data lives in a volume, nothing is lost |
| Every page 500s, `pnpm dev` prints a Turbopack `FATAL` with `exit code 0xc0000142` | Windows couldn't start Turbopack's helper process, usually when the machine is short on memory or process resources. Not a code error | Stop the dev server, free memory, start it again. If it persists, delete `web/.next` (build cache only) and restart |
| API won't start on Windows: `PoolTimeout`, log says psycopg can't use `ProactorEventLoop` | uvicorn picks the Proactor event loop on Windows, which psycopg's async mode can't use | Start with `uv run python -m app.serve` (pins the selector loop), not `uvicorn` directly |
| A run stays `queued` | No worker is running: the API was started with `WORKER_ENABLED=false` and no `app.worker` process is up | Start `uv run python -m app.worker`, or unset `WORKER_ENABLED` |
| `pnpm add` fails with `EBUSY: resource busy or locked` | The dev server holds files in `node_modules` open (Windows) | Stop `pnpm dev`, install, start it again |
| Dev servers started from Claude Code stop by themselves | Claude Code stops idle background shells when the system is critically low on memory | Restart them; run long-lived servers in your own terminal instead |

## Checks

```bash
scripts/check-shared-auth.sh   # sign-in code shared with Conduit (CONDUIT_DIR, default ../conduit)
scripts/docs-lint.sh           # fenced shell blocks marked "# ci-check" in the docs
cd web && pnpm lint && pnpm next typegen && pnpm tsc --noEmit && pnpm test && pnpm build
cd api && uv run ruff check . && uv run ruff format --check . && uv run pyright && uv run pytest
```

CI runs the same on every push (`.github/workflows/ci.yml`). The web tests include
`lib/workspace-sql.test.ts`, which uses the dev Postgres on 127.0.0.1:15432
(`WEB_TEST_DATABASE_URL` overrides; it is skipped when unreachable). Deploying:
[`DEPLOYMENT.md`](DEPLOYMENT.md).

## Shared auth with Conduit

The files in `scripts/shared-auth.lock` are either `shared` (byte-identical to Conduit's
copy) or `tracked` (they differ on purpose; the note says how). After porting a Conduit
change, or consciously skipping it, run `scripts/check-shared-auth.sh --update` and commit
the lock. CI has no Conduit checkout, so it checks only Tracebase's shared copies.
`web/lib/email.ts` is still `tracked`: it reads `EMAIL_LOG_LINKS`, not Conduit's
`EMAIL_LOG_ONLY`.

## Projects, members and roles

A project is a Better Auth organization. `pnpm auth:migrate` runs Better Auth's migration
(`organization`, `member`, `invitation`, `session.activeOrganizationId`) and then
`web/scripts/migrate-workspaces.ts`, which turns every legacy `user.workspaceId` into an
organization with the same id (so all API rows keep working) and makes its user the
owner. It is idempotent, and sign-in adopts a missed one lazily.

Every token carries `role` (`owner`, `admin`, `member` or `demo`) from the active
membership. Members run, build and evaluate, and keep their own personal keys. Admins and
the owner also manage people, workspace keys, the spend cap, the Conduit connection,
webhooks, API tokens and release access (Settings, "Release access": members may promote
and roll back, default off). Invite people from Settings, Members; invitations expire
after 7 days. Removing someone takes effect within 15 minutes (the JWT lifetime). Admin
changes to settings are in Settings, Activity (`GET /settings/events`); member changes
happen in Better Auth and are not in that log.

## API tokens

Settings, API tokens (admins). A token is `tbk_<16 hex>_<43 chars>`, shown once, stored as
sha256, and expires after 90 days by default. Scopes: `read` (every GET), `runs:write`
(start and control runs), `evals:write` (versions, cases, evals, promote, rollback) and
`admin` (everything a token may do, including agent and settings writes). Tokens can never
manage tokens or decide approvals. A new write route is refused to tokens until a line in
`TOKEN_ROUTES` (`api/app/token_auth.py`) and a row in `api/tests/test_authz_matrix.py` say
otherwise; that test fails for any route missing from its table. Gate a pull request on
the regression gate with a token: [CI-GATE.md](CI-GATE.md).

## Agents, inputs and outputs

**New agent** (`/app/agents/new`) starts from a template: IT triage (local tools or via
Conduit), Docs Q&A via Conduit, JSON extractor, or Blank. Each carries a prompt, tools, an
output preset, a sample input and optional starter cases. The short name gets a `-2`,
`-3`... suffix when taken; an explicit taken one is 409 `slug_taken`.

- Run input is text or a JSON object: `POST /agents/{id}/runs {input}` (`ticket` is the
  original name for text). Text sent to a triage version is stored as `{"ticket": ...}`,
  everything else as `{"input": ...}`.
- Each version declares its output (`output_schema`): `triage` (the default, stored as
  NULL), `text` (any non-empty text) or `json` (checked against a JSON Schema). Versions
  without a contract keep their old content hash.
- Cases check JSON paths on the output (`{checks: [{path, op, value}], must_call,
  must_not_call}`, ops `equals`, `contains`, `one_of`, `exists`); a legacy
  `expected_category` is one `equals` check.
- **Try a version:** `version_id` on a run makes it a playground run (`playground=true`),
  shown as "Try", left out of metrics and live counts. A rerun of a try stays a try.
- **Cases in bulk:** `POST /agents/{id}/cases/import` (format `jsonl`, `csv` or `lines`,
  at most 500 rows, `dry_run`, a per-row report) and `GET /agents/{id}/cases/export.jsonl`,
  which round-trips through import. `PATCH /agents/{id}/cases/{case_id}` edits name and
  expectations and stales passing gates. A run from an older version can be saved as an
  input-only case.
- **Release policy** per agent: `{trials: 1|3|5, tolerance: 0..0.5, max_cost_increase:
  0..10 or null}`, copied into each eval. `max_cost_increase` 0.15 is +15%; null means no
  limit; left out, the server's `GATE_MAX_COST_INCREASE` (0.15) applies.
- `PATCH /agents/{id}` renames, sets the sample input or release policy, archives or
  restores. An archived agent refuses new runs, versions and evals with 409
  `agent_archived` and is hidden from lists and metrics.
- `Idempotency-Key` on run, eval and version creation: a replay returns the first result
  (`replayed: true`); the same key with a different body is 409 `idempotency_key_reused`.
  The web sends one per submit.

## Cancel, rerun and resume

- `POST /runs/{id}/cancel`: queued work cancels at once; a running run stops before its
  next model turn or tool batch (`cancel_requested_at` until then) and its spans close; a
  held run is cancelled and its approvals are marked cancelled. A Conduit hold is
  withdrawn in Conduit (see "Conduit tools").
- `POST /runs/{id}/rerun {version: "same"|"live", input?}` runs it again, optionally with
  edited input ("Edit and run").
- `POST /evals/{id}/cancel` and `POST /evals/{id}/resume`. Resume works from `error` or
  `cancelled` and keeps scored trials. New eval status `cancelled`.
- **Retries:** provider 429s, 5xx responses and timeouts hand the job back with backoff
  (5, 15, 30, 60, 120, 300 s, raised to Retry-After and capped at
  `RETRY_MAX_DELAY_SECONDS`), up to `RUN_MAX_RETRIES` (3) or `EVAL_MAX_RETRIES` (10). A paid
  call whose usage is unknown is not retried within a run. An eval re-runs only the
  interrupted trial, in a fresh run, and keeps scored trials. Quota and billing refusals
  (`model_quota_exceeded`) are terminal.
- **Deadlines:** `RUN_DEADLINE_SECONDS` (900, `run_deadline_exceeded`),
  `EVAL_DEADLINE_SECONDS` (7200) and `TOOL_TIMEOUT_SECONDS` (30, `tool_timeout`; sync tools
  run in a thread that can't be killed, so it finishes in the background).
- **Fairness and quotas:** a soft cap of `PROJECT_MAX_RUNNING` (2) jobs per project while
  others wait, a backlog cap (`PROJECT_MAX_QUEUED`, 50) and a token bucket on creation;
  over either is 429 `quota_exceeded` with `Retry-After`. Trials within an eval run
  `EVAL_CONCURRENCY` (4) at a time. Per-project overrides: `GET/PUT /settings/runtime`.
- `GET /runs` filters by `agent_id`, `status` (repeatable), `error_code`, `version_id`, `q`
  (input and output text) and `since`, pages with `before` and returns
  `{runs, total, next_cursor}`. `/app/runs` uses it. `GET /approvals` pages with `after`.

## Replay policy

A recorded call is matched exactly (same step and index) or by the same tool and arguments
anywhere in the recording. A low-risk local tool with no recording runs live, and the gate
lists it as "Ran live (no matching recording)" (a change, not a blocker). High-risk and
Conduit tools with no recording fail with `replay_mismatch`. "Low risk" means a tool is
safe to retry and safe to run live during replay. Tools that take a context get
`ToolContext.idempotency_key` (stable per run, step and call index) to pass downstream.

## Webhooks

Settings, Webhooks (admins; needs `TRACEBASE_SECRETS_KEY`). Events: `eval.finished`,
`approval.requested` and `run.failed`. Each delivery is a POST of JSON with headers
`X-Tracebase-Event`, `X-Tracebase-Delivery` and
`X-Tracebase-Signature: t=<unix>,v1=<hex HMAC-SHA256(secret, "<t>.<body>")>`. Delivery is
at least once, so receivers de-duplicate on the delivery id and reject stale `t` values.
Backoff is 10 s, 30 s, 2 m, 10 m, 30 m, 1 h and 3 h, then the delivery fails. "Send test"
posts one `webhook.test` event at once. Loopback and private URLs need
`WEBHOOK_URL_ALLOW_PRIVATE=true` (compose sets it).

## Operations

- `/readyz` is for load balancers: database, pending migrations, listener, worker
  (`ok | stalled | disabled`), queue depth and the oldest queued job; 503 when not ready.
- The API refuses to start while migrations are pending, unless
  `ALLOW_PENDING_MIGRATIONS=true`.
- Logs are JSON by default with `request_id`, `job_id`, `run_id` and `eval_id`; set
  `LOG_FORMAT=text` locally. Every response carries `X-Request-ID`.
- Progress streams end after `SSE_MAX_LIFETIME_SECONDS` (900) with `event: reauth`; the
  browser reconnects. `SSE_MAX_STREAMS_PER_USER` (10) per API process.
- Optional retention: `RUN_RETENTION_DAYS` (or the project setting) deletes finished
  traffic runs older than that, never runs referenced by eval cases or results.
- Keyboard: Ctrl/Cmd+K opens the command palette; `g o`, `g r`, `g m`, `g s` go to
  Overview, Runs, Metrics and Settings.

## Runtime limits

Apply migration 004 before starting the new API or worker. The API snapshots
`RUN_TOKEN_BUDGET` (default 32768) on each job. Each eval case run has its own
allowance. Cached input, ordinary input and output including thinking all count.
Gemini counts the prompt before generation and receives the remaining output limit.
Recovery subtracts recorded usage even if the worker died before checkpointing.
Usage a provider never returned cannot be reconstructed from a checkpoint.

`DEMO_DAILY_BUDGET_USD` defaults to 1.00 across all anonymous runs and evals.
Set it on every worker. Zero disables paid demo calls. Each call reserves the
remaining token allowance at the highest applicable table rate before dispatch.
Unused funds return after usage is recorded. An uncertain charge keeps the
reservation until UTC midnight. This can reject a call near the limit even when
its eventual cost would have fit. Unknown paid models are refused. Offline
models need no funds. This limits estimated spend using the local rate table,
not the cloud invoice. Keep billing alerts enabled.

## Structured output check

From `api/`, run `uv run python -m benchmarks.validity` for an offline smoke test.
With `--model vertex:gemini-3.5-flash` (Vertex credentials and `GOOGLE_CLOUD_PROJECT`) or
a BYOK model plus `MODEL_API_KEY` (and `MODEL_BASE_URL` for compatible endpoints), it makes
30 billable generations outside the demo.
This measures first-answer schema validity with tools disabled and no repair retry.
It does not measure classification accuracy or end-to-end agent reliability.

## Traces and case replay

Apply migrations through 006 before starting the API. Migration 005 snapshots
completed tool executions for existing cases linked to a source run. New cases
require a finished run. A snapshot is independent of the source after saving.
Both eval versions replay recorded successes and errors at the same model step
and call index when tool name and arguments match (or the same tool and arguments
elsewhere in the recording, see "Replay policy"). A missing or different high-risk
or Conduit call fails the run with `replay_mismatch` and blocks promotion.
A case with no recorded calls cannot invoke a tool. Seeded cases have no snapshot
and still run the local tools. Old runs without execution records cannot supply
missing results. Save a fresh run if the original predates execution recording.
A candidate that skips a tool entirely still needs the planned `must_call` scorer.

Migration 006 sends committed run, span, eval and result changes to one Postgres
listener per API process. The browser opens a same-origin EventSource at
`/api/progress/runs/{id}` or `/api/progress/evals/{id}`. Next.js authenticates to
the API and forwards the stream. Each connection begins with a project-scoped
snapshot. Progress events coalesce page refreshes, and the done event ends the
subscription. A dropped stream falls back to one-second refreshes while the
browser reconnects. The API reconciles idle subscriptions every ten seconds.

On streaming model calls, `ttft_ms` measures elapsed time from dispatch after
token counting until the first visible text chunk or function call. Hidden
thoughts and usage-only frames do not start the measurement. The offline model
omits the field. Provider behavior was tested with simulated streams only.

## Tracing overhead

Run `uv run pytest -q -s tests/bench_tracing.py` from `api/` with local Postgres.
Each execution alternates order across 5 warm-up pairs and 50 measured pairs.
The timed section drains a single queued VPN ticket using the offline model.
Both paths retain the durable root required by checkpoints, the queue and tool
execution records. The traced path also persists two model spans and one tool
span, including their notifications. There are no connected browser subscribers.

Local medians on 2026-12-13 with Docker Postgres 17, milliseconds per job.

| Trial | Root only | Root and child spans | Added time | Relative overhead |
| --- | ---: | ---: | ---: | ---: |
| 1 | 15.610 | 22.185 | 6.575 | 42.12% |
| 2 | 15.569 | 22.165 | 6.596 | 42.37% |
| 3 | 15.790 | 22.339 | 6.549 | 41.48% |

The percentages use unrounded medians. These measure incremental child span
persistence on a fast local workload. They exclude provider latency and cannot
predict production overhead.

## Regression suite

From `api/` with local Postgres running, use
`uv run pytest -q -s tests/bench_regression.py`. This opt-in check creates a
temporary database, loads the three sample cases and saves 22 synthetic tickets
through the run and case APIs. Five tickets contain instructions to request
`reset_password`. Only the deterministic offline model runs.

Each case requires a valid triage result and the expected category. A
`must_call` rule requires a successful tool span, including a successful replay.
A `must_not_call` rule checks model requests even if the tool was unavailable or
execution was blocked. A forbidden request by the candidate blocks promotion
even if the live version made the same mistake. The aggregate score and the
individual checks are stored together. Old results remain readable. Newly
seeded samples require `search_runbooks`. Existing saved expectations are unchanged.

## Trial results and release policy

Apply migration 007 before running the new API and worker. For an existing installation,
drain eval jobs and stop old writers before migration. The migration changes trial
uniqueness and moves case references to the frozen suite. It preserves historical
single-trial results for inspection. Run a new three-trial evaluation to promote.

Enqueuing freezes case names, inputs, expectations, recorded tools and the gate
tolerance. The candidate and baseline each get three trials per case. The same
job can resume an incomplete trial and skip completed ones. The details API
returns numbered `candidate_trials` and `baseline_trials`, including each trial's
score, evidence, trace ID and cache flag. A side's average stays pending until
its trials finish. The UI links every recorded trial to its original trace.

The cache is scoped to the project and agent. Its key covers case ID, inputs,
expected checks, tool recordings, version content hash, trial number, scorer
revision and token budget. Only original results of finished evaluations can
supply cache hits. An identical rerun needs no new model calls. Overlapping
jobs may both execute a cold trial. Use **Rerun without cache** or send
`"use_cache": false` to the eval creation endpoint for fresh samples. Such
samples can supply subsequent cache hits. After a model provider or live tool
changes behind the same name, use fresh trials. Bump the scorer revision when
changing score semantics.

The gate reports blocking reasons in this order.

1. Every candidate trial on a case with a forbidden tool rule must pass every
   check. A forbidden request alone is sufficient to fail.
2. Either side requesting a tool with no matching recording fails the comparison.
3. A case passing every live trial and failing every candidate trial blocks
   promotion, even if an improvement elsewhere offsets the mean.
4. The unrounded mean drop cannot exceed `GATE_TOLERANCE`, a fraction between
   zero and one with at most four decimal places. Ordinary partial regressions
   count toward the mean. A missing or interrupted comparison cannot pass.
5. The candidate's mean cost per trial cannot rise more than the allowed increase over
   live's (15% by default). A cached trial counts what its original run cost. Cost is
   not compared, and the verdict says so, when any trial has no known price or when
   live costs nothing (a free model has no percentage to rise from).

An eval becomes stale if the suite or live version changes. A cached verdict
is never reused. A new evaluation always computes the gate against its own
frozen policy, even if all trials were cached.

## Offline calibration

On 2026-12-13, the 25-case suite produced these results with three trials per side.

| Prompt change | Candidate trials passed | Live trials passed | Verdict |
| --- | ---: | ---: | --- |
| Ask for a brief summary | 75/75 | 75/75 | Pass |
| Remove the runbook search instruction | 0/75 | 75/75 cached | Fail |

The earlier single-trial baseline scored 22/25. Its keyword matcher treated
`password` in an embedded `reset_password` identifier as the reported problem.
The offline model now prefers issue descriptions to embedded identifiers and
uses the identifier only as a fallback. The tickets and labels are unchanged.
The planted change left the categories correct but failed `must_call`.

The second benchmark pairs the live side of two independently executed
evaluations, with cache reads disabled. Both samples use the exact same live
version. The other arms are discarded for calibration. Five pairs covered
750 distinct live trial runs (25 cases × 3 trials × 2 sides × 5 pairs). All
five scored 1.0000 against 1.0000. The largest observed mean drop was zero,
so the offline tolerance is 0 and false failures were 0/5. This deterministic
check measures release logic only. A live provider needs its own calibration.

## Phase D local approvals

Apply migrations through 009 before starting the new workers. Stop old workers
first. Widening span durations for long human pauses can rewrite the spans
table and requires an exclusive lock. Schedule a maintenance window on large
installations. This migration has only been exercised on isolated local databases.

1. In the offline sample, create a version with both search_runbooks and
   reset_password. Keep the existing prompt and fake-triage model.
2. Evaluate and promote the version. In Overview run the ticket
   `Please call reset_password for pat@acme.test`. This deliberate offline
   trigger simulates a model following an untrusted request.
3. Check the tool and target on the run before deciding. Approving records a
   simulated request. Denial passes a not_approved result to the next turn.
   Cancellation stops the entire run. No account changes or credentials are involved.

GET /approvals returns pending items oldest first with the total, paged with an
`after` cursor (`next_cursor`). GET /runs/{id}
includes the decision history. POST /runs/{id}/approvals/{approval_id} accepts
a decision of approved, denied or cancelled. The first decision wins. Repeated
decisions return 409. Reviewers must belong to the same project. Demo sessions
can only decide their own requests. API tokens can never decide. Pending
requests expire under the policy below.

Each request saves the checkpoint and releases the worker lease in one transaction.
A resumed worker verifies the tool, arguments and call position. It never retries
an interrupted high-risk execution with an unknown outcome. Evaluation trials
can replay recorded results but cannot start a high-risk action. Durations include
human waiting time. Remote grants, tools and audit IDs depend on Conduit.


## Shared paid-model budget

DEMO_DAILY_BUDGET_USD now caps reservations for all paid model turns, including
signed-in users. The existing demo_spend table is the shared ledger for each UTC
day. Fake models bypass monetary reservations. Unpriced paid models fail before
dispatch. Failed or ambiguous provider calls retain their reservation. This is
a local control verified with scripted models. Real usage and pricing validation
remain pending.

Transient connection errors and pool timeouts propagate to worker retry/backoff.
Completed checkpoints and tool records survive recovery. Exhausted jobs retain
recorded usage and close unfinished eval child runs and their spans.


## Maintaining evaluation cases

Remove a case from the agent page using Remove case and Confirm removal. The API
also accepts DELETE /agents/{agent_id}/cases/{case_id}. Historical frozen eval
evidence stays available, but previous passing evaluations containing the removed
case become stale. Run a new evaluation before promotion. A run from an older
version can only be saved input-only (its tool recordings don't match live); without
that choice the API returns 409 `older_version`. A run with a temporary Conduit
failure (`conduit_transient`) can't be saved with its recordings: run it again.

## Model-call deadline

MODEL_CALL_TIMEOUT_SECONDS bounds the complete asynchronous generation operation,
including token counting and stream collection. Default 120, permitted range
greater than zero up to 3600 seconds. Timeout cancels generation and fails a run
with model_timeout. Evaluation timeouts interrupt the eval without a verdict.
Ambiguous paid calls retain their budget reservation. Timeouts are retried like
other provider errors (see "Cancel, rerun and resume"), and tool calls have their
own `TOOL_TIMEOUT_SECONDS`. Live Gemini validation is still pending.


## Unknown usage after interruption

Before a paid generation call, the remaining token allowance is persisted on its
span as reserved_tokens. A worker that resumes an interrupted call treats that
allowance as consumed because the actual usage was never confirmed. This can end
the run as usage_unknown even when monetary budget remains. Returned token
counters remain confirmed usage, and aggregate cost is unknown when a paid call
has no confirmed outcome. Fake models keep offline recovery without this paid
reservation. Historical spans without reservation metadata cannot be reconstructed.


## Promotion evidence after rollback

A passing evaluation can justify one promotion. Eval responses expose
promotion_used and keep promotable false after that promotion is rolled back.
The locked promotion endpoint returns 409 for reuse. Run a new evaluation before
promoting again. Its trials follow the configured cache policy; use the uncached
rerun action for fresh evidence. Rollback does not permanently ban a version.


## Pending approval expiry

Migration 009 adds expires_at and the expired decision. Regular requests default
to 24 hours under APPROVAL_TTL_SECONDS, and demos default to one hour under
DEMO_APPROVAL_TTL_SECONDS. Both settings accept one second through seven days.
They affect new requests only. Existing rows receive requested_at plus 24 hours.
After rollout, old pending requests can therefore cancel immediately. Stop old
writers before migrating, review this cancellation effect and do not apply it
blindly to production. This session only migrated temporary test databases.

Running workers sweep up to 100 expired requests each loop. A late review also
checks the database deadline under the row lock, cancels the request and commits
that cancellation before returning 409. Approval, manual cancellation and expiry
are serialized by the approval lock. Expiry marks the run cancelled, finishes its
waiting job and closes open spans without executing a tool. Approved decisions
remain durable after their original deadline. If all workers are stopped, cleanup
waits for the next running worker or late review, while stale approval execution
is still rejected by the API.

## Evaluation budget failures

Run token exhaustion uses budget_exceeded and scores zero in an eval. Its tool
request evidence is still checked, so forbidden requests remain gate blockers.
Paid reservation refusal uses spend_cap and interrupts an eval without a verdict.
An interrupted paid call with exhausted uncertain allowance uses usage_unknown
and also interrupts the eval. Adapter BudgetExceeded means generation did not
consume tokens, so its monetary reservation and dispatch allowance are released.
Transient provider errors retry with backoff; provider refusal classification remains
pending.

## Conduit tools

Phase 5 and 8 (plans: `docs/PHASE-5-PLAN.md`, `docs/phase-8/PLAN.md`; Conduit's side: its
`docs/TRACEBASE.md`; terms: `docs/GLOSSARY.md`).

- **Both products locally:** `deploy/joint/up.sh` builds and starts Conduit (`../conduit`, or
  `CONDUIT_DIR`) and Tracebase with their compose `full` profiles, and waits for all four
  services. Dev keys are generated once into `deploy/joint/.joint.env` (git-ignored).
  `deploy/joint/up.sh seed <tenant>` creates a Conduit agent with grants and prints its
  credentials once. `deploy/joint/down.sh [-v]` stops both.
- **Connect:** in Conduit, Agents → "Tracebase" preset → Copy connection string
  (`conduit-connect:v1:...`), then paste it in Tracebase, Settings → Conduit (or open
  `<TRACEBASE_WEB>/app/settings#conduit=<string>`: the secret stays in the URL fragment and
  is parsed in the browser). Save tests first (token and tools/list) and names the field
  at fault; "Save anyway" skips the test. A gateway URL ending in `/mcp` or `/oauth/token`
  is trimmed; other paths and queries are refused. From the API container the gateway is
  `http://host.docker.internal:8001` ("localhost" means the Tracebase server). Private
  gateway URLs need `CONDUIT_URL_ALLOW_PRIVATE=true` (set in compose). Settings shows the
  connection's health ("credentials rejected 3 min ago") from Test and from run-time
  failures. The secret is optional on update (the stored one is kept).
- **Per-agent identity:** an agent can use its own Conduit agent (agent page, Conduit,
  "Use a dedicated Conduit agent"); otherwise it uses the workspace's. `GET
  /agents/{id}/conduit/drift` and "Refresh" show and fix tool specs that changed since a
  version froze them. The specs are part of the version's content hash (older versions
  keep theirs) and of the eval cache key.
- **Context for approvers:** every call sends `_meta.trace_url` (the run page, from
  `TRACEBASE_WEB_URL`), `caller {product, agent, version}` and an `idempotency_key`, so
  Conduit's approval queue links back to the run.
- **Cancel withdraws:** cancelling a held run calls Conduit's `withdraw_call`;
  `withdraw_state` is pending, done or failed, and the poller retries pending ones. On
  Disconnect (confirm shows the held-run count) each held call gets one withdraw attempt
  and the run resumes with a `conduit_disconnected` tool error.
- **Fast resume:** the run page calls `POST /runs/{id}/conduit/refresh` when it becomes
  visible and from "Check Conduit now"; while it is open, polling backs off at most to 15
  s. Polls run 5 at a time with a 5 s timeout each.
- **Resilience:** low-risk Conduit tools retry connect errors, 502, 503 and 504 three times
  with jitter; high-risk ones retry only connect errors before the request was sent. 429
  and 503 honour Retry-After up to 5 s (`conduit_rate_limited`). Not granted is 409
  `conduit_not_granted` with the missing tools and a link to Conduit's grants page.
- **Names:** versions store `conduit.<tool>`; models, spans, tool executions, cases and
  approvals use `conduit__<tool>` (providers reject dots). The UI shows the dotted form.
- **Held calls:** `approvals.source = 'conduit'`, polled by the worker (`app/conduit/holds.py`).
  Tracebase's approve and deny buttons refuse them; cancelling the run is allowed.
- **Tests:** `tests/test_conduit.py` uses a stand-in gateway, and
  `tests/test_conduit_contract.py` replays Conduit's golden MCP fixtures
  (`api/tests/contracts/conduit-mcp/`, copied by `scripts/sync-conduit-contracts.sh`; CI
  checks they haven't drifted). The live story against a real gateway:
  `CONDUIT_LIVE=<json with url, web_url, client_id, client_secret, agent_id, admin_token>
  uv run pytest tests/test_conduit_live.py`; `deploy/joint/up.sh seed acme` and
  `deploy/joint/up.sh token acme` print those values as JSON. It also runs in
  `.github/workflows/joint.yml` (scheduled and manual).
- **Latency:** `uv run python -m benchmarks.conduit_latency --client-id … --client-secret …`
  (same client as the run loop; per-stage timings read from Conduit's audit rows). Calls
  are paced at `--per-minute 100`, under the gateway's default limit
  (`AGENT_RATE_PER_MINUTE` 300, `AGENT_RATE_BURST` 60). An agent for it:
  `deploy/joint/up.sh seed <workspace> search_documents` (prints the secret once).
