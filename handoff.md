# Tracebase handoff

_Updated 2026-12-22. `main` = `16cd527` (pushed, CI green, Vercel deploys main only)._

## Start here

Read this file, STATUS.md and docs/DEVELOPMENT.md, then check git status and recent commits. Preserve unrelated untracked files (CLAUDE.md, docs/AUDIT.md and the 7-day plan stay local). The user prefers substantial verified commits, pnpm, targeted tests and simple changes. Use ~/.agents/skills/banger-ui/SKILL.md for UI work, resolving resources relative to that file. Never commit credentials or environment files. **Commit only when the user says so.** Each phase runs on its own branch with at most 3 commits, then fast-forwards `main`. Never add AI attribution lines.

## Done so far

- **Release loop F1–F11** (STATUS.md has levels per step):
  - agents and immutable versions
  - durable runs on the Postgres queue (leases, heartbeat, fencing, crash-resume tested with `kill -9`)
  - structured triage output
  - contextvar trace tree with SSE waterfall, usage, cost and TTFT
  - approval pause for high-risk local tools, with expiry
  - save as case with recorded tool outputs
  - versions
  - frozen eval suites with 3 resumable trials per side
  - gate (safety, replay mismatch, 3/3→0/3 regressions, mean drop)
  - compare-and-set promote and rollback
  - metrics
- **Audit remediation:** the 67-finding audit (`docs/AUDIT.md`, local) is worked through in `docs/AUDIT-PROGRESS.md`. TB-001 (unlimited platform model spend) is resolved by design through BYOK.
- **Provider-neutral BYOK** (commits e8d320c, 2be2b3a, 16cd527; ADR-003; contract in `docs/BYOK-API.md`; plan in `docs/PROVIDER-NEUTRAL-PLAN.md`):
  - **Model refs:** `provider:model`. Legacy `fake-*` and `gemini-*` still resolve.
  - **Adapters:** anthropic, openai (plus OpenAI-compatible base URLs), gemini (AI Studio key), optional vertex (server ADC), and offline fake.
  - **Keys:** sealed with AES-256-GCM under `TRACEBASE_SECRETS_KEY`, saved per key as **workspace** or **just me**. Each turn uses the run creator's personal key, then the workspace key, else ends with `model_key_missing` (terminal).
  - **Spend:** the platform pays for no model call; with no key, the offline models run the full demo. There is an optional per-project daily cap, and an unpriced model records its cost as unknown.
  - **Web:** Settings (keys, verify, cap), a provider picker in the version form, no-key hints, and runs show provider, model and key scope.
  - **Runs anywhere:** `docker compose --profile full up --build` runs db, migrations, Better Auth migrations, api and web on any host. It was verified end to end (sign-up, sample agent, `fake:triage` run). GCP scripts are one option.
- **Checks at 16cd527:** API 219 pytest against real Postgres, ruff, format, pyright 0 errors. Web 38 tests, lint, tsc, build. axe is clean on login, app, settings, run and agent pages; only the decorative footer wordmark's contrast remains.

## Not yet proven / open

- **No live provider call has been made yet.** The adapters are tested with the real SDKs against local fake servers. The OpenAI and Gemini prices are estimates. Needs the user's own keys: Settings → Verify.
- **Privacy page wording** ("provider you choose, under your key") needs the user's or a lawyer's review.
- **Base-URL private-address checks** run only when a key is saved.
- **Cloud Run streaming, durability and scale-to-zero** behaviour on the deployed service are unverified.
- **Remaining audit items:** provider retries (TB-005/TB-018, rest of TB-009), whole-job deadlines (TB-016), replay policy (TB-007).

## Local setup

API code is in `api/app`, SQL migrations in `api/migrations` (latest 010), web code in `web`. Local Postgres uses docker compose on port 15432 (container `tracebase-db-1`). Run API tests with `cd api && uv run pytest -q` (or `.venv/bin/pytest`). A passing run with skipped database tests is insufficient. Web: `pnpm lint && pnpm next typegen && pnpm exec tsc --noEmit && pnpm test && pnpm build`. Temporary browser harnesses bind to web 14302 and API 14800 with a disposable database. For BYOK locally, set `TRACEBASE_SECRETS_KEY` (`openssl rand -base64 32`), or use the explicit insecure dev flag documented in docs/DEVELOPMENT.md. Stop task-created servers and containers after verification.

## Next: Phase 5, Tracebase ↔ Conduit integration (TODO)

The same section appears in both repos' handoff.md. Decisions were confirmed by the user on 2026-12-22.

**Decisions**
1. **Approval happens in Conduit only.** Tools that come from Conduit are never put through Tracebase's own approval gate. When Conduit returns `PENDING_APPROVAL`, Tracebase parks the run (its existing `waiting_approval` path) and polls. Nobody approves the same call twice.
2. **Evals replay recorded Conduit results only.** No live Conduit calls happen during evals or gate trials, so they create no audit rows and no held calls. An unrecorded call blocks promotion, as it does today.
3. **Local only for now.** The deliverable is one compose stack running both products, plus the 3-minute demo recorded locally. Hosting is decided later.
4. **Git:** a `phase-5` branch in each repo, at most 3 commits per repo, pushed to the branch and fast-forwarded to `main` when the phase is complete. CI must be green.

**Contract already built in Conduit** (ADR-004, ADR-006)
- **Auth:** an agent gets a token from `POST /oauth/token` (client credentials; the token has `aud=conduit` and is 10-minute EdDSA). It then calls MCP Streamable HTTP at `/mcp`, sending `_meta.trace_id` or a W3C `traceparent`.
- **Tools:**
  - `search_documents`, `get_passage`, `lookup_user` (low risk)
  - `reset_password` (high risk, mock accounts)
  - `get_call_status` (always available to the calling agent)
- **Refusals** come back as MCP tool errors with JSON `{code, message, audit_id}`. Codes: `DENIED`, `INVALID_ARGS`, `RATE_LIMITED`, `NOT_FOUND`, `ERROR`.
- **A held call** returns `{"code":"PENDING_APPROVAL","call_id":"<uuid>","status":"pending","expires_at":…,"audit_id":…}`, and `_meta` carries `conduit/call_id`. Re-sending the identical call returns the same `call_id`.
- **Polling:** call `get_call_status {call_id}` with the same agent token. Back off from 5 s, doubling up to 60 s.
  - `approved` with `executed: true`: replay `result` (or `error`) as the tool output.
  - `rejected` or `expired`: return a `REJECTED` tool error to the model.
  - `approved` with `executed: false` for more than about a minute: treat the call as stuck and fail it visibly.
- **Audit:** rows are filterable with `GET /v1/audit?trace_id=…` or `?call_id=…`.


**Progress (2026-12-22, uncommitted, worktrees ../tracebase-p5 and ../conduit-p5 on branch phase-5)**
- Done, plan steps 1-3 (docs/PHASE-5-PLAN.md in Tracebase):
  - wire spike against the real gateway
  - Tracebase API: migration 011; app/conduit/ (client, hub, holds, routes); loop, poller, eval replay, fake scenario, Conduit sample agent; 16 tests plus the opt-in live test `CONDUIT_LIVE=<json> pytest tests/test_conduit_live.py`
  - Tracebase web: Settings card, tool picker, run page states and links
  - Conduit: `gateway/cmd/seed-agent`, docs/TRACEBASE.md
- Checks: Tracebase API 235 passed (1 skipped: the live test, which passes against the real gateway), ruff, pyright 0; web lint, tsc, 41 tests, build. Conduit `conduit-check.sh`: ALL GREEN.
- Next (plan step 4): joint compose stack (CONDUIT_URL_ALLOW_PRIVATE=true on the TB api, host.docker.internal), browser pass on the new UI, numbers, STATUS updates, demo video, then commits when the user says.

**TODO**
- [ ] **Tracebase, connection settings:** a per-project "Connect Conduit" setting holding the URL plus the agent's client_id and client_secret. Seal it with the BYOK key store (same AES-GCM, project AAD); never return it. Add a Test button that fetches a token and lists the granted tools. Use the workspace scope (decide whether personal scope is wanted too).
- [ ] **Tracebase, MCP client tool source:** expose Conduit tools as `conduit.<tool>` next to `app/tools/REGISTRY`. A version lists them like local tools. Cache tokens until they expire. Map the error codes above into tool errors the model can read.
- [ ] **Tracebase, tracing:** send the run's `trace_id` in `_meta`. Store Conduit's `audit_id` and `call_id` on the tool span, and link from the span to Conduit's audit filter.
- [ ] **Tracebase, held calls:** `PENDING_APPROVAL` parks the job without holding a lease and records the `call_id`. A poller calls `get_call_status`; when the call resolves, it replays the result and resumes the run. Expiry and rejection reach the model as a `REJECTED` tool error. The Tracebase UI shows "awaiting Conduit approval" with a link to Conduit's Approvals page.
- [ ] **Tracebase, evals:** "save as case" records Conduit tool outputs. Eval trials replay them, and an unmatched Conduit call blocks promotion. No live Conduit calls are made in evals.
- [ ] **Tracebase, offline demo:** add a fake-model scenario (e.g. `fake:triage-conduit`) that calls `conduit.search_documents`, then follows the planted injection to `conduit.reset_password`, so the joint demo needs no model key.
- [ ] **Conduit:** no new endpoints are expected. Add a seeded "tracebase-demo" agent and grants script for local dev. Document the agent setup for Tracebase. Fix anything the integration exposes.
- [ ] **Joint local stack:** a compose setup (or documented two-stack recipe) running both products, wired together through Tracebase's Settings.
- [ ] **End-to-end test, which is also the demo story:**
  1. A ticket arrives and the agent searches through Conduit.
  2. The injected document drives `reset_password`.
  3. Conduit holds it, and a person approves it in Conduit.
  4. The Tracebase run resumes, and the trace and the audit rows link both ways.
  5. A gate check replays the recorded Conduit calls.
- [x] **Numbers:** end-to-end latency of a Conduit tool call as Tracebase sees it, and pipeline overhead (from Conduit's audit timings). Both measured locally and labelled as such. _2026-12-22:_ client round trip p50 8.70 / p95 10.82 ms; gateway p50 2.87 ms; pipeline excl. execute p50 1.36 ms (joint stack in Docker Desktop; both STATUS files have the method).
- [ ] Update both STATUS.md files (Tracebase "Conduit integration"; Conduit C7/C10 integration notes) and these handoffs. Record the 3-minute demo video locally.
