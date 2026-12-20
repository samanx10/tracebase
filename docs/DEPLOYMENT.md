# Deploying Tracebase

What you run, why you run it, and what happens when you do. Read it top to bottom the
first time; after that, a release is one command (`bash deploy/gcp/deploy.sh`).

## The shape of it

```
 browser ──► tracebase-web (Cloud Run, Next.js) ──JWT──► tracebase-api (Cloud Run, FastAPI)
                    │                                          │            │
                    └──────── Cloud SQL (Postgres 17) ◄────────┘            └──► Vertex AI (Gemini)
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

## Accounts you need (one-time)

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

## Step 1. Sign in with gcloud

```bash
gcloud auth login                         # you, for running gcloud commands
gcloud auth application-default login     # credentials the Cloud SQL proxy uses
```

**What happens:** a browser window asks you to allow the Google Cloud SDK. Tokens land in
your user profile, never in the repo.

## Step 2. Edit `deploy/gcp/config.sh`

Set `PROJECT_ID` (the id, e.g. `tracebase-482913`, not the display name) and `REGION`.
Pick one region close to your users and keep it: Cloud Run, Cloud SQL and the registry
should sit together. `BUDGET_USD` is the alert threshold.

## Step 3. One-time setup: `bash deploy/gcp/setup.sh`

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
6. **Creates the Better Auth signing secret** (random 32 bytes).
7. **Asks for the optional secrets**: Google and GitHub client id and secret, and the Resend API
   key. Input is hidden; press Enter to skip any. Re-run later to add them.
8. **Creates two service accounts** and grants only what each needs:
   - `tracebase-api`: connect to Cloud SQL, call Vertex AI, read its database secret.
   - `tracebase-web`: connect to Cloud SQL, read its own secrets.
   Neither can read the other's secrets or touch anything else in the project.
9. **Creates a budget alert** at `$BUDGET_USD`/month, emailing billing admins at 50%, 90%
   and 100%. A budget **alerts, it doesn't stop spending.**

## Step 4. Auth tables: `bash deploy/gcp/auth-migrate.sh`

Better Auth's tables (users, sessions, accounts, signing keys) are created by its own CLI
from the web app's config. The script starts the **Cloud SQL Auth Proxy** (an encrypted
tunnel using your gcloud login), runs `pnpm auth:migrate` through it, and stops the proxy.
Run it again only when the auth config adds fields.

## Step 5. Deploy: `bash deploy/gcp/deploy.sh`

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
   and the web app's URL (to verify JWTs and allow CORS).
   It runs with **`--no-cpu-throttling`**. The job-queue worker runs inside the API
   process and works between requests; Cloud Run normally throttles CPU outside a
   request, so without the flag queued runs would stall. It costs a little more per
   active instance, and saves running a separate always-on worker service. Runs are
   durable either way: if an instance dies mid-run, its lease expires and the next
   instance resumes the run from its checkpoint (ADR-002). A run queued while every
   instance is scaled to zero starts when the next request wakes one.
5. **Deploys the web app** with its secrets (only those that exist: a provider without a
   secret just hides its button), `BETTER_AUTH_URL` set explicitly (behind Cloud Run's
   proxy, a wrong base URL breaks OAuth) and the API's URL.
6. **Smoke test:** `GET /healthz` on the API and `/login` on the web app must answer.

Each `gcloud run deploy` creates a new **revision** and moves traffic to it only once it
starts healthily. A broken image never takes traffic.

## Rolling back a bad release

```bash
gcloud run revisions list --service tracebase-web --region <REGION>
gcloud run services update-traffic tracebase-web --region <REGION> --to-revisions <previous>=100
```

Same for `tracebase-api`. Database migrations don't roll back automatically: write
migrations that the previous version can live with (add columns, don't rename in place).

## Costs (rough, us-central1)

| Piece | Idle | Notes |
| --- | --- | --- |
| Cloud SQL `db-f1-micro` | ~$9–10/month | Always on. The main cost. Stop it when not demoing: `gcloud sql instances patch tracebase-db --activation-policy NEVER` (and `ALWAYS` to start) |
| Cloud Run | ~$0 | Scales to zero. Free tier covers a demo's traffic |
| Artifact Registry | cents | Delete old images now and then |
| Cloud Build | ~$0 | 120 free build-minutes/day |
| Vertex AI | per token | Any configured paid model can incur charges. All paid turns share DEMO_DAILY_BUDGET_USD, including signed-in users. The default fake-triage model is free |

## CI (GitHub Actions)

`.github/workflows/ci.yml` runs on every push and pull request:

- **API:** ruff (lint + format check), pyright (types, `app/`), pytest against a real
  Postgres service container.
- **Web:** eslint, TypeScript, unit tests, a production `next build`.
- **Images:** both Dockerfiles build.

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
