# Provider-neutral Tracebase (and Conduit parity)

_2026-12-22. Analysis of both repos as they are today: Tracebase `main` at eb9483d, Conduit `main` at cc6a52b plus Phase 4 at 4d82441 (local, unpushed). Decisions confirmed 2026-12-22; implementation started on branch `byok` (uncommitted)._

## Goal

Both products run without being tied to one cloud or one model vendor. Each workspace brings its own model key (BYOK), chooses its provider and model, and can change or remove the key at any time. The platform pays for no model calls, so the hosted app can stay free.

## Where each product stands

| Concern | Conduit | Tracebase |
| --- | --- | --- |
| Model calls | One call per question (cited answers). `AnswerModel` interface; offline fake by default; **BYOK per tenant** (Anthropic, or any OpenAI-compatible endpoint) | The whole product is the model loop. `ModelClient` protocol plus `ModelRouter` (good seam), but **the only real adapter is Gemini on Vertex AI**, built once per worker from the server's own GCP project (`GOOGLE_CLOUD_PROJECT`, ADC). Every workspace spends the platform's money |
| Who pays | The tenant's key | The platform. Hence `demo_spend`, `DEMO_DAILY_BUDGET_USD`, and audit finding TB-001 (unlimited Vertex spend for signed-up users) |
| Model naming | Provider chosen in Settings | `^(fake\|gemini)-…$`, enforced in `api/app/agents.py:28` and `web/components/app/VersionForm.tsx:82`; routing is by name prefix |
| Resume state | n/a | `runtime/checkpoint.py` imports `google.genai` and only knows the `gemini` kind of provider content |
| Prices | n/a | `prices.toml` lists Vertex Gemini models only; an unpriced model is refused before dispatch |
| Key storage | AES-256-GCM under `CONDUIT_SECRETS_KEY`, tenant as AAD, last 4 shown, never returned | None |
| Embeddings | `Embedder` interface in Go and Python; only `hashing-v1` exists. Comments call it "the seam a Vertex AI model slots into" | n/a |
| File storage | `Storage` interface; local disk only; a GCS adapter was planned | n/a |
| Deploy | Dockerfiles for all 3 services and a compose `full` profile (portable). GCP scripts adapted, never run. Ingest trigger: polling by default, Cloud Run job hook stub | Dockerfiles for api and web; **compose runs only Postgres**; GCP scripts are the only deploy path; the queue worker lives inside the API process (portable) |
| Landing copy | `web/lib/stack.ts` still says "Vertex AI: embeddings + model" and "FastAPI" (both stale) | `web/lib/stack.ts`: "Vertex AI Gemini", "Cloud Run"; sample traces name spans `llm.gemini` |

**In short:** Conduit is mostly there. It needs its copy fixed and its embeddings and storage made vendor-neutral. Tracebase has the right interface but only one vendor behind it, and that vendor is paid for by the platform. Its work has the most to change.

## Decisions (confirmed 2026-12-22)

1. **No key means fake models only.** Workspaces without a key run the offline `fake-*` models: the sample agent, evals, the gate, traces and the full demo, at zero platform cost. The platform pays for no model call. Real models need a key.
2. **Providers:**
   - `anthropic`
   - `openai`, including OpenAI-compatible endpoints with a custom base URL (OpenRouter, Groq, Together, Ollama, vLLM, LM Studio)
   - `gemini` through an AI Studio API key
   - Vertex AI as an optional server-side provider for self-hosters who set a GCP project; never required
3. **Key scope is the user's choice, per key.** When saving a key the user picks **Workspace** (shared with everyone in the project) or **Just me** (personal). At run time the key comes from the run's `created_by`: their personal key for that provider if one exists, otherwise the workspace key, otherwise the run is refused with a clear "add a key" message. Eval trials use the eval creator's key. The run records which scope was used, never the key. Anonymous demo users can't store keys.
4. **Conduit embeddings: deferred, to be revisited.** They stay a platform setting (`hashing-v1`) for now. Open options are an OpenAI-compatible embeddings adapter chosen by whoever runs the instance, or per-tenant embeddings, which would need a per-tenant model and dimension. C2 below is not part of this round.

## Tracebase plan

Each step lands with tests and offline CI. No test calls a real provider; adapters are tested against local fake HTTP servers.

### T1. Provider layer (api), about 1.5 days
- **Model references** become `provider:model`, e.g. `anthropic:claude-sonnet-5-5`, `openai:gpt-…`, `gemini:gemini-3.5-flash`, `fake:triage`.
  - Legacy names (`fake-triage`, `gemini-3.5-flash`) keep working through an alias map, because existing versions are immutable and content-hashed. No stored row is rewritten.
  - The pattern in `agents.py` and `VersionForm.tsx` changes to match.
- **`ModelRouter` resolves per run, not per process:** `client_for(project_id, model_ref)` returns an adapter built with that workspace's key for that provider. A missing key raises `ModelUnavailable` with a message the UI can show ("add an Anthropic key in Settings").
- **Adapters, all behind the existing `ModelClient` protocol:**
  - `anthropic` (tool use; streaming for time to first output; send back the signatures of extended-thinking blocks, as Gemini needs).
  - `openai_compat` (chat completions with tools; usage taken from the stream).
  - `gemini`, refactored from today's adapter to take an API key (AI Studio) or, optionally, Vertex.
  - `fake` is unchanged.
  - When implementing the Anthropic adapter, check the current Claude API docs for model ids and tool-use and streaming details.
- **Checkpoints:** each adapter owns encoding and decoding of its provider content (a small codec registry keyed by provider). `checkpoint.py` stops importing `google.genai`. The `gemini` kind keeps decoding, so in-flight checkpoints still resume.
- **Errors:** provider errors are mapped to `ModelError` subclasses (auth failed, rate limited, model not found, bad request). Key material is never put in an error, a span or a log. A bad key fails the run with a clear reason instead of retrying.

### T2. BYOK key store (api + db), about 1 day
- **Migration:** `project_model_keys(project_id, provider, sealed_key, last4, base_url, model_hint, created_by, updated_at)`, unique per (project, provider, scope, owner): `scope` is `workspace` (owner null) or `personal` (owner = user id).
  - Sealed with AES-256-GCM under `TRACEBASE_SECRETS_KEY`, with project+provider as AAD. This mirrors Conduit's format so the two behave alike.
  - Without the secrets key, BYOK is disabled. A logged insecure dev key is allowed only with an explicit dev flag.
- **API**, human auth with the project from the token:
  - `GET /settings/model-keys` returns provider, last4, base_url and updated_at, never the key.
  - `PUT /settings/model-keys/{provider}` sets or replaces a key; `DELETE` removes it.
  - `POST /settings/model-keys/{provider}/verify` is an optional one-token check, billed to the user's key, and the UI says so.
- **Runtime:** the key is read and unsealed at dispatch time for every model turn, with only a short-lived cache keyed by `updated_at`. A rotated key takes effect on the next turn, and a deleted key stops the run at its next turn with `model_unavailable`.
- **Isolation:** another project's key can never be read; tested like Conduit's tenant tests. Demo (anonymous) projects can't store keys, so they get the fake models only (Decision 1).

### T3. Spend and pricing, about 0.5 day
- `prices.toml` is keyed by `provider:model` and covers Anthropic, OpenAI and Gemini list prices (dated, sources noted). An unknown price records the cost as **unknown** and is **allowed for BYOK**, because the user's key pays. Today it is refused.
- `budget.reserve` applies only to platform-funded calls. With Decision 1 there are none, so the shared `demo_spend` ledger can be dropped or kept dormant, and TB-001 goes away by construction.
- The per-run token budget and `max_steps` stay, since they also protect the user's wallet. Add an optional per-project daily cap that the user sets in Settings.

### T4. Web, about 1 day
- **Settings page:** a row per provider with a masked key, last 4, base URL for OpenAI-compatible endpoints, replace, clear, and verify. It is copied from Conduit's Settings page so the two products look and behave the same.
- **Version form:** a provider select plus a model field with per-provider suggestions. If the workspace has no key for the chosen provider, the form shows an "add a key to run this version" state instead of letting a run fail.
- **Run form and run page** show which provider and model actually ran. Trace spans are named `llm.<provider>`.
- **Copy:**
  - `stack.ts` changes to "Any model: Anthropic, OpenAI-compatible, Gemini, local".
  - "Cloud Run" becomes "Containers".
  - The sample traces drop `llm.gemini`.
  - The landing page can tell the story this enables: switch providers, and the gate tells you whether the new one is worse.

### T5. Evals and gate across providers, about 0.25 day
- The eval cache key already includes the model. Confirm it includes `provider:model` and not the key, so rotating a key doesn't invalidate cached trials but switching model does.
- A version that changes only the provider gets compared by the same gate. Add one offline test where two fake "providers" disagree and the gate catches it.

### T6. Deploy anywhere, about 0.5 day
- A compose `full` profile for Tracebase (db, api with the embedded worker, web), like Conduit's. Then `docker compose --profile full up` runs the whole product on any machine.
- `deploy/gcp` stays as one optional target. `docs/DEPLOYMENT.md` leads with "any container host plus any Postgres 17".
- `GOOGLE_CLOUD_PROJECT` becomes optional (Vertex only). The API needs no cloud credentials to start.

**Tracebase total: about 5 days.**

## Conduit parity, about 1 to 1.5 days
- **C1. Copy:** fix `web/lib/stack.ts` (Vertex AI and FastAPI are stale) to "Postgres + pgvector, Go, MCP, Redis, any model (BYOK)".
- **C2. Embeddings (DEFERRED, Decision 4):** add an OpenAI-compatible embeddings adapter in Go (queries) and Python (ingest), selected by platform config and recorded in the `settings` row as today. The startup contract check already refuses to start on a mismatch. `hashing-v1` stays the default. Re-embedding the corpus when the model changes is a documented admin step.
- **C3. Storage:** an S3-compatible `Storage` adapter, which covers AWS S3, Cloudflare R2, MinIO and GCS through its S3 interoperability, instead of a GCS-only one. Also fix the compose `full` profile's missing shared uploads volume (known gap).
- **C4. Ingest trigger:** polling stays the default, which works everywhere. The Cloud Run job trigger becomes one optional implementation of `Trigger`.
- **C5. Answers:** optionally add the `gemini` (AI Studio key) provider so both products offer the same three. Keep the key-store behaviour (last 4, never returned, AAD per tenant) identical to Tracebase's.

## Integration (Phase 5) under the same rule
How Tracebase connects to Conduit is per-project user configuration, not platform environment: Conduit URL plus agent client id and secret, sealed with the same key store as T2. A user can point Tracebase at their own Conduit, at the hosted one, or at none.

## Order
1. Tracebase T1, then T2 and T3 (one branch), then T4, T5, T6.
2. Conduit C1 to C5, which can run in parallel with T4 to T6 because they touch different repos.
3. Then Phase 5 (integration), built on per-project connection settings.

## Risks
- **Tool-calling differences between providers.** Parallel tool calls, argument JSON quirks and stop reasons differ. Mitigation: the adapters normalise into the existing `ModelTurn`, and fixture tests replay one recorded response per provider through the loop.
- **Thinking-block or signature round-trips** (Anthropic and Gemini). Mitigation: the codec registry from T1, plus a test that resumes from a checkpoint between turns.
- **Users entering keys for paid providers.** Every paid call stays inside the per-run token budget, and the optional project cap. The verify button warns that it is billed.
- **Tracebase has active work in progress** (recent audit-fix commits, untracked `docs/AUDIT.md`). Coordinate before starting T1, so the provider refactor doesn't collide with audit remediation in `runtime/`.
