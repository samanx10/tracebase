# Deploying Tracebase

Tracebase runs on **any container host plus any Postgres 17**. It needs no cloud
account and pays for no model calls: users bring their own model keys (BYOK), and
without a key they get the offline fake models. Google Cloud is one option, documented
below; nothing in the product depends on it.

**On one VPS** (Docker, Caddy with automatic https, backups, and Conduit on the same
box): [docs/VPS.md](VPS.md), the step-by-step runbook for `deploy/vps/`.

## Anywhere: two containers and a database

What you run:

| Piece | Image | Notes |
| --- | --- | --- |
| Postgres 17 | any (managed or `postgres:17`) | One database. The web app keeps auth tables there, the API everything else |
| API | `api/Dockerfile` | `python -m app.serve` (default CMD). Runs the job-queue worker inside the process; keep at least one instance up with CPU between requests, or run `python -m app.worker` separately |
| Migrations | the API image | `python -m app.migrate` before each new API version (advisory-locked, safe to race) |
| Web | `web/Dockerfile` | Next.js standalone. Run `pnpm auth:migrate` (from `web/`) once against the database for Better Auth's tables |

Try the whole product on one machine:

```bash
docker compose --profile full up --build   # db, both migrations, api :8000, web :3002
```

Plain `docker compose up` still starts only Postgres, for local development. The `full`
profile runs Better Auth's migration (`auth-migrate`) and the API's (`migrate`) before
the servers start. It uses dev-only values and the public development secrets key
(logged at start); pass `TRACEBASE_SECRETS_KEY` and `BETTER_AUTH_SECRET` (env or
`--env-file`) to use real ones. With no mail provider, `EMAIL_LOG_LINKS=true` prints
verification and reset links to `docker compose logs web`; never set it in production.

### API environment

| Variable | Required | What |
| --- | --- | --- |
| `DATABASE_URL` | yes | `postgresql://user:pass@host:5432/db` |
| `AUTH_JWKS_URL`, `AUTH_ISSUER` | yes | The web app's `<WEB_URL>/api/auth/jwks` and `<WEB_URL>` |
| `CORS_ORIGINS` | yes | The web app's origin |
| `TRACEBASE_SECRETS_KEY` | for BYOK | **Secret.** `openssl rand -base64 32`. Seals users' model keys (AES-256-GCM). Unset: model keys are disabled and only fake models run. Changing it makes stored keys unreadable (users re-enter them); keep it in your secret store and back it up |
| `TRACEBASE_INSECURE_DEV_SECRETS` | no | `true` uses a fixed public key when the above is unset. Local only |
| `MODEL_BASE_URL_ALLOW_PRIVATE` | no | `true` lets users point the OpenAI-compatible provider at private or loopback addresses (self-hosted Ollama, vLLM). Leave off on a multi-tenant host: the server makes the calls |
| `GOOGLE_CLOUD_PROJECT`, `GOOGLE_CLOUD_LOCATION` | no | Enables Vertex AI as a server-side provider paid by that project (ADC credentials). Optional; omit to run with no cloud credentials |
| `DEMO_DAILY_BUDGET_USD` | no | Daily ceiling for server-funded (Vertex) calls only. BYOK calls are never charged to it |
| `LEGACY_GEMINI_PROVIDER` | no | `auto` (default): versions saved as `gemini-*` run on Vertex when `GOOGLE_CLOUD_PROJECT` is set, else on the user's Gemini key |
| `WORKER_ENABLED`, `WORKER_CONCURRENCY`, `RUN_TOKEN_BUDGET`, `MODEL_CALL_TIMEOUT_SECONDS` | no | See `api/app/config.py` |
| `TRACEBASE_WEB_URL` | no | Base of the run link sent to Conduit with every call (`<url>/app/runs/<id>` as `_meta.trace_url`). Unset falls back to `AUTH_ISSUER`; set it wherever the web app isn't at that address |
| `CONDUIT_URL_ALLOW_PRIVATE` | no | `true` lets a project connect to a Conduit gateway on a private or loopback address. Local only |
| `WEBHOOK_URL_ALLOW_PRIVATE` | no | `true` allows loopback and private webhook URLs. Local only. Webhooks also need `TRACEBASE_SECRETS_KEY` (it seals their signing secrets) |
| `WEBHOOK_TIMEOUT_SECONDS`, `WEBHOOK_MAX_ATTEMPTS` | no | 10 s per delivery; 8 attempts (10 s, 30 s, 2 m, 10 m, 30 m, 1 h, 3 h), then the delivery is marked failed |
| `RUN_DEADLINE_SECONDS`, `EVAL_DEADLINE_SECONDS`, `TOOL_TIMEOUT_SECONDS` | no | 900, 7200 and 30. A run past its deadline fails with `run_deadline_exceeded`; an eval past its deadline errors (resumable); a tool call past its timeout fails the run with `tool_timeout`. Deadlines count from each claim |
| `RUN_MAX_RETRIES`, `EVAL_MAX_RETRIES`, `RETRY_MAX_DELAY_SECONDS` | no | 3, 10 and 300. Provider 429s, 5xx and timeouts hand the job back with backoff (raised to `Retry-After`, capped). Quota and billing refusals are never retried |
| `PROJECT_MAX_RUNNING`, `PROJECT_MAX_QUEUED` | no | 2 and 50. Jobs one project may have running while other projects wait (a soft cap), and its backlog cap (per-project override in `/settings/runtime`) |
| `RUN_RATE_PER_MINUTE`, `RUN_RATE_BURST` | no | 60 and 20. Token bucket on run and eval creation per project; over it is 429 `quota_exceeded` with `Retry-After` |
| `EVAL_CONCURRENCY` | no | 4. Trials run at once within one eval (per-project override) |
| `RUN_RETENTION_DAYS` | no | Unset keeps everything. Otherwise finished traffic runs older than this are deleted; runs referenced by eval cases or eval results are kept. The project setting wins |
| `ALLOW_PENDING_MIGRATIONS` | no | `false`. The API refuses to start while migrations are pending, so run `python -m app.migrate` first. `true` starts anyway, and `/readyz` answers 503 until they are applied. Not for production |
| `LOG_LEVEL`, `LOG_FORMAT` | no | `INFO` and `json`. JSON lines carry `request_id`, `job_id`, `run_id` and `eval_id`; use `text` locally. `python -m app.serve` and the worker configure logging; the bare `uvicorn` CLI doesn't |
| `WORKER_POOL_TIMEOUT_SECONDS`, `WORKER_POOL_MAX_LIFETIME_SECONDS` | no | 5 and 1800. The worker's own connection pool. `JOB_LEASE_SECONDS` must be at least 3 × the pool timeout (checked at start) |
| `SSE_MAX_LIFETIME_SECONDS`, `SSE_MAX_STREAMS_PER_USER` | no | 900 and 10. A progress stream ends with `event: reauth` after its lifetime; the browser reconnects. The stream cap is per API process |

Health: `/healthz` answers while the process is up; `/readyz` checks the database,
pending migrations, the progress listener, the worker, queue depth and the oldest queued
job, and answers 503 when not ready. Point load balancers at `/readyz`. Every response
carries `X-Request-ID` (a valid incoming one is echoed).

### Web environment

The web app needs `DATABASE_URL`, `BETTER_AUTH_URL`, `BETTER_AUTH_SECRET` (secret),
`API_URL`, and optionally the OAuth and Resend values in `web/.env.example`. Also:

| Variable | Default | What |
| --- | --- | --- |
| `AUTH_IP_HEADERS` | `x-forwarded-for` (local and Vercel only) | Comma-separated headers Better Auth reads the client IP from, for its per-IP limits. List only headers your one proxy sets, replacing any client value. **Required on a public https origin off Vercel**: the web app refuses to start without it |
| `AUTH_TRUSTED_PROXIES` | none | Comma-separated proxy IPs or CIDRs. With them, a forwarded chain is walked right to left past these hops |
| `API_PUBLIC_URL` | `API_URL` | The API address CI reaches, shown in the API token snippet. Set it when `API_URL` is internal (compose `http://api:8080`, a Cloud Run internal URL) |
| `SITE_GITHUB_URL` | none | https URL of the public repository. Unset hides the GitHub, Documentation, README and "Source and docs" links |
| `SITE_CONTACT` | none | Email address or https URL for the footer Contact link and the legal pages (they fall back to `tracebase@samanp.xyz`) |

The web app also refuses to start on a public https origin when `BETTER_AUTH_SECRET` is
one of the repo's placeholders (`...not-a-secret...`, `...placeholder...`).

### Upgrading to Phase 8

Apply migrations 012 to 018 (`python -m app.migrate`) **before** starting the new API: it
refuses to start with pending migrations. Run `pnpm auth:migrate` from `web/` too: it adds
Better Auth's organization tables and turns every existing workspace into an organization
with the same id, its creator as owner (idempotent). Tokens issued before the upgrade read
as member until they refresh (15 minutes), so workspace-key, spend and Conduit writes can
answer 403 `role_required` in that window. Migration 018 replaces the
`conduit_connections` primary key with `UNIQUE NULLS NOT DISTINCT (project_id, agent_id)`
(Postgres 15+) and renames old `denied` Conduit decisions to `rejected`.

### Upgrading to the gate's cost limit

Apply migration 019 before starting the new API. Stop old workers first: they would
finish evals without the cost rule. From then on a new eval also fails when the candidate
costs more than 15% more per run than live. `GATE_MAX_COST_INCREASE` changes that default
(`0.15` = +15%, up to `10`); an agent's release policy can set its own limit, or none.

## Option: Google Cloud (Cloud Run + Cloud SQL)

What you run, why you run it, and what happens when you do. Read it top to bottom the
first time; after that, a release is one command (`bash deploy/gcp/deploy.sh`).

### The shape of it

```
 browser ──► tracebase-web (Cloud Run, Next.js) ──JWT──► tracebase-api (Cloud Run, FastAPI)
                    │                                          │            │
                    └──────── Cloud SQL (Postgres 17) ◄────────┘            └──► model providers
                                                                                     (users' keys; Vertex optional)
                     users, sessions        agents, runs, spans, evals
```

- **Two Cloud Run services.** Cloud Run runs a container when a request arrives and scales
  to zero when none do, so an idle demo costs close to nothing. Each service has its own
  service account (its identity) with only the permissions it needs.
- **One Cloud SQL instance**, one database. The web app keeps auth tables there (Better
  Auth); the API keeps everything else. Cloud SQL is the one piece that is **always on**
  and therefore always costs money (see Costs).
- **Secret Manager** holds every secret. Nothing secret is in git, in an image, or in a
  Cloud Run env var you can read in the console; Cloud Run injects secrets at start.
- **Artifact Registry** stores the images. **Cloud Build** builds them, so you don't need
  Docker locally to deploy.
- **The browser never talks to the API.** The web server mints a 15-minute JWT from the
  session and calls the API itself; the API checks it against the web app's public keys
  (`/api/auth/jwks`). That's why each service is told the other's URL at deploy time.

### Accounts you need (one-time)

| Account | What for | Cost | Where |
| --- | --- | --- | --- |
| **Google Cloud** project with billing | Everything above | Pay as you go; ~$10–15/month idle (Cloud SQL) | console.cloud.google.com → New project. Then Billing → link a billing account |
| **gcloud CLI** on your machine | Running the scripts | Free | cloud.google.com/sdk/docs/install |
| **Cloud SQL Auth Proxy** | One-off auth-table migration from your laptop | Free | cloud.google.com/sql/docs/postgres/sql-proxy |
| **GitHub** repo | Code + CI (already: samanx10/tracebase) | Free for public repos | — |
| **Google OAuth client** (optional) | "Continue with Google" | Free | Google Cloud console → APIs & Services → OAuth consent screen, then Credentials |
| **GitHub OAuth app** (optional) | "Continue with GitHub" | Free | github.com/settings/developers → New OAuth App |
| **Resend** (needed for email sign-up) | Confirmation and password-reset email | Free tier: 3,000 emails/month | resend.com → add and verify a domain you own → API key |
| A domain (optional) | A nice URL instead of `*.run.app` | ~$10/year | any registrar |

Without the optional ones, the app still deploys and the **demo** works. Without Resend,
email sign-up fails loudly in production by design (it never pretends to send).

### OAuth callback URLs

OAuth providers only redirect back to URLs you register. After the first deploy prints
the web URL (`https://tracebase-web-<number>.<region>.run.app`, or your domain):

- Google: Authorized redirect URI `<WEB_URL>/api/auth/callback/google`
- GitHub: Authorization callback URL `<WEB_URL>/api/auth/callback/github`

A mismatch here is the classic `redirect_uri_mismatch` error.

### Step 1. Sign in with gcloud

```bash
gcloud auth login                         # you, for running gcloud commands
gcloud auth application-default login     # credentials the Cloud SQL proxy uses
```

**What happens:** a browser window asks you to allow the Google Cloud SDK. Tokens land in
your user profile, never in the repo.

### Step 2. Edit `deploy/gcp/config.sh`

Set `PROJECT_ID` (the id, e.g. `tracebase-482913`, not the display name) and `REGION`.
Pick one region close to your users and keep it: Cloud Run, Cloud SQL and the registry
should sit together. `BUDGET_USD` is the alert threshold.

### Step 3. One-time setup: `bash deploy/gcp/setup.sh`

Safe to re-run: each step checks before it creates. What it does, in order:

1. **Checks billing is linked.** Without it, nothing else can be created.
2. **Enables APIs:** Cloud Run, Cloud SQL Admin, Artifact Registry, Cloud Build, Secret
   Manager, Vertex AI, Billing Budgets, IAM. Google projects start with almost everything
   off; enabling is free.
3. **Creates the image repository** in Artifact Registry.
4. **Creates the Cloud SQL instance** (`db-f1-micro`, Postgres 17, 10 GB, daily backups at
   03:00 UTC) and the `tracebase` database. **This takes about 10 minutes.**
5. **Creates the database user with a random 32-character password** and stores two
   connection strings as secrets (`tracebase-db-url-api`, `tracebase-db-url-web`). They
   point at a unix socket (`/cloudsql/<connection name>`): Cloud Run mounts a socket to
   the instance, so the database never needs a public IP or an allow-list. The password
   is also written to `deploy/gcp/.db-password` (gitignored, owner-only) for step 4.
6. **Creates the Better Auth signing secret** and the **BYOK secrets key**
   (`tracebase-secrets-key`, random 32 bytes, read only by the API).
7. **Asks for the optional secrets**: Google and GitHub client id and secret, and the Resend API
   key. Input is hidden; press Enter to skip any. Re-run later to add them.
8. **Creates two service accounts** and grants only what each needs:
   - `tracebase-api`: connect to Cloud SQL, call Vertex AI (used only with
     `ENABLE_VERTEX=true`), read its database secret and the BYOK secrets key.
   - `tracebase-web`: connect to Cloud SQL, read its own secrets.
   Neither can read the other's secrets or touch anything else in the project.
9. **Creates a budget alert** at `$BUDGET_USD`/month, emailing billing admins at 50%, 90%
   and 100%. A budget **alerts, it doesn't stop spending.**

### Step 4. Auth tables: `bash deploy/gcp/auth-migrate.sh`

Better Auth's tables (users, sessions, accounts, signing keys) are created by its own CLI
from the web app's config. The script starts the **Cloud SQL Auth Proxy** (an encrypted
tunnel using your gcloud login), runs `pnpm auth:migrate` through it, and stops the proxy.
Run it again only when the auth config adds fields.

### Step 5. Deploy: `bash deploy/gcp/deploy.sh`

Run from a clean commit; the image tag is the commit hash, so you always know what's live.

1. **Works out both URLs** from the project number. Cloud Run's URLs are deterministic
   (`https://<service>-<project number>.<region>.run.app`), so each service can be told
   the other's address before either exists.
2. **Builds both images on Cloud Build** and pushes them to Artifact Registry.
3. **Migrates the database** with a Cloud Run **job** running the API image with
   `python -m app.migrate`. A job runs to completion and stops, unlike a service. The
   migrations take an advisory lock, so two deploys at once can't both apply them. If a
   migration fails, the script stops here and the old version keeps serving.
4. **Deploys the API** with its service account, the Cloud SQL socket, the database secret,
   and the web app's URL (to verify JWTs, allow CORS, and link runs from Conduit as
   `TRACEBASE_WEB_URL`).
   It runs with **`--no-cpu-throttling`**. The job-queue worker runs inside the API
   process and works between requests; Cloud Run normally throttles CPU outside a
   request, so without the flag queued runs would stall. It costs a little more per
   active instance, and saves running a separate always-on worker service. Runs are
   durable either way: if an instance dies mid-run, its lease expires and the next
   instance resumes the run from its checkpoint (ADR-002). A run queued while every
   instance is scaled to zero starts when the next request wakes one.
5. **Deploys the web app** with its secrets (only those that exist: a provider without a
   secret just hides its button), `BETTER_AUTH_URL` set explicitly (behind Cloud Run's
   proxy, a wrong base URL breaks OAuth), the API's URL (also as `API_PUBLIC_URL`) and
   `AUTH_IP_HEADERS=x-forwarded-for`, without which the web app refuses to start on its
   https URL. `SITE_GITHUB_URL` and `SITE_CONTACT` from `config.sh` are passed when set;
   set `SITE_GITHUB_URL` once the repository is public, or the GitHub links stay hidden.
6. **Smoke test:** `GET /healthz` on the API and `/login` on the web app must answer.

Each `gcloud run deploy` creates a new **revision** and moves traffic to it only once it
starts healthily. A broken image never takes traffic.

### Rolling back a bad release

```bash
gcloud run revisions list --service tracebase-web --region <REGION>
gcloud run services update-traffic tracebase-web --region <REGION> --to-revisions <previous>=100
```

Same for `tracebase-api`. Database migrations don't roll back automatically: write
migrations that the previous version can live with (add columns, don't rename in place).

### Costs (rough, us-central1)

| Piece | Idle | Notes |
| --- | --- | --- |
| Cloud SQL `db-f1-micro` | ~$9–10/month | Always on. The main cost. Stop it when not demoing: `gcloud sql instances patch tracebase-db --activation-policy NEVER` (and `ALWAYS` to start) |
| Cloud Run | ~$0 | Scales to zero. Free tier covers a demo's traffic |
| Artifact Registry | cents | Delete old images now and then |
| Cloud Build | ~$0 | 120 free build-minutes/day |
| Model calls | $0 | Users' own keys pay (BYOK). Fake models are free. Only with `ENABLE_VERTEX=true` does this project pay for Vertex AI turns, capped daily by `DEMO_DAILY_BUDGET_USD` |

## CI (GitHub Actions)

`.github/workflows/ci.yml` runs on every push and pull request:

- **API:** ruff (lint + format check), pyright (types, `app/`), pytest against a real
  Postgres service container.
- **Web:** eslint, TypeScript, unit tests, a production `next build`.
- **Images:** both Dockerfiles build.
- **Shared auth:** `scripts/check-shared-auth.sh` checks the sign-in files shared with Conduit.
- **Docs:** `scripts/docs-lint.sh` runs the fenced shell blocks marked `# ci-check`.

`.github/workflows/joint.yml` (scheduled and manual) checks out Conduit too, starts both
stacks with `deploy/joint/up.sh`, seeds a Conduit agent, mints an admin token and runs
`tests/test_conduit_live.py`. It reads `vars.CONDUIT_REPOSITORY` (default
`samanx10/conduit`) and, for a private Conduit repo, `secrets.CONDUIT_CHECKOUT_TOKEN`.

CI doesn't deploy. Deploying stays a deliberate step you run (see "Next" below).

## Troubleshooting

| Symptom | Cause and fix |
| --- | --- |
| `redirect_uri_mismatch` on Google sign-in | The callback URL in the Google console doesn't match `<WEB_URL>/api/auth/callback/google` exactly (scheme, host, path) |
| Web app loads but every app page says the API isn't reachable | API not deployed yet or crashed: `gcloud run services logs read tracebase-api --region <REGION>` |
| API returns 401 for every call | `AUTH_ISSUER`/`AUTH_JWKS_URL` don't match the web URL (custom domain set later? set `WEB_URL_OVERRIDE` and redeploy both) |
| Runs stay `queued` | No instance is up to run the worker (scaled to zero: the next request wakes one), the API was deployed without `--no-cpu-throttling`, or `WORKER_ENABLED=false` is set. Check `SELECT status, attempts, last_error FROM jobs` |
| A run failed with `retries_exhausted` | Its worker died mid-run on every attempt (3 by default), e.g. the instance ran out of memory. Check the API logs around the run's start time |
| `PERMISSION_DENIED` reading a secret | The secret was added after setup: re-run `setup.sh` (it grants access) |
| Sign-up fails in production | Resend not configured: add `RESEND_API_KEY` (setup.sh) and `EMAIL_FROM` (config.sh), redeploy |

## Next (not done yet)

- Deploy from CI on merge to `main` with Workload Identity Federation (no long-lived keys).
- Custom domain via a Cloud Run domain mapping or a load balancer.
