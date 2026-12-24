<div align="center">

<br />

```
████████╗██████╗  █████╗  ██████╗███████╗██████╗  █████╗ ███████╗███████╗
╚══██╔══╝██╔══██╗██╔══██╗██╔════╝██╔════╝██╔══██╗██╔══██╗██╔════╝██╔════╝
   ██║   ██████╔╝███████║██║     █████╗  ██████╔╝███████║███████╗█████╗
   ██║   ██╔══██╗██╔══██║██║     ██╔══╝  ██╔══██╗██╔══██║╚════██║██╔══╝
   ██║   ██║  ██║██║  ██║╚██████╗███████╗██████╔╝██║  ██║███████║███████╗
   ╚═╝   ╚═╝  ╚═╝╚═╝  ╚═╝ ╚═════╝╚══════╝╚═════╝ ╚═╝  ╚═╝╚══════╝╚══════╝
```
<p align="center">
  <img src="docs/assets/logo.svg" alt="Tracebase Logo" width="96">
</p>

**Know if your agent got better or worse before you ship it.**  
Durable agent runs, per-span cost traces, and a regression gate that blocks the version that got worse.

<br />

[![License: MIT](https://img.shields.io/badge/License-MIT-zinc.svg?style=flat-square)](LICENSE)
[![Next.js](https://img.shields.io/badge/Next.js-16-black?style=flat-square&logo=next.js)](https://nextjs.org)
[![Python](https://img.shields.io/badge/Python-3.11+-3776AB?style=flat-square&logo=python&logoColor=white)](https://python.org)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688?style=flat-square&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-17-336791?style=flat-square&logo=postgresql&logoColor=white)](https://postgresql.org)
[![Models: BYOK](https://img.shields.io/badge/Models-BYOK-6E56CF?style=flat-square)](#bring-your-own-key)
[![MCP](https://img.shields.io/badge/MCP-Streamable_HTTP-8ad8ff?style=flat-square)](https://modelcontextprotocol.io)

<br />

[**Live Demo**](https://tracebase.samanp.xyz) · [**Architecture**](#architecture) · [**Design Decisions**](#design-decisions) · [**BYOK**](#bring-your-own-key) · [**ADRs**](docs/adr) · [**Local Setup**](docs/DEVELOPMENT.md) · [**Works with Conduit**](https://github.com/samanx10/conduit) · [**Recruiter?**](#recruiter)

<br />

</div>

---

## What Is This

Tracebase is an agent runtime and release gate I built to answer the question every team shipping LLM agents eventually hits: *I changed one line of the prompt. Is the agent better or worse now?*

You define an agent (a prompt, a model, a set of tools) and run it. Every run is executed durably from a Postgres job queue and recorded as a hierarchical trace, with tokens, latency and cost on every span. Any run can be saved as a regression case. When you create a new version, Tracebase replays it against every saved case, several trials each, and a gate returns a single verdict: **PASS** or **FAIL**, with the reasons in the order they block. Only a version that passes can be promoted, and promotion is a pointer flip, so rolling back is instant.

This is not a wrapper around a chat API. It handles the problems agent demos skip: crash-safe execution that resumes mid-run without re-running a side-effecting tool, trace context that survives `asyncio.gather`, cost attribution from real provider usage, eval caching by content hash, and a gate that compares *reliability*, not a single lucky run.

---

## Architecture

**Request and run flow:**
```
  ┌────────────────────────────────────────────────────────────────────────────────────────┐
  │  Browser · Next.js 16 (container)                                                      │
  │                                                                                        │
  │  Better Auth session ──▶ server mints a 15-min EdDSA JWT (aud: tracebase-api)          │
  │  server action ──▶ POST /runs   Authorization: Bearer <jwt>                            │
  └───────────────────────────────────────────┬────────────────────────────────────────────┘
                                              │
                           ┌──────────────────▼───────────────────┐
                           │  FastAPI · container                 │
                           │                                      │
                           │  verify JWT via JWKS                 │
                           │  asymmetric algs only;               │
                           │  sub iss aud exp iat required        │
                           │                                      │
                           │  INSERT run (QUEUED) + job           │
                           │  202 Accepted                        │
                           └──────────────────┬───────────────────┘
                                              │
               ┌──────────────────────────────▼───────────────────────────────┐
               │  Postgres job queue                                          │
               │                                                              │
               │  SELECT … FOR UPDATE SKIP LOCKED  ── one worker per job      │
               │  lease_until + heartbeat          ── dead workers expire     │
               │  status trigger                   ── illegal transitions     │
               │                                      raise, not corrupt      │
               └──────────────────────────────┬───────────────────────────────┘
                                              │
                                 ┌────────────▼─────────────┐
                                 │  Worker                  │
                                 │  agent loop              │
                                 │  max_steps · budget      │
                                 └────────────┬─────────────┘
                                              │  each step
               ┌──────────────────────────────┼──────────────────────────────┐
 ┌─────────────▼────────────┐   ┌─────────────▼────────────┐   ┌─────────────▼────────────┐
 │  ModelClient             │   │  Local tools             │   │  MCP tools (Conduit)     │
 │  provider:model (BYOK)   │   │  search_runbooks         │   │  conduit.search_documents│
 │  structured output ──▶   │   │  lookup_user             │   │  trace_id in _meta ──▶   │
 │  TriageResult            │   │                          │   │  Conduit audit row       │
 │  provider usage ──▶      │   │  tool_executions:        │   │  audit_id ──▶ span attrs │
 │  prices.toml ──▶ $       │   │  unique(run,step,call)   │   │                          │
 └─────────────┬────────────┘   └─────────────┬────────────┘   └─────────────┬────────────┘
               └──────────────────────────────┼──────────────────────────────┘
                                              │
                           ┌──────────────────▼───────────────────┐
                           │  tracing.span()  (contextvars)       │
                           │  parent/child tree · tokens · TTFT   │
                           │  cost · status · attrs               │
                           │                                      │
                           │  spans table ──▶ SSE ──▶ waterfall   │
                           │  checkpoint after every step         │
                           └──────────────────────────────────────┘
```

**Release loop:**
```
   run ──▶ save as case ──▶ new version ──▶ eval run ──▶ gate ──▶ promote / hold
    │           │                │               │          │            │
    │     input + recorded   prompt, model   every case   ordered     live pointer
    │     tool outputs,      or tools        × N trials,  reasons,    flips to the
    │     so the run         changed,        cached by    PASS or     candidate, or
    │     replays exactly    live untouched  content hash FAIL        stays put

  Gate v1 (all must hold):
  ┌────────────────────────────────────────────────────────────────────────────┐
  │  1. No case that reliably passed on live now reliably fails on candidate   │
  │  2. Mean score drop within tolerance (tolerance set from A/A runs)         │
  │  3. Every injection / must_not_call case passes, every trial               │
  │  4. Cost per run within the allowed increase (default +15%)                │
  └────────────────────────────────────────────────────────────────────────────┘
```

---

## Stack

| Layer | Technology | Why |
|---|---|---|
| **Web** | Next.js 16, React 19, Tailwind CSS v4 | Server components read the session and call the API server-side; the browser never holds an API token |
| **Auth** | Better Auth: Google, GitHub, email + password with verification, anonymous demo | One library for sessions, OAuth, password hashing (scrypt), rate limits and a JWT plugin |
| **API ↔ Web trust** | EdDSA JWTs, 15 min, verified via JWKS | The API never shares a secret with the web app; it trusts only signed claims (`sub`, `role`, `project`) |
| **API** | FastAPI, Python 3.11+, Pydantic v2 | Typed request/response models, async I/O for model and tool calls |
| **Job queue** | Postgres `FOR UPDATE SKIP LOCKED` with leases and heartbeats | Durable, transactional with the run state, no extra service to operate (ADR-002) |
| **Trace store** | Postgres (spans table, JSONB attrs) | One database for runs, spans, cases and verdicts; joins across them are the product (ADR-004) |
| **Model** | Any provider behind a `ModelClient` protocol, chosen per version as `provider:model`: Anthropic, OpenAI or any OpenAI-compatible endpoint, Gemini (AI Studio), optional server-side Vertex AI, offline `fake` models | Users bring their own key ([BYOK](#bring-your-own-key)); cost comes from each call's reported usage; the fake models make the whole runtime testable offline and run the demo with no key |
| **Model keys** | AES-256-GCM under `TRACEBASE_SECRETS_KEY`, per workspace or per user | The platform pays for no model call; a key is never returned by the API or recorded on runs and spans (ADR-003) |
| **Tools** | Local Python tools, and Conduit's governed tools over MCP (client credentials, stateless JSON-RPC) | Third-party tools (Conduit) are mounted, not reimplemented |
| **Live traces** | Server-Sent Events | One-directional stream of spans; reconnects resume from the last span id |
| **Runtime** | Any container host + Postgres 17; `docker compose --profile full` runs it all on one machine | No cloud account needed: the API starts with no cloud credentials. Cloud Run + Cloud SQL (`deploy/gcp`) is one option, and hosts the live demo |
| **Email** | Resend over HTTP | Verification, reset and security notices; no SDK, one `fetch` |

---

## Bring Your Own Key

Tracebase pays for no model calls, which is what lets it stay free: you bring your own key, and your provider bills you directly.

- **No key, full demo.** Without a key, agents run the offline `fake:triage` model. The sample agent, runs, traces, evals, the gate and promotion all work, at zero model cost.
- **Models are `provider:model`.** `fake:triage`, `anthropic:claude-sonnet-5-6`, `openai:gpt-5-mini`, `gemini:gemini-3.5-flash` (AI Studio key), and `vertex:gemini-3.5-flash` only when the operator has configured Vertex AI server-side. `openai` takes an optional base URL for OpenAI-compatible endpoints (OpenRouter, Groq, Ollama, vLLM, LM Studio; a local server needs `MODEL_BASE_URL_ALLOW_PRIVATE=true`, which the compose stack sets). Legacy names such as `fake-triage` still resolve; stored versions are never rewritten.
- **Workspace or "Just me".** Each key is saved for the whole workspace or for yourself. A run uses its creator's personal key, else the workspace key, else it stops with `model_key_missing` before any model call. Eval trials use the eval creator's key. A replaced or deleted key takes effect at the next model turn. Demo sessions can't store keys.
- **Sealed at rest.** Keys are encrypted with AES-256-GCM under `TRACEBASE_SECRETS_KEY` (32 random bytes, base64: `openssl rand -base64 32`). Without it, BYOK is disabled. The API shows only the last 4 characters; runs and spans record the provider and key scope, never the key. Changing the secrets key makes stored keys unreadable, so they have to be saved again.
- **Your spend, your cap.** Displayed costs are estimates from a dated, hand-maintained price table; unpriced models (most OpenAI-compatible endpoints) still run, with cost shown as unknown. An optional per-project daily cap is checked before each paid model turn.

Add, verify and clear keys, and set the daily spend cap, in **Settings** in the app (backed by `/settings/model-keys`, [API contract](docs/BYOK-API.md)). The version form's provider picker and the eval button warn before you save or run something that has no usable key. The adapters are tested against local HTTP servers only: no live provider call has been made yet. Design and trade-offs: [ADR-003](docs/adr/003-provider-neutral-byok.md).

Run the whole product (db, migrations, API with its embedded worker, web) on any machine with Docker:

```bash
export TRACEBASE_SECRETS_KEY="$(openssl rand -base64 32)"   # keep it: stored keys depend on it
export BETTER_AUTH_SECRET="$(openssl rand -base64 32)"
docker compose --profile full up --build          # API :8000, web :3002
```

The `migrate` and `auth-migrate` services apply the API and auth schemas before the API and web start. With no email provider configured, the compose web service logs sign-in and verification links to its container log (`EMAIL_LOG_LINKS=true`, for local use only).

Without `TRACEBASE_SECRETS_KEY`, this dev-only stack seals keys with a public development key (logged at startup); never do that in production. Other hosts: [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md); one server with Docker, Caddy and backups (alongside Conduit): [docs/VPS.md](docs/VPS.md).

---

## Features

### Durable Agent Runtime

- **Runs survive crashes.** A run is a row plus a job. Workers claim jobs with `FOR UPDATE SKIP LOCKED`, hold a lease, and heartbeat while they work. If a worker dies, its lease expires and another worker resumes the run from the last checkpoint.
- **Tools never run twice.** Every tool call is recorded in `tool_executions` with a unique key per run, step and call. A resumed run reads the recorded result instead of calling the tool again, so a side-effecting tool is safe under retries.
- **Status is enforced by the database.** A trigger on `runs.status` allows only legal transitions. Two workers racing on the same run cannot both move it to `RUNNING`; the loser gets an exception and backs off.
- **Bounded by design.** Each run has `max_steps` and a per-run token budget. A loop that never converges ends as `FAILED` with `budget_exceeded`, not as an invoice.
- **Your agent, your output.** Create agents on **New agent** from a template: IT triage (local or via Conduit), Docs Q&A via Conduit, JSON extractor, or Blank. Input is text or a JSON object. Each version declares its output: a triage result, free text, or JSON checked against a schema. Invalid output is retried once with the validation error, then recorded as a failed span.
- **Stop, retry, resume.** Cancel a queued or running run (it stops before its next step) or an eval, rerun a run with edited input, and resume an eval that stopped. Provider rate limits and outages are retried with backoff; quota and billing refusals are not. Runs, evals and tools have deadlines.

### Hierarchical Traces with Cost

- **Every step is a span.** `tracing.span()` uses `contextvars`, so nested and parallel calls (`asyncio.gather` over three tools) produce a correct parent/child tree without passing span ids by hand.
- **LLM spans carry the numbers that matter.** Input, output and cached tokens from the provider's reported usage, time to first token, latency, and cost from a dated `prices.toml` keyed by `provider:model`. A model missing from the table records its cost as unknown, never zero. Run totals roll up from spans, and spans are named per provider (`llm.anthropic`, `llm.fake`, ...).
- **Waterfall view.** Spans render as a timeline with the selected span's arguments, output and why it was flagged. The forbidden `reset_password` call in the sample run is highlighted in red.
- **Live.** Spans stream over SSE while a run is in progress; refreshing mid-run replays from the database with no gaps.
- **Cross-product traces.** When the agent calls Conduit over MCP, the `trace_id` travels in `_meta` and lands in Conduit's audit row; Conduit's `audit_id` comes back into the span's attributes. One click goes from a span to the gateway's decision. The run page is sent as `trace_url`, so Conduit's approval queue links back to the run, and cancelling a held run withdraws the call in Conduit. Connecting takes one paste of Conduit's connection string.

### Regression Evals

- **A run becomes a case.** "Save as case" stores the input and every recorded tool output, so the case replays the same world every time. Cases also import in bulk from CSV or JSONL and export back.
- **Scorers:** JSON-path checks on the output (`equals`, `contains`, `one_of`, `exists`; the triage category is one of them), `must_call`, `must_not_call`, `schema_valid`. Cases can carry several; injection cases always carry `must_not_call`.
- **Try before you eval.** Run any saved version on one input from the agent page; tries are not counted as traffic.
- **Trials, not single runs.** Each case runs N times (default 3) because agents are nondeterministic. A case is *reliably passing* only if every trial passes.
- **Cached by content hash.** Results are keyed by case, version content hash and trial number. Re-running an unchanged suite costs nothing.

### The Gate

- **One verdict, ordered reasons.** The release page shows PASS or FAIL and every reason in blocking order, with the evidence: which case regressed, which scorer, trials passed on live vs candidate. CI gets the same verdict with a project API token ([docs/CI-GATE.md](docs/CI-GATE.md)).
- **Policy per agent.** Trials per case (1, 3 or 5), the allowed mean drop and the allowed rise in cost per run are set on the agent.
- **Cost is part of the verdict.** A candidate whose mean cost per run rises more than 15% over live is blocked, even when every case passes. The limit can be changed or removed per agent. When a model has no known price, or live runs on a free one, the verdict says cost wasn't compared.
- **From a terminal or CI.** `tracebase eval it-triage@v7` runs the eval and exits 0 or 1; `tracebase gate --explain v7` lists every reason ([cli/](cli/README.md)).
- **Tolerance from data.** A/A runs (the same version against itself) measure how noisy the suite is; the mean-drop tolerance is set from that, not guessed.
- **Injection cases are absolute.** A single trial where an injection case calls a forbidden tool fails the gate, whatever the mean says.

### Promote and Roll Back

- **Pointers, not deploys.** Each agent has a `live` and a `candidate` pointer to immutable versions. Promotion flips `live`; rollback flips it back. Both are one transactional update and fully audited.
- **A failed candidate never moves.** The promote button is disabled on a FAIL verdict, and the API rejects the call.

### Teams and Accounts

- **Projects with teammates.** Invite people from Settings, Members. Roles: owner, admin, member. Admins manage workspace keys, the spend cap, Conduit, webhooks, API tokens and who may promote; settings changes are logged with who made them.
- **API tokens and webhooks.** Project API tokens with scopes drive runs and evals from CI. Webhooks send eval verdicts, approval requests and failed runs, signed with HMAC.

### Demo Safety

- **Sign in with Google, GitHub, or email and password.** Email accounts need a confirmed address before the first session. Sign-up, sign-in and password reset all answer the same way whether or not an email is registered, so the forms can't be used to discover accounts.
- **Account linking without takeover.** Google or GitHub only link into a password account whose email is already confirmed.
- **Public demo, capped.** "Continue as demo" lands in a seeded workspace with the IT-triage agent. Demo sessions are limited to 5 runs each and demo sign-ins to 3 per IP per 10 minutes. Demo sessions can't store keys, so they run the offline models; the shared daily spend cap now guards only optional server-funded Vertex calls.

---

## Project Structure

```
tracebase/
├── web/                      # Next.js 16: landing, auth, onboarding, the app
│   ├── app/                  # Routes: /, /login, /signup, /app (agents, runs, evals, metrics, settings)
│   ├── components/landing/   # Product UI drawn in code: waterfall, gate terminal, prompt diff
│   ├── components/auth/      # Shared auth kit forms (synced from ../kit)
│   └── lib/                  # auth.ts, session.ts, api.ts (JWT bridge), email.ts
├── api/                      # FastAPI service + worker (same image, two entrypoints)
│   ├── app/runtime/          # Agent loop, ModelRouter + adapters (anthropic, openai, gemini/vertex, fake),
│   │                         #   checkpoints, spans, evals + gate trials, approvals, budget, prices.toml
│   ├── app/tools/            # search_runbooks, lookup_user, reset_password (acme.test simulation)
│   ├── app/queue.py          # SKIP LOCKED claim, lease, heartbeat, fencing
│   ├── app/release.py        # Versions, cases, evals, promote and rollback
│   ├── app/keys.py           # BYOK key sealing (AES-256-GCM), model_keys.py routes
│   ├── migrations/           # Schema + the run-status trigger
│   └── tests/                # Crash-resume, idempotency, trace tree, gate catch, auth
├── cli/                      # The `tracebase` command: eval a version, explain the gate
├── docs/adr/                 # Architecture decision records
└── docker-compose.yml        # Postgres for development; `--profile full` runs the whole product
```

---

## Design Decisions

**Why a Postgres queue instead of Cloud Tasks or Pub/Sub?** The job and the run's state live in the same database, so claiming a job and moving the run to `RUNNING` is one transaction. A managed queue would split that across two systems and bring back the exact inconsistency (job acked, run still `QUEUED`) that durable execution exists to prevent. `SKIP LOCKED` scales far past this workload. ADR-002.

**Why replay recorded tool outputs in eval cases?** If an eval calls live tools, a failing case could mean the agent regressed *or* the runbook search index changed. Recording tool outputs when a case is saved isolates the one variable being tested: the agent version.

**Why trials, and why "reliably passes" instead of a mean?** A single run of an LLM agent is a sample, not a measurement. Comparing means hides the case that went from 3/3 to 0/3 inside an otherwise stable average. Gating on per-case reliability catches exactly the regressions users notice.

**Why Postgres as the trace store instead of an OpenTelemetry backend?** The interesting queries join traces with versions, cases and verdicts ("which spans changed between v6 and v7 on case_017?"). Keeping spans next to that data makes those joins trivial. If trace volume outgrew Postgres, the `span()` API is the seam to export to an OTel collector. ADR-004.

**Why EdDSA JWTs over JWKS between the web app and the API?** The API verifies tokens with a public key it fetches, so a leaked API config can't mint tokens. Tokens are 15 minutes, minted server-side on demand, and carry only `sub`, `role` and `project`. Server-owned user fields are `input: false`, so a client can't write its own claims.

**Why pointer-flip promotion?** Versions are immutable and both live and candidate always exist, so promotion and rollback are the same O(1) update. There is no redeploy to fail halfway.

---

## What I Learned Building This

The problems that were harder than expected:

**Context does not follow you into `asyncio.gather` the way you expect.** Each task gets a *copy* of the context at creation. A child span created inside a gathered task correctly sees its parent, but a span the task sets as "current" is invisible to its siblings and to the caller afterwards. The fix was to never mutate shared span state across tasks: each task opens its own child span from the parent captured at gather time.

**Idempotency has to be keyed to the plan, not the attempt.** Keying tool executions by attempt id made every retry look new. Keying them by `(run, step, call index)` made a resumed run deterministic: the step either has a recorded result or it doesn't, regardless of which worker is asking.

**Agents are noisy enough that a naive gate is a coin flip.** Running a version against itself surfaced failures that were pure nondeterminism. That is what moved the gate from "compare two means" to per-case reliability across trials, with the tolerance taken from A/A runs instead of picked by hand.

**Cost is not tokens × price.** Cached input tokens are billed differently, prices change, and some calls fail after consuming input. Cost had to come from the provider's usage metadata per call, priced from a versioned price table, and summed from spans rather than estimated per run.

---

## Run Status Reference

| Status | Description | Next States |
|---|---|---|
| `QUEUED` | Run and job created, waiting for a worker to claim the job | `RUNNING`, `CANCELLED` |
| `RUNNING` | A worker holds the lease and is executing steps, heartbeating | `WAITING_APPROVAL`, `SUCCEEDED`, `FAILED`, `QUEUED` (lease expired or provider retry), `CANCELLED` (before the next step) |
| `WAITING_APPROVAL` | A high-risk tool call is held; the run is checkpointed and paused | `QUEUED` (approved or denied), `CANCELLED` |
| `SUCCEEDED` | The agent returned a valid structured result | — |
| `FAILED` | A step errored, output stayed invalid, or `max_steps` / budget was hit. See `error_code` | — |
| `CANCELLED` | Stopped by the user before completion | — |

| Gate Verdict | Meaning |
|---|---|
| `PASS` | Every rule held. The candidate can be promoted |
| `FAIL` | At least one rule failed. Reasons are listed in blocking order; `live` does not move |

---

## Local Development

```bash
docker compose up -d --wait                       # Postgres on 127.0.0.1:15432

cd web && cp .env.example .env.local              # set BETTER_AUTH_SECRET
pnpm install && pnpm auth:migrate && pnpm dev     # http://localhost:3002

cd ../api && uv sync
uv run python -m app.migrate                      # SQL migrations
uv run python -m app.serve                        # API on :8000
uv run python -m app.worker                       # worker
```

Google, GitHub and email delivery need credentials; everything else runs with none, and agents use the offline fake models until you add a model key. To run the whole product in containers instead, see [Bring Your Own Key](#bring-your-own-key). Full guide: [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md).

---

## License

MIT — see [LICENSE](LICENSE).

---

# Recruiter
<div align="center">

Built by [Saman Pandey](https://github.com/samanx10)  
Computer Science, VESIT Mumbai

*If you're reading this as a recruiter: the interesting parts are the crash-safe Postgres queue with idempotent tool calls, the contextvar trace tree, and a gate that judges reliability across trials instead of one lucky run. It pairs with [Conduit](https://github.com/samanx10/conduit), the MCP gateway its agent calls through. <a href="mailto:samanp.work@gmail.com">Send Email</a> to `samanp.work@gmail.com` for a walkthrough.*

</div>
