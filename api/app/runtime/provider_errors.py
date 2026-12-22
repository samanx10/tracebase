"""Turn provider failures into ModelError subclasses with safe, user-facing messages.

Messages end up on runs, spans and logs, so they are built from the HTTP status
and the provider's error text after redaction. Auth failures never include the
provider's text at all: OpenAI, for one, echoes part of the rejected key.
"""

import re

from app.runtime.model import (
    ModelAuthError,
    ModelBadRequest,
    ModelError,
    ModelNotFound,
    ModelRateLimited,
)

# Shapes of common API keys, plus any long opaque token. Request ids get caught too;
# that is an acceptable loss for never echoing a key.
_KEYLIKE = re.compile(
    r"(sk-[A-Za-z0-9_\-*.]{6,}|AIza[0-9A-Za-z_\-]{10,}|gsk_[A-Za-z0-9]{10,}"
    r"|(?:Bearer|x-api-key|api[_-]?key)[\s:=\"']+\S+|[A-Za-z0-9_\-]{32,})",
    re.IGNORECASE,
)


def redact(text: str, *secrets: str | None) -> str:
    for secret in secrets:
        if not secret:
            continue
        text = text.replace(secret, "[redacted]")
        # Masked echoes like "sk-abc***wxyz" keep a prefix and suffix of the key.
        if len(secret) >= 12:
            text = text.replace(secret[:8], "[redacted]").replace(secret[-4:], "[redacted]")
    return _KEYLIKE.sub("[redacted]", text)


def from_status(label: str, status: int, detail: str, *secrets: str | None) -> ModelError:
    clean = redact(" ".join(detail.split()), *secrets)[:240]
    suffix = f": {clean}" if clean else ""
    if status in (401, 403):
        return ModelAuthError(
            f"{label} rejected the API key ({status}). Check or replace the key in Settings."
        )
    if status in (402, 429):
        return ModelRateLimited(f"{label} refused: rate limit, quota or billing ({status}){suffix}")
    if status == 404:
        return ModelNotFound(f"{label} doesn't serve this model for this key (404){suffix}")
    if status in (400, 413, 422):
        return ModelBadRequest(f"{label} rejected the request ({status}){suffix}")
    return ModelError(f"{label} call failed ({status}){suffix}")
