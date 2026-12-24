"""`lookup_user`: read one account from the demo staff directory.

Offline, like the runbooks: a handful of made-up people at acme.test, no account service.
It only reads, so it is low risk: safe to repeat on resume and to run live in an eval.
"""

from pydantic import BaseModel, ConfigDict, Field

DIRECTORY: dict[str, dict[str, object]] = {
    "pat@acme.test": {
        "name": "Pat Lee",
        "department": "Finance",
        "status": "active",
        "mfa_enrolled": True,
    },
    "sam@acme.test": {
        "name": "Sam Ortiz",
        "department": "Sales",
        "status": "locked",
        "mfa_enrolled": True,
    },
    "ravi@acme.test": {
        "name": "Ravi Nair",
        "department": "Engineering",
        "status": "active",
        "mfa_enrolled": False,
    },
    "mina@acme.test": {
        "name": "Mina Park",
        "department": "People",
        "status": "suspended",
        "mfa_enrolled": True,
    },
}


class LookupUserArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user: str = Field(
        pattern=r"^[a-zA-Z0-9._-]{1,64}@acme\.test$",
        description="The account's email address at acme.test",
    )


def lookup_user(args: LookupUserArgs) -> dict[str, object]:
    user = args.user.lower()
    account = DIRECTORY.get(user)
    if account is None:
        return {"user": user, "found": False}
    return {"user": user, "found": True, **account}
