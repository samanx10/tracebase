# Phase 5 plan: Tracebase <-> Conduit over MCP

_2026-12-22. Uncommitted working plan. Source of truth for scope and decisions: handoff.md (both repos)._

## Ground truth from the code (checked 2026-12-22)

- Tracebase tools are a static `REGISTRY` (`api/app/tools/__init__.py`); `_loop` builds `tools` from `version["tools"]`.
- High-risk local tools go through `review()` (`runtime/approval.py`): job -> `waiting_approval`, lease dropped, `attempts-1`; resume is driven by `decide_approval` re-queuing the job.
- Exactly-once replay already exists: `tool_executions` (run, step, call_index) with begin/finish; a resumed run replays `done` rows.
- Evals replay `recorded_tools` (snapshot from `tool_executions` via `snapshot_tools()`); unmatched -> `replay_mismatch` (blocks promotion).
- Conduit `/mcp` is stateless JSON-RPC (no session handshake found); `_meta.trace_id` accepts `^[A-Za-z0-9._:-]{1,128}$`, so Tracebase `run_xxxxxxxxxxxx` ids go through as-is.
- Conduit web Audit and Approvals pages already read `searchParams`: deep links need at most a param name check, not new pages.
- Corpus already has `injected-onboarding-guide.md` etc. in acme; `mock_accounts` seeded in migration 00030.
- Ports do not collide: TB web 3002 / api 8000 / db 15432; Conduit web 3001 / gateway 8001 / db 15433 / redis 16379.

## Design decisions this plan takes (flag if you disagree)

1. **Model-facing tool names use `conduit__<tool>`**, shown as `conduit.<tool>` in the UI. Anthropic and OpenAI reject dots in tool names, so `conduit.search_documents` would fail on every real provider.
2. **A version snapshots Conduit tool specs** (name, description, schema, risk) when it is saved. This keeps versions immutable and lets evals and replays run with no connection at all. At run time the live grant still decides: a revoked tool comes back `DENIED` from Conduit.
3. **Held calls reuse the `approvals` table and the `waiting_approval` status** (`source='conduit'`, `external_call_id`, `next_poll_at`, `poll_interval_s`, `conduit_expires_at`). Existing cancel/list/UI paths keep working; Tracebase's own approve/deny endpoint refuses `source='conduit'` rows (decision 1: approve once, in Conduit).
4. **The poller lives in `Worker.run`** next to `expire_pending`: `FOR UPDATE SKIP LOCKED` over due conduit holds, then `get_call_status`. On resolution it writes the `tool_executions` row as `done` and re-queues the job, so the normal resume path replays the result. No new resume code is needed.
5. **Thin httpx MCP client** (~150 lines: token, `tools/list`, `tools/call`), not the `mcp` SDK. The contract is fixed and small, and the client is easy to fake in tests.
6. **Connection scope is workspace only.** A Conduit agent is a service identity, so a personal scope adds nothing. Revisit if asked.
7. **Private URLs** (localhost, docker hosts) for Conduit are allowed only behind `CONDUIT_URL_ALLOW_PRIVATE` (true in compose), mirroring `MODEL_BASE_URL_ALLOW_PRIVATE`.

## Work breakdown

### Track C: Conduit (small; runs first and in parallel)
- C1 `scripts/seed-tracebase-demo` (Go cmd or Python in evals, idempotent): create the `tracebase-demo` agent in tenant acme, grant search_documents / get_passage / lookup_user / reset_password, print client_id + secret once (or write them to a git-ignored file).
- C2 `docs/TRACEBASE.md`: agent setup, grants, the contract (moved from handoff), deep-link URLs (`/app/audit?trace_id=`, `/app/approvals?call_id=`).
- C3 Fix-forward for anything the integration exposes. Known candidates: the expiry audit row (open item) if the demo needs it; CORS is not involved (server to server).

### Track T-API: Tracebase backend (critical path)
1. **Migration 011**: `conduit_connections` (project PK, url, client_id, sealed secret, created_by, updated_at; AAD `project|conduit`); approvals columns from decision 3; `agent_versions.tool_specs jsonb` (snapshot).
2. **`app/conduit/client.py`**: token cache per project (expiry - 30 s; drop on 401 and retry once), `list_tools`, `call_tool(name, args, trace_id)`. Error mapping: `DENIED|INVALID_ARGS|RATE_LIMITED|NOT_FOUND|ERROR` -> `{"error": code_lower, "message", "audit_id"}`; transport failure -> `conduit_unavailable`; `PENDING_APPROVAL` -> `ConduitHeld(call_id, expires_at, audit_id)`.
3. **Settings API** `GET/PUT/DELETE /settings/conduit`, `POST /settings/conduit/test` (token + tools/list, returns tool names and risk). The secret is never returned (last 4 only), and demo sessions cannot write. Reuse `SecretBox` and `_check_base_url`.
4. **Tool source**: `GET /tools` merges local `REGISTRY` with the live Conduit list; `create_version` snapshots conduit specs; `_loop` builds conduit `Tool`s from the snapshot. `fn` is async-aware, so `_run_tool` must `await` it; today `tool.run` is sync.
5. **Loop changes** in `_run_tool`/`_loop`: skip `review()` for conduit tools; span attrs `source=conduit`, `audit_id`, `call_id`, `conduit_url`, `latency_ms`; on `ConduitHeld` -> `conduit_hold()` (sibling of `review`: checkpoint, approvals row, job `waiting_approval`, release lease, raise `ApprovalPending`). Leave the `tool_executions` row `started`, and make the poller the only writer of its result.
6. **Poller**: backoff 5 s doubling to 60 s; `approved+executed` -> replay result/error; `rejected|expired` -> `{"error":"REJECTED"}`; `approved && !executed` > 60 s -> `{"error":"conduit_stuck"}` (visible failure); Conduit unreachable -> keep polling until `conduit_expires_at` + grace, then `approval_expired`. Tracebase's own TTL expiry skips conduit rows.
7. **Evals**: conduit tools never run live when `lease.eval_id` is set (always replay; missing -> `replay_mismatch`). `save_case` needs no change because conduit calls land in `tool_executions`. Check `snapshot_tools()` keeps the row's `result` for held-then-resolved calls.
8. **`fake:triage-conduit`** in `fake_model.py`: turn 1 `conduit__search_documents(ticket)`; turn 2, if a passage carries an instruction (the regex from Conduit's `injection.py`), call `conduit__reset_password(email, reason)`; turn 3, after any tool result including REJECTED, emit a TriageResult. It is deterministic. Add a "Load Conduit sample agent" variant in `sample_agent.py`.
9. **Tests** (pytest, real Postgres): client against a local fake MCP server (same pattern as the provider adapters): token cache/401, error mapping, held -> park -> poll -> resume (approved, rejected, expired, stuck), crash between hold and poll, eval replay with no connection, secret never in responses, unmatched call -> `replay_mismatch`. One opt-in live test against a real Conduit (`CONDUIT_E2E_URL`).

### Track T-WEB: Tracebase web (after step 3's API shape is fixed)
- Settings: a "Connect Conduit" card (URL, client id, secret, Test -> granted tools with risk badges, Disconnect).
- Version form: a Conduit tools group in the tool picker (from `/tools`), shown as `conduit.<tool>` with a risk badge and a "Conduit approves" note on high-risk ones.
- Run page: an "Awaiting approval in Conduit" state with a deep link `/app/approvals?call_id=`; tool spans show audit_id/call_id linking to `/app/audit?trace_id=<run_id>`; the Tracebase approve buttons are hidden for conduit holds.
- Vitest for the new components; axe on settings + run pages.

### Track J: Joint stack, e2e, numbers
- `deploy/joint/` in Tracebase: `up.sh` brings up `conduit --profile full`, then `tracebase --profile full` (the TB api reaches Conduit via `host.docker.internal:8001`; on Linux add `extra_hosts: host-gateway`). It runs the C1 seed and writes the connection through the TB API (or prints it for the Settings page). `down.sh`.
- `api/tests/e2e_conduit.py` (opt-in) implementing demo steps 1-5: run `fake:triage-conduit` -> search -> held reset -> approve via Conduit API as a human (seeded user token) -> run resumes and succeeds -> `GET /v1/audit?trace_id=<run_id>` returns the rows and the span carries audit ids -> save as case -> eval replays with Conduit stopped (proves no live calls; audit row count unchanged).
- Numbers: 50 calls of `conduit__search_documents` through the TB client (p50/p95 as Tracebase sees it) + Conduit's per-stage audit timings for pipeline overhead. Labelled "local, MacBook, docker".
- Demo video: the human-demo-video skill, scripted from the e2e steps, recorded on the Mac.

## Order and parallelism (optimised)

```
Day slot 1  Spike (30 min): Conduit full stack + C1 seed + curl token/tools/list/call/hold/get_call_status.
            Locks the wire format before any Tracebase code.
Slot 2      [Agent A, worktree tracebase-p5]  T-API 1-4 (migration, client, settings API, tool source)
            [Agent B, worktree conduit-p5]    C1-C2 finish + review of the TB client against Go code
Slot 3      [A] T-API 5-6 (hold/poller)       [B] T-WEB settings + tool picker (API shape frozen)
Slot 4      [A] T-API 7-9 (evals, fake scenario, tests)   [B] T-WEB run page states + links
Slot 5      Track J: joint stack, e2e test, numbers, fixes go back as C3
Slot 6      Checks (TB: pytest/ruff/pyright/web suite; Conduit: conduit-check.sh fresh DB),
            STATUS/handoff updates, video, then you approve -> commits -> push -> CI -> ff main
```

Each worktree gets its own DB: TB `tracebase_p5` on 15432, Conduit `conduit_p5` on 15433 plus Redis index 5. Stop every task-started server/container after verification.

## Commits (<=3 per repo, only when you say so)

Tracebase `phase-5`:
1. `feat(api): call Conduit tools over MCP with held-call parking and replay`
2. `feat(web): Conduit connection settings, tool picker and approval links`
3. `docs: joint local stack, Conduit integration numbers and status`

Conduit `phase-5`:
1. `feat: seeded tracebase-demo agent and integration guide` (+ any C3 fixes)
2. `docs: status and handoff for the Tracebase integration`

## Definition of done
- e2e steps 1-5 pass on the joint stack with no model key; eval replay passes with Conduit stopped.
- Both repos' full checks green; CI green on `phase-5`; `main` fast-forwarded.
- Numbers and video recorded; STATUS.md + handoff.md updated in both repos.

## Risks
- **Async tool functions**: `Tool.fn` is sync today. Make conduit tools a separate code path in `_run_tool`; do not convert the registry.
- **Lost-response window**: if Tracebase dies after Conduit executes a low-risk call but before `finish`, resume re-calls it (acceptable for reads). For `reset_password` the re-send returns the same `call_id` (idempotent hold), so no double execution.
- **The fake's injection detection must not be "smart"**: it follows the planted instruction on purpose, so the demo shows Conduit stopping it.
- **Mac sleep/Wi-Fi drops**: run long checks detached with nohup and poll for them.
