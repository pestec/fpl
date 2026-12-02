"""Polite read-only HTTP client: throttled, retrying, GET only. See docs/contracts/bronze.md."""

from __future__ import annotations

import random
import time
from collections.abc import Callable
from email.utils import parsedate_to_datetime

import httpx

from fpl_intel.paths import load_source_settings

REQUIRED_KEYS = (
    "base_url",
    "user_agent",
    "max_requests_per_second",
    "timeout_seconds",
    "max_retries",
    "backoff_base_seconds",
)
MAX_JITTER_SECONDS = 0.25


class FetchError(RuntimeError):
    """A URL could not be fetched after all attempts."""

    def __init__(self, url: str, attempts: int, reason: str) -> None:
        super().__init__(f"{url}: {reason} after {attempts} attempt(s)")
        self.url = url
        self.attempts = attempts
        self.reason = reason


def _retry_after_seconds(
    response: httpx.Response, wall_clock: Callable[[], float] = time.time
) -> float | None:
    value = response.headers.get("Retry-After")
    if value is None:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:  # HTTP-date form
        when = parsedate_to_datetime(value)
        return max(0.0, when.timestamp() - wall_clock())
    except (TypeError, ValueError):
        return None


class ThrottledClient:
    """GET-only client. Min interval between request starts, retries with exponential back-off.

    `get` returns the response for any non-retryable status (including 404); callers check the
    status. Retryable outcomes (429, 5xx, timeouts, connection errors) are retried and raise
    `FetchError` once `max_retries` attempts in total have been made.
    """

    def __init__(
        self,
        settings: dict | None = None,
        *,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        rng: random.Random | None = None,
        wall_clock: Callable[[], float] = time.time,
    ) -> None:
        s = settings if settings is not None else load_source_settings("fpl")
        missing = [k for k in REQUIRED_KEYS if k not in s]
        if missing:
            raise KeyError(f"source settings missing keys: {missing}")
        self.settings = s
        self.base_url: str = s["base_url"].rstrip("/")
        self.user_agent: str = s["user_agent"]
        self.min_interval = 1.0 / float(s["max_requests_per_second"])
        self.timeout = float(s["timeout_seconds"])
        self.max_attempts = int(s["max_retries"])
        self.backoff_base = float(s["backoff_base_seconds"])
        self._sleep = sleep
        self._clock = clock
        self._rng = rng or random.Random()
        self._wall_clock = wall_clock
        self._last_start: float | None = None
        self._client = httpx.Client(
            transport=transport,
            headers={"User-Agent": self.user_agent},
            timeout=self.timeout,
            follow_redirects=False,
        )

    def url(self, path: str) -> str:
        """Absolute URL for a path below the API base (`bootstrap-static/`)."""
        return f"{self.base_url}/{path.lstrip('/')}"

    def _throttle(self) -> None:
        if self._last_start is not None:
            wait = self._last_start + self.min_interval - self._clock()
            if wait > 0:
                self._sleep(wait)
        self._last_start = self._clock()

    def get(self, url: str) -> httpx.Response:
        if not url.startswith(("http://", "https://")):
            url = self.url(url)
        reason = "no attempt made"
        for attempt in range(self.max_attempts):
            self._throttle()
            retry_after: float | None = None
            try:
                response = self._client.get(url, timeout=self.timeout)
            except (httpx.TimeoutException, httpx.NetworkError) as exc:
                reason = f"{type(exc).__name__}: {exc}"
            else:
                status = response.status_code
                if status != 429 and status < 500:
                    return response
                reason = f"HTTP {status}"
                retry_after = _retry_after_seconds(response, self._wall_clock)
            if attempt < self.max_attempts - 1:
                backoff = self.backoff_base * 2**attempt + self._rng.uniform(0, MAX_JITTER_SECONDS)
                self._sleep(max(backoff, retry_after) if retry_after is not None else backoff)
        raise FetchError(url, self.max_attempts, reason)

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> ThrottledClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
