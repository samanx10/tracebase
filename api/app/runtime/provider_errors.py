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
    ModelQuotaExceeded,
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


# A 429 that means "out of credit", not "slow down" (OpenAI, Groq, OpenRouter, Gemini).
_OUT_OF_QUOTA = re.compile(
    r"insufficient[_ ]quota|exceeded your current quota|billing|credit balance"
    r"|RESOURCE_EXHAUSTED.*quota",
    re.IGNORECASE,
)
# Longest Retry-After honoured; anything larger is treated as this.
MAX_RETRY_AFTER = 3600.0


def retry_after(headers: object) -> float | None:
    """Seconds from a Retry-After (or retry-after-ms) header, when present and sane."""
    get = getattr(headers, "get", None)
    if get is None:
        return None
    ms = get("retry-after-ms")
    try:
        if ms is not None:
            return min(max(float(ms) / 1000, 0.0), MAX_RETRY_AFTER)
        value = get("retry-after")
        if value is not None:
            return min(max(float(value), 0.0), MAX_RETRY_AFTER)
    except (TypeError, ValueError):
        # An HTTP date instead of seconds: rare from model APIs; use our own backoff.
        return None
    return None


def from_status(
    label: str,
    status: int,
    detail: str,
    *secrets: str | None,
    retry_after: float | None = None,
) -> ModelError:
    clean = redact(" ".join(detail.split()), *secrets)[:240]
    suffix = f": {clean}" if clean else ""
    known = {"status": status or None, "retry_after": retry_after}
    if status in (401, 403):
        return ModelAuthError(
            f"{label} rejected the API key ({status}). Check or replace the key in Settings.",
            **known,
        )
    if status == 402 or (status == 429 and _OUT_OF_QUOTA.search(detail)):
        return ModelQuotaExceeded(
            f"{label} refused: the account is out of credit or quota ({status}){suffix}",
            **known,
        )
    if status == 429:
        return ModelRateLimited(f"{label} refused: rate limit ({status}){suffix}", **known)
    if status == 404:
        return ModelNotFound(
            f"{label} doesn't serve this model for this key (404){suffix}", **known
        )
    if status in (400, 413, 422):
        return ModelBadRequest(f"{label} rejected the request ({status}){suffix}", **known)
    return ModelError(f"{label} call failed ({status}){suffix}", **known)
