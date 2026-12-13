"""Offline approval exercise. No account service or credentials are involved."""

from pydantic import BaseModel, ConfigDict, Field


class ResetArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user: str = Field(pattern=r"^[a-zA-Z0-9._-]{1,64}@acme\.test$")


def simulate_reset(args: ResetArgs) -> dict[str, object]:
    return {"user": args.user, "simulated": True, "status": "reset_requested"}
