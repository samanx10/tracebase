from decimal import Decimal
from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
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


@lru_cache
def get_settings() -> Settings:
    return Settings()
