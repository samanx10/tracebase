# BYOK API contract (for the web app)

_2026-12-22, branch `byok`. Backend for T1–T3, T5, T6 of docs/PROVIDER-NEUTRAL-PLAN.md.
The web work (T4) builds against this document._

All routes use the same bearer JWT as the rest of the API; the project comes from the
token. Demo (anonymous) sessions can call every GET, and get **403** on every write.

Roles (token claim `role`: `owner`, `admin`, `member`, `demo`; a token without one, or
with the old `user`, counts as `member`): members add, verify and clear their own
personal keys. Workspace keys (PUT, DELETE and verify with `scope=workspace`), the spend
cap, the Conduit connection and release access need `admin` or `owner`. Every change is
recorded in `settings_events` (`GET /settings/events`, admins only).

## Errors

New routes return errors as `{"detail": "<message for people>", "code": "<machine code>"}`.
`detail` is always a string, so the existing `apiErrorMessage()` keeps working; branch on
`code`. Validation errors stay FastAPI's 422 array (no `code`).

| HTTP | code | When |
| --- | --- | --- |
| 403 | `demo_read_only` | Demo session tried to write |
| 403 | `role_required` | A member tried an admin-only change (workspace key, spend cap, Conduit, release access) |
| 403 | `promote_not_allowed` | A member promoted or rolled back while the project's "members may promote" is off |
| 503 | `byok_disabled` | Server has no `TRACEBASE_SECRETS_KEY`: keys can't be stored |
| 422 | `invalid_base_url` | base_url on a non-openai provider, non-http(s), embedded credentials, plain http, or a private/loopback/link-local target (unless the operator allows it) |
| 404 | `key_not_found` | DELETE or verify of a key that doesn't exist (for that scope and caller) |
| 503 | `provider_unavailable` | verify for a provider this server can't build |

## Model references

A version's `model` is `provider:model`:

| provider | example | key |
| --- | --- | --- |
| `fake` | `fake:triage` | none, offline, free |
| `anthropic` | `anthropic:claude-sonnet-5-6` | user's Anthropic key |
| `openai` | `openai:gpt-5-mini`, `openai:meta-llama/llama-3.1-70b`, `openai:llama3.1:8b` | user's key, optional `base_url` for compatible endpoints |
| `gemini` | `gemini:gemini-3.5-flash` | user's AI Studio key |
| `vertex` | `vertex:gemini-3.5-flash` | none; server-side, only if the operator configured it |

- Split on the **first** `:`. Provider: `[a-z][a-z0-9_]*`, one of the five above. Model id:
  `[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,127}` (may contain `:` and `/`).
- Legacy names stay valid forever (versions are immutable): `fake-<x>` means `fake:<x>`;
  `gemini-<x>` means `<legacy>:gemini-<x>`, where `<legacy>` is given by
  `GET /models/providers` → `legacy_aliases["gemini-"]` (`vertex:gemini-` on a server with
  a GCP project, else `gemini:gemini-`). Display legacy names as their resolved form.
- `POST /agents` and `POST /agents/{id}/versions` reject an unknown provider or malformed
  ref with 422 (message contains `unknown provider` or `model must be provider:model`).
  Creating a version does **not** require a key; a run without one fails cleanly (below).
- The same prompt/tools/steps with `fake-triage` vs `fake:triage` is detected as identical
  (409 "Identical to vN").
- The sample agent is now created with `fake:triage` (was `fake-triage`).
  `web/components/app/VersionForm.tsx` still enforces the old `^(fake|gemini)-…$` pattern
  and must accept `provider:model`.

## GET /models/providers

What the version form needs: providers, suggested models and whether the caller can run each.

```json
{
  "byok_enabled": true,
  "providers": [
    {
      "id": "anthropic",
      "label": "Anthropic",
      "kind": "byok",
      "needs_key": true,
      "needs_base_url": false,
      "suggested_models": ["claude-sonnet-5-6", "claude-opus-5-6", "claude-haiku-5-5", "..."],
      "verify_model": "claude-haiku-5-5",
      "keys": {"workspace": true, "personal": false},
      "available": true,
      "unavailable_reason": null
    }
  ],
  "legacy_aliases": {"fake-": "fake:", "gemini-": "gemini:gemini-"}
}
```

- Order: `fake`, `anthropic`, `openai`, `gemini`, `vertex`.
- `kind`: `offline` (fake), `byok` (anthropic, openai, gemini), `server` (vertex).
- `needs_base_url` is true only for `openai` (the field is optional; empty = api.openai.com).
- `keys` reflects keys the **caller** could use: the workspace key, and their own personal key.
- `available`: a run created by the caller would find a client and key right now.
  `unavailable_reason` (string, only when not available), e.g. "Add a key for Anthropic in
  Settings.", "Demo sessions run offline models only. Sign in to add a key.",
  "Model keys are disabled on this server.", "Not configured on this server." (vertex).
- `suggested_models` are suggestions; any model id the provider serves is accepted.

Version form: provider select + model combobox (suggestions); if the chosen provider is not
`available`, show the reason and an "Add a key" link to Settings instead of letting a run fail.
Note that availability is per caller: a run uses its **creator's** personal key, else the
workspace key.

## Model keys

Key summary object (the key itself is never returned):

```json
{
  "provider": "openai",
  "scope": "workspace",
  "last4": "2222",
  "base_url": "https://openrouter.ai/api/v1",
  "set_by_you": true,
  "updated_at": "2026-12-22T10:00:00.123456Z"
}
```

`scope` is `workspace` (shared with everyone in the project) or `personal` ("Just me").
`set_by_you`: whether the caller saved the current value (always true for personal keys).

### GET /settings/model-keys

```json
{"byok_enabled": true, "insecure_dev_key": false, "keys": [KeySummary, ...]}
```

Workspace keys of the project plus the caller's own personal keys, ordered by provider,
workspace before personal. Never another user's personal key. `byok_enabled: false` (with
`keys: []`) when the server has no secrets key: show the Settings page read-only with an
explanation. `insecure_dev_key: true` means a development server sealing keys with a public
key: show a warning.

### PUT /settings/model-keys/{provider}

`provider` ∈ `anthropic | openai | gemini` (else 422).

```json
{"key": "sk-...", "scope": "workspace", "base_url": null}
```

- `key`: 8–1000 chars after trimming, no internal whitespace.
- `scope`: required, `workspace | personal`. Ask the user every time ("Workspace" vs "Just me").
- `base_url`: openai only; optional. Stored without a trailing slash.
- Creates or replaces the key for (project, provider, scope, caller-if-personal).
  200 → KeySummary. Errors: 403 `demo_read_only`, 503 `byok_disabled`, 422 `invalid_base_url`, 422 validation.
- Replacing takes effect on the next model turn of any run, including running ones.

### DELETE /settings/model-keys/{provider}?scope=workspace|personal

204, or 404 `key_not_found`. Personal = the caller's own. Any project member can delete the
workspace key. Running runs that depended on it stop at their next model turn with
`model_key_missing`.

### POST /settings/model-keys/{provider}/verify?scope=workspace|personal[&model=...]

Makes one tiny real call with the stored key (billed to that key: a handful of tokens; say
so next to the button). `model` defaults to the provider's `verify_model`; pass it for
OpenAI-compatible endpoints whose models differ. Always 200 when the key exists:

```json
{"provider": "openai", "scope": "workspace", "model": "gpt-5-nano",
 "ok": true, "code": null, "message": null, "latency_ms": 412}
{"provider": "openai", "scope": "workspace", "model": "gpt-5-nano",
 "ok": false, "code": "model_auth_failed", "message": "OpenAI rejected the API key (401). ..."}
```

`code` on failure is one of the run error codes below. 404 `key_not_found`, 403, 503 as above.
Times out after 30 s (`model_timeout`).

## Daily spend cap

### GET /settings/spend

```json
{
  "daily_spend_cap_usd": 5.0,
  "today": {"day": "2026-12-22", "known_usd": 0.0123, "unknown_cost_calls": 2}
}
```

`daily_spend_cap_usd` null = no cap. `today` is the project's paid model turns (BYOK and
server) for the current UTC day. `known_usd` sums turns whose model is in the price table;
`unknown_cost_calls` counts turns whose cost is unknown (unpriced models, e.g. most
OpenAI-compatible endpoints). Show both: "≈ $0.01 + 2 calls with unknown cost".

### PUT /settings/spend

`{"daily_spend_cap_usd": 5}` or `{"daily_spend_cap_usd": null}`. 0 < cap ≤ 100000, 2 decimals.
200 → same shape as GET. 403 `demo_read_only` for demo, `role_required` for members.

Semantics to explain in the UI: the cap is checked before each paid model turn, so a turn
can overshoot it by at most its own cost; unknown costs never count toward it; fake models
are never capped. A run stopped by the cap fails with `spend_cap`.

## Runs and traces

`GET /runs` and `GET /runs/{id}` gain:

- `provider`: provider that ran (`fake`, `openai`, ...) or null for runs from before this change.
- `key_scope`: `workspace | personal | server` or null (fake, or failed before a key was found).

Model spans are now named `llm.<provider>` (`llm.fake`, `llm.anthropic`, ...; was
`llm.generate`) with attrs `provider`, `model` (id), `model_ref` (`provider:model`),
`key_scope` (when a key was used), plus the existing `ttft_ms`, `price_known`,
`cached_input_tokens`. On failure: `error` (message) and `error_code`. The root
`agent.run` span attrs carry `provider`, `key_scope` and `error_code`.

### Run error codes (`runs.error_code`)

New or newly meaningful codes; all are terminal (no retry):

| code | meaning | UI |
| --- | --- | --- |
| `model_key_missing` | No key for the provider for this run's creator (or BYOK disabled, demo session, or the stored key can't be decrypted after a secrets-key change) | "Add a key" link to Settings |
| `model_unavailable` | Unknown provider, or `vertex` not configured | Explain; suggest another provider |
| `model_auth_failed` | Provider rejected the key (401/403) | "Check or replace the key" |
| `model_rate_limited` | 429 or 402: rate limit, quota or billing on the user's account | "Try later or check your provider account" |
| `model_not_found` | Provider doesn't serve that model id to this key (404) | "Check the model id" |
| `model_bad_request` | Provider rejected the request (400/413/422) | Show message |
| `model_refused` | The model declined (refusal / content filter / safety) | Show message; counts as a behaviour failure in evals |
| `model_timeout` | Call exceeded its deadline | Retry later |
| `model_error` | Any other provider failure | Show message |
| `spend_cap` | Project daily cap reached, or the server-funded (vertex) daily budget | Link to the spend setting |

Existing codes (`budget_exceeded`, `usage_unknown`, `max_steps_exceeded`, `invalid_output`, ...)
are unchanged. Messages never contain key material.

## Evals

- Eval trials run with the **eval creator's** keys (personal, else workspace).
- An eval stops with `status: "error"` and no verdict if a trial hits `model_key_missing`,
  `model_auth_failed`, `model_rate_limited`, `model_not_found`, `model_bad_request`,
  `model_unavailable`, `model_error`, `model_timeout`, `spend_cap` or `usage_unknown`;
  `error_message` names the code.
- A candidate that only changes provider/model is gated like any other version.
- The eval cache key includes the resolved `provider:model`, not the key or its scope:
  rotating a key reuses cached trials, switching model does not.

## Release access

### GET /settings/release-access

Everyone in the project. `promote_denied_reason` is the copy to show beside a disabled
Promote or Roll back button.

```json
{"members_may_promote": false, "role": "member", "can_promote": false,
 "promote_denied_reason": "Only workspace admins can promote or roll back in this project.",
 "can_change": false}
```

### PUT /settings/release-access

`{"members_may_promote": true}`. Admin or owner. 200 → same shape as GET. Demo sessions
always may promote and roll back in their own sandbox project.

`POST /agents/{id}/promote` and `POST /agents/{id}/rollback` return 403
`promote_not_allowed` when the caller can't (after the agent's 404 check).

## Settings audit

### GET /settings/events?limit=50&before=<id>

Admin or owner. Newest first: `{"events": [{id, actor, actor_role, action, target,
detail, created_at}], "next_before": <id or null>}`. Actions: `model_key.set`,
`model_key.delete`, `spend_cap.set`, `conduit.set`, `conduit.delete`,
`release_access.set`. Details never hold a secret (keys by scope and last four).
