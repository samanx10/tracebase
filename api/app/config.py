from decimal import Decimal
from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Values must match the web app's Better Auth JWT plugin config."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_title: str = "Tracebase API"

    # Where the Next.js app publishes its public keys (Better Auth JWT plugin).
    auth_jwks_url: str = "http://localhost:3002/api/auth/jwks"
    # `iss` the web app stamps on tokens (its BETTER_AUTH_URL).
    auth_issuer: str = "http://localhost:3002"
    # `aud` the web app stamps on tokens meant for this API.
    auth_audience: str = "tracebase-api"
    # Claim carrying the workspace id. Tracebase calls it a project.
    workspace_claim: str = "project"
    # Allowed browser origins (the web app). Comma-separated.
    cors_origins: str = "http://localhost:3002"

    # Postgres for agents, runs and traces (local: docker compose, port 15432).
    database_url: str = "postgresql://tracebase:tracebase@127.0.0.1:15432/tracebase"

    # Model used by "Load sample agent". `fake:triage` runs offline and costs nothing.
    sample_agent_model: str = "fake:triage"
    # Vertex AI: an optional, server-side provider (the operator pays). Enabled only
    # when the project is set; the API needs no cloud credentials otherwise.
    google_cloud_project: str | None = None
    google_cloud_location: str = "global"
    # Which provider legacy `gemini-*` model names (versions saved before provider:model)
    # run on. auto: vertex when GOOGLE_CLOUD_PROJECT is set, else gemini (a user key).
    legacy_gemini_provider: Literal["auto", "gemini", "vertex"] = "auto"

    # BYOK: base64 of 32 random bytes (`openssl rand -base64 32`). Seals users' model
    # keys (AES-256-GCM). Unset: model keys are disabled and only fake (and vertex,
    # if configured) models run. Never reuse it across unrelated deployments.
    tracebase_secrets_key: SecretStr | None = None
    # Local development only: use a fixed, public key instead. Logged at startup.
    tracebase_insecure_dev_secrets: bool = False
    # OpenAI-compatible base URLs that resolve to loopback, private or link-local
    # addresses are refused (the server would call them). Allow for self-hosted
    # Ollama, vLLM or LM Studio on the same network.
    model_base_url_allow_private: bool = False
    # Lets a project connect to a Conduit on localhost or a private network (local
    # stacks, docker). Off by default, like model base URLs.
    conduit_url_allow_private: bool = False
    # --- W9 (Conduit link) ---
    # The web app's public origin, for the run links Conduit shows its approvers
    # ("Open run in Tracebase"). Unset: the web origin tokens are issued by (auth_issuer).
    tracebase_web_url: str | None = None
    # --- end W9 ---

    approval_ttl_seconds: int = Field(default=86400, gt=0, le=604800)
    demo_approval_ttl_seconds: int = Field(default=3600, gt=0, le=604800)
    model_call_timeout_seconds: float = Field(default=120.0, gt=0, le=3600)
    run_token_budget: int = Field(default=32768, gt=0, le=200000)
    # Shared daily reservation for server-funded calls only (Vertex AI). BYOK calls are
    # paid by the user's key and never touch it.
    demo_daily_budget_usd: Decimal = Field(default=Decimal("1.00"), ge=0)

    # Public demo: runs allowed per demo session (the plan's Day 1 cap).
    demo_run_limit: int = 5
    gate_tolerance: Decimal = Field(default=Decimal("0"), ge=0, le=1, decimal_places=4)
    # How much more a candidate's mean cost per run may be than live's: 0.15 = +15%.
    # An agent's release policy can set its own limit, or none.
    gate_max_cost_increase: Decimal = Field(default=Decimal("0.15"), ge=0, le=10, decimal_places=4)
    # Each case can run three times on each version.
    demo_eval_limit: int = 3

    # Job queue worker (app/worker.py). Embedded in the API process unless disabled;
    # `python -m app.worker` runs one on its own either way.
    worker_enabled: bool = True
    worker_concurrency: int = 4
    worker_poll_seconds: float = 1.0
    # A job whose worker stops heartbeating is resumed by another after this long.
    job_lease_seconds: int = 30
    # Cloud Run allows 10 s between SIGTERM and SIGKILL.
    worker_shutdown_grace_seconds: float = 6.0

    # ---- W7 runtime: run control, resilience and ops ------------------------------
    # Whole-job deadlines (per claim of the job) and the bound on one local tool call.
    run_deadline_seconds: float = Field(default=900, gt=0, le=86400)
    eval_deadline_seconds: float = Field(default=7200, gt=0, le=86400)
    tool_timeout_seconds: float = Field(default=30, gt=0, le=3600)
    # Provider failures (429, 5xx, timeouts) hand the job back this many times before
    # the run fails. Evals get more: one 429 at trial 140 shouldn't cost the verdict.
    run_max_retries: int = Field(default=3, ge=0, le=20)
    eval_max_retries: int = Field(default=10, ge=0, le=50)
    # Longest wait between provider retries, whatever Retry-After asks for.
    retry_max_delay_seconds: float = Field(default=300, gt=0, le=3600)
    # Fair claiming: a project with this many jobs running waits for one to finish.
    project_max_running: int = Field(default=2, ge=1, le=100)
    # Per project: queued + running jobs allowed, and a token bucket on creation.
    project_max_queued: int = Field(default=50, ge=1, le=10000)
    run_rate_per_minute: float = Field(default=60, gt=0)
    run_rate_burst: int = Field(default=20, ge=1)
    # Trials of one eval run at once (a project setting can lower or raise it).
    eval_concurrency: int = Field(default=4, ge=1, le=16)
    # Refuse to start while migrations are pending (1 = start anyway, /readyz says 503).
    allow_pending_migrations: bool = False
    # json (one object per line, for log collectors) or text (local development).
    log_level: str = "INFO"
    log_format: Literal["json", "text"] = "json"
    # The worker's own pool, so heartbeats never wait behind request traffic.
    worker_pool_timeout_seconds: float = Field(default=5, gt=0, le=60)
    worker_pool_max_lifetime_seconds: float = Field(default=1800, ge=60)
    # Live progress streams end after this long with `event: reauth`; browsers
    # reconnect through the web app, which checks the session again.
    sse_max_lifetime_seconds: float = Field(default=900, gt=0, le=86400)
    sse_max_streams_per_user: int = Field(default=10, ge=1, le=1000)
    # Webhooks: delivery timeout, attempts before an event is dropped, and whether
    # endpoints may resolve to private addresses (local receivers in development).
    webhook_timeout_seconds: float = Field(default=10, gt=0, le=60)
    webhook_max_attempts: int = Field(default=8, ge=1, le=20)
    webhook_url_allow_private: bool = False
    # Runs older than this many days are deleted, except those an eval or a case uses.
    # Unset keeps everything.
    run_retention_days: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _runtime_limits(self) -> "Settings":
        # A heartbeat waits up to the pool timeout for a connection. Three missed
        # heartbeats fit in a lease, so a busy pool can't cost a job its lease.
        if self.job_lease_seconds < 3 * self.worker_pool_timeout_seconds:
            raise ValueError(
                "JOB_LEASE_SECONDS must be at least 3 x WORKER_POOL_TIMEOUT_SECONDS"
                f" ({self.job_lease_seconds} < 3 x {self.worker_pool_timeout_seconds})"
            )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
