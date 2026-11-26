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

Runs use `fake-triage` by default: a deterministic offline model that searches the runbooks and returns a valid `TriageResult`. No network, no cost, same trace every time. To run on Gemini, set in `api/.env`:

```
GOOGLE_CLOUD_PROJECT=<your project>
SAMPLE_AGENT_MODEL=<a Gemini model id, e.g. gemini-2.5-flash>
```

then `gcloud auth application-default login`, and add the model's prices to `app/runtime/prices.toml`. Until you do, its runs show cost "unknown" rather than $0.

Runs execute in-process after the request returns (Day 2 stub, not durable). Day 4 moves them to the Postgres job queue.

## Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| Sign-in returns `INVALID_ORIGIN` | `BETTER_AUTH_URL` doesn't match the origin the app is served from (port included) | Set it to the exact URL in the browser bar, restart `pnpm dev` |
| Google shows `redirect_uri_mismatch` | The OAuth client's redirect URI differs from `<BETTER_AUTH_URL>/api/auth/callback/google` | Add the exact URI in the Google Cloud console |
| Sign-up fails in production with "Email is not configured" | `RESEND_API_KEY` or `EMAIL_FROM` missing. This is deliberate: dropping confirmation links silently would lock every new user out | Set both; `EMAIL_FROM` must use a domain verified in Resend |
| A page shows "Something went wrong", console says `ECONNREFUSED 127.0.0.1:15432` | The Postgres container stopped (it happens when Docker's VM is shut down under memory pressure) | `docker compose up -d --wait`. Data lives in a volume, nothing is lost |
| Every page 500s, `pnpm dev` prints a Turbopack `FATAL` with `exit code 0xc0000142` | Windows couldn't start Turbopack's helper process, usually when the machine is short on memory or process resources. Not a code error | Stop the dev server, free memory, start it again. If it persists, delete `web/.next` (build cache only) and restart |
| API won't start on Windows: `PoolTimeout`, log says psycopg can't use `ProactorEventLoop` | uvicorn picks the Proactor event loop on Windows, which psycopg's async mode can't use | Start with `uv run python -m app.serve` (pins the selector loop), not `uvicorn` directly |
| Dev servers started from Claude Code stop by themselves | Claude Code stops idle background shells when the system is critically low on memory | Restart them; run long-lived servers in your own terminal instead |

## Checks

```bash
cd web && pnpm lint && npx tsc --noEmit && pnpm test && pnpm build
cd api && uv run ruff check . && uv run pytest
```
