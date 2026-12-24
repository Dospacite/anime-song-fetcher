"""HTTP requests with retries and rate limits, using only the standard library."""

from __future__ import annotations

import gzip
from http.client import HTTPException
import json
import random
import time
from typing import Any, Callable, Mapping, TypeVar
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import zlib


USER_AGENT = "anime-song-fetcher (+https://github.com/Dospacite/anime-song-fetcher)"

# 520 to 524 are Cloudflare's codes for an origin server that is down or slow.
RETRYABLE = {408, 425, 429, 500, 502, 503, 504, 520, 521, 522, 523, 524}

# A server can ask for a wait of hours. The weekly run shouldn't hang that long.
MAX_DELAY = 120.0

T = TypeVar("T")


class RequestError(RuntimeError):
    """A request that failed for good."""


class RateLimiter:
    """Keeps a minimum time between requests to one service."""

    def __init__(self, interval: float) -> None:
        self.interval = interval
        self._last: float | None = None

    def wait(self) -> None:
        if self._last is not None:
            remaining = self.interval - (time.monotonic() - self._last)
            if remaining > 0:
                time.sleep(remaining)
        self._last = time.monotonic()


class HttpClient:
    def __init__(self, timeout: float = 90.0, attempts: int = 5) -> None:
        self.timeout = timeout
        self.attempts = attempts

    def get(
        self,
        url: str,
        parse: Callable[[bytes], T] = json.loads,
        *,
        limiter: RateLimiter | None = None,
    ) -> T:
        return self._request(Request(url), parse, limiter)

    def post(
        self,
        url: str,
        payload: Mapping[str, Any],
        parse: Callable[[bytes], T] = json.loads,
        *,
        limiter: RateLimiter | None = None,
    ) -> T:
        request = Request(
            url,
            data=json.dumps(payload, separators=(",", ":")).encode(),
            headers={"Content-Type": "application/json"},
        )
        return self._request(request, parse, limiter)

    def _request(
        self,
        request: Request,
        parse: Callable[[bytes], T],
        limiter: RateLimiter | None,
    ) -> T:
        """Send [request] until [parse] accepts the response.

        Parsing is part of the attempt. An overloaded service can answer with an
        error page and still report success, and [parse] raises ValueError then.
        """
        request.add_header("User-Agent", USER_AGENT)
        request.add_header("Accept-Encoding", "gzip")
        name = f"{request.get_method()} {request.full_url[:200]}"
        problem = ""
        for attempt in range(self.attempts):
            if limiter is not None:
                limiter.wait()
            delay = 2.0**attempt
            try:
                with urlopen(request, timeout=self.timeout) as response:
                    body = response.read()
                    if response.headers.get("Content-Encoding") == "gzip":
                        body = gzip.decompress(body)
                return parse(body)
            except HTTPError as error:
                with error:
                    problem = f"HTTP {error.code}"
                    if error.code not in RETRYABLE:
                        detail = error.read(300).decode("utf-8", errors="replace")
                        raise RequestError(f"{name}: {problem}: {detail}") from error
                    delay = _retry_after(error.headers.get("Retry-After"), delay)
            except (OSError, EOFError, HTTPException, ValueError, zlib.error) as error:
                # Covers timeouts, dropped connections and unreadable responses.
                problem = f"{type(error).__name__}: {error}"
            if attempt + 1 < self.attempts:
                time.sleep(delay + random.uniform(0.0, 0.25))
        raise RequestError(f"{name}: failed {self.attempts} times: {problem}")


def _retry_after(value: str | None, fallback: float) -> float:
    try:
        return min(max(float(value or fallback), 0.0), MAX_DELAY)
    except ValueError:
        # The header can also be a date.
        return fallback
