"""Provider hiccups: hand the job back and try again later instead of failing.

A rate limit, a 5xx, a timeout or a dropped connection is usually gone a minute
later. Failing the run (or worse, the whole eval) for it makes people babysit their
providers. So the loop raises ProviderRetry, the worker puts the job back on the
queue with a backoff that honours the provider's Retry-After, and the next claim
resumes from the checkpoint: finished turns and tool calls are not repeated.

Terminal failures never come here: a rejected key, an unknown model, a bad request,
a missing key, the spend cap, an empty account (402 / insufficient_quota). Waiting
fixes none of them.

A paid call whose outcome is unknown (our deadline fired, or the connection dropped
mid-stream) isn't retried inside its run: its tokens may have been billed, and the
run's budget keeps the reservation. An eval retries such a trial with a fresh run.
"""

from app.config import get_settings

# Seconds between provider retries, by retry number; the last repeats.
BACKOFF = (5, 15, 30, 60, 120, 300)


class ProviderRetry(Exception):
    """Put the job back and run it again after `delay` seconds."""

    def __init__(self, code: str, message: str, retry_after: float | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.retry_after = retry_after

    def delay(self, retries: int) -> float:
        """The wait before the next attempt, `retries` retries having happened so far."""
        base = BACKOFF[min(retries, len(BACKOFF) - 1)]
        wanted = max(float(base), self.retry_after or 0.0)
        return min(wanted, get_settings().retry_max_delay_seconds)


def run_retry_allowed(retries: int, *, paid: bool, definitive: bool) -> bool:
    """Whether a standalone run hands its job back for this failure, or fails now."""
    if retries >= get_settings().run_max_retries:
        return False
    # A paid call that may have been billed keeps its reservation: no retry in-run.
    return definitive or not paid


def eval_retry_allowed(retries: int) -> bool:
    return retries < get_settings().eval_max_retries
