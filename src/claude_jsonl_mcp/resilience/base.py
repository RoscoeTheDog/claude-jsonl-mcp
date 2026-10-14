# [TEMPLATE:FILE id=01KR6N6ESH1QE1SZH8CAYG3V67]
"""Base upstream client with composable resilience stack.

Provides the base class for all external API clients with:
- Async HTTP client (httpx) with connection pooling
- Configurable retry with exponential backoff (tenacity)
- Optional rate limiting (token bucket via aiolimiter)
- Optional circuit breaker (via pybreaker)
- Raw httpx.Response returns (callers handle parsing)
- Standard error types with source attribution

Resilience features are composable constructor options -- pass config
objects to enable them, or omit for a simple retrying HTTP client.

Returns raw httpx.Response objects so callers can inspect status codes,
headers, and parse the body as needed (JSON, text, binary).
"""

from __future__ import annotations

from abc import ABC
from typing import Any, Callable, List, Optional

import httpx
from loguru import logger
from tenacity import (
    RetryCallState,
    retry,
    retry_base,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
)


# ---------------------------------------------------------------------------
# Retry helpers
# ---------------------------------------------------------------------------

def _create_before_sleep_loguru(source_name: str) -> Callable[[RetryCallState], None]:
    """Create a tenacity before_sleep callback using loguru."""
    def callback(retry_state: RetryCallState) -> None:
        exc = retry_state.outcome.exception() if retry_state.outcome else None
        wait = retry_state.next_action.sleep if retry_state.next_action else 0
        logger.warning(
            "[{}] Retry attempt {} failed ({}), retrying in {:.2f}s",
            source_name, retry_state.attempt_number,
            type(exc).__name__ if exc else "unknown", wait,
        )
    return callback


class retry_if_status_code(retry_base):
    """Tenacity retry predicate for HTTP status codes."""

    def __init__(self, retryable_codes: Optional[List[int]] = None) -> None:
        if retryable_codes is None:
            retryable_codes = [429, 502, 503, 504]
        self.retryable_codes = retryable_codes

    def __call__(self, retry_state: RetryCallState) -> bool:
        if retry_state.outcome is None:
            return False
        exc = retry_state.outcome.exception()
        if isinstance(exc, httpx.HTTPStatusError):
            return exc.response.status_code in self.retryable_codes
        return False


# ---------------------------------------------------------------------------
# Error types
# ---------------------------------------------------------------------------

class UpstreamError(Exception):
    """Base exception for upstream API failures."""

    def __init__(
        self,
        message: str,
        source: str,
        status_code: Optional[int] = None,
        response_body: Optional[str] = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.source = source
        self.status_code = status_code
        self.response_body = response_body

    def __str__(self) -> str:
        parts = [f"[{self.source}] {self.message}"]
        if self.status_code:
            parts.append(f"(HTTP {self.status_code})")
        return " ".join(parts)


class CircuitBreakerOpenError(UpstreamError):
    """Raised when circuit breaker is open and request is rejected."""

    def __init__(self, source: str) -> None:
        super().__init__(
            message="Circuit breaker is open",
            source=source,
        )


# ---------------------------------------------------------------------------
# Rate limiter (composable, optional)
# ---------------------------------------------------------------------------

class RateLimiter:
    """Token bucket rate limiter via aiolimiter.

    Pass to BaseUpstreamClient constructor to enable rate limiting.
    """

    def __init__(self, requests_per_second: float, burst: int = 1) -> None:
        from aiolimiter import AsyncLimiter
        self._limiter = AsyncLimiter(max_rate=requests_per_second, time_period=1.0)
        self._enabled = True

    async def acquire(self) -> None:
        """Block until a token is available."""
        async with self._limiter:
            pass

    @classmethod
    def from_config(cls, config) -> Optional["RateLimiter"]:
        """Create from a RateLimitConfig, or None if disabled."""
        if not getattr(config, "enabled", True):
            return None
        return cls(
            requests_per_second=config.requests_per_second,
            burst=getattr(config, "burst", 1),
        )


# ---------------------------------------------------------------------------
# Circuit breaker (composable, optional)
# ---------------------------------------------------------------------------

class ComposableCircuitBreaker:
    """Circuit breaker via pybreaker.

    Wraps pybreaker's CircuitBreaker to provide:
    - Sync can_execute() check for fail-fast decisions
    - Async call_async() for protected execution
    - record_success()/record_failure() for manual state tracking
    - from_config() factory for settings-driven construction
    - get_state_info() for observability
    - Event listener support via pybreaker.CircuitBreakerListener
    - Pluggable state storage (memory default, Redis available)

    Pass to BaseUpstreamClient constructor to enable circuit breaking.
    """

    def __init__(
        self,
        failure_threshold: int = 5,
        recovery_timeout: float = 60.0,
        success_threshold: int = 1,
        name: str = "default",
        listeners: Optional[list] = None,
    ) -> None:
        import pybreaker
        self._breaker = pybreaker.CircuitBreaker(
            fail_max=failure_threshold,
            reset_timeout=recovery_timeout,
            success_threshold=success_threshold,
            name=name,
            listeners=listeners or [],
        )
        self.name = name
        self._failure_threshold = failure_threshold
        self._recovery_timeout = recovery_timeout

    @property
    def state(self) -> str:
        """Current state: 'closed', 'open', or 'half-open'.

        Note: pybreaker uses 'half-open' (hyphenated), not 'half_open'.
        """
        return self._breaker.current_state

    @property
    def is_open(self) -> bool:
        return self._breaker.current_state == "open"

    @property
    def failure_count(self) -> int:
        return self._breaker.fail_counter

    def can_execute(self) -> bool:
        """Check if the circuit allows execution (not open).

        If the circuit is open and the recovery timeout has elapsed,
        transitions to half-open (pybreaker only does this inside call/call_async,
        so we trigger it manually here for callers that check before calling).
        """
        state = self._breaker.current_state
        if state == "open":
            timeout = self._breaker._state_storage.opened_at
            if timeout:
                from datetime import datetime, timezone
                import calendar
                open_ts = calendar.timegm(timeout.utctimetuple())
                now_ts = calendar.timegm(datetime.now(tz=timezone.utc).utctimetuple())
                if (now_ts - open_ts) >= self._recovery_timeout:
                    self._breaker.half_open()
                    return True
            return False
        return True

    async def call_async(self, func: Callable, *args: Any, **kwargs: Any) -> Any:
        """Execute an async callable through the circuit breaker."""
        return await self._breaker.call_async(func, *args, **kwargs)

    async def record_success(self) -> None:
        """Record a successful call.

        - closed: resets failure counter
        - half-open: transitions to closed (probe succeeded)
        - open: no-op (wait for timeout to transition to half-open first)
        """
        if self._breaker.current_state == "half-open":
            self._breaker.close()
        self._breaker._state_storage.reset_counter()

    async def record_failure(self) -> None:
        """Record a failed call.

        - closed: increments counter, opens circuit if threshold reached
        - half-open: reopens circuit (probe failed)
        - open: no-op (already open)
        """
        if self._breaker.current_state == "half-open":
            self._breaker.open()
            return
        if self._breaker.current_state == "open":
            return
        self._breaker._state_storage.increment_counter()
        if self._breaker._state_storage.counter >= self._failure_threshold:
            self._breaker.open()

    def reset(self) -> None:
        """Reset the circuit breaker to closed state."""
        self._breaker.close()

    def get_state_info(self) -> dict:
        """Get state information for observability."""
        return {
            "name": self.name,
            "state": self._breaker.current_state,
            "failure_count": self._breaker.fail_counter,
            "enabled": True,
            "config": {
                "failure_threshold": self._failure_threshold,
                "recovery_timeout_seconds": self._recovery_timeout,
            },
        }

    @classmethod
    def from_config(cls, config, name: str = "default") -> Optional["ComposableCircuitBreaker"]:
        """Create from a CircuitBreakerConfig, or None if disabled."""
        if not getattr(config, "enabled", True):
            return None
        return cls(
            failure_threshold=config.failure_threshold,
            recovery_timeout=config.recovery_timeout_seconds,
            name=name,
        )


# ---------------------------------------------------------------------------
# Base client
# ---------------------------------------------------------------------------

class BaseUpstreamClient(ABC):
    """Base class for upstream API clients with composable resilience.

    Resilience features are optional constructor parameters:
    - rate_limiter: Token bucket rate limiting (pass RateLimiter instance)
    - circuit_breaker: Fault tolerance (pass ComposableCircuitBreaker instance)
    - retry_config: Tenacity retry (pass config object with max_retries etc.)

    Without any of these, it's a simple HTTP client with connection pooling.

    Example::

        # Simple client (no resilience)
        client = MyClient(source_name="api", base_url="https://api.example.com")

        # Full resilience stack
        client = MyClient(
            source_name="api",
            base_url="https://api.example.com",
            rate_limiter=RateLimiter.from_config(settings.rate_limiting.api),
            circuit_breaker=ComposableCircuitBreaker.from_config(settings.rate_limiting.circuit_breaker, name="api"),
            retry_config=settings.rate_limiting.backoff,
        )
    """

    def __init__(
        self,
        source_name: str,
        base_url: str,
        timeout: float = 30.0,
        rate_limiter: Optional[RateLimiter] = None,
        circuit_breaker: Optional[ComposableCircuitBreaker] = None,
        retry_config: Optional[Any] = None,
    ) -> None:
        self._source_name = source_name
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout
        self._client: Optional[httpx.AsyncClient] = None
        self._rate_limiter = rate_limiter
        self._circuit_breaker = circuit_breaker
        self._retry_config = retry_config

    @property
    def source_name(self) -> str:
        return self._source_name

    @property
    def base_url(self) -> str:
        return self._base_url

    @property
    def timeout(self) -> float:
        return self._timeout

    async def _get_client(self) -> httpx.AsyncClient:
        """Get or create the HTTP client."""
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                base_url=self._base_url,
                timeout=httpx.Timeout(self._timeout),
                follow_redirects=True,
            )
        return self._client

    async def close(self) -> None:
        """Close the HTTP client and release resources."""
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()
            self._client = None

    async def __aenter__(self) -> "BaseUpstreamClient":
        await self._get_client()
        return self

    async def __aexit__(self, *exc_info) -> None:
        await self.close()

    # =========================================================================
    # Request methods
    # =========================================================================

    async def _request(
        self,
        method: str,
        path: str,
        **kwargs: Any,
    ) -> httpx.Response:
        """Make an HTTP request through the resilience stack.

        Order: rate limit -> circuit breaker -> retry -> HTTP request.

        Returns raw httpx.Response. Callers inspect status codes and
        parse the body at the domain layer.

        Raises:
            UpstreamError: On network/timeout errors after retries.
            CircuitBreakerOpenError: If circuit breaker is open.
        """
        # 1. Rate limiting
        if self._rate_limiter is not None:
            await self._rate_limiter.acquire()

        # 2. Circuit breaker check
        if self._circuit_breaker is not None and not self._circuit_breaker.can_execute():
            raise CircuitBreakerOpenError(self._source_name)

        # 3. Execute request (with optional circuit breaker wrapping + retry)
        async def _do_request() -> httpx.Response:
            client = await self._get_client()
            logger.debug("[{}] {} {}", self._source_name, method, path)
            response = await client.request(method, path, **kwargs)
            # Raise on retryable status codes so tenacity can catch and retry
            if self._retry_config and response.status_code in getattr(
                self._retry_config, "retryable_status_codes", [429, 502, 503, 504]
            ):
                response.raise_for_status()
            # Raise domain errors for non-retryable error status codes
            self._raise_for_status(response)
            return response

        async def _cb_wrapped_request() -> httpx.Response:
            if self._circuit_breaker is not None:
                from pybreaker import CircuitBreakerError
                try:
                    return await self._circuit_breaker.call_async(_do_request)
                except CircuitBreakerError:
                    raise CircuitBreakerOpenError(self._source_name)
            return await _do_request()

        try:
            if self._retry_config and getattr(self._retry_config, "enabled", True):
                retryable = self._create_retry_decorator()(_cb_wrapped_request)
                return await retryable()
            return await _cb_wrapped_request()
        except httpx.TimeoutException as e:
            raise UpstreamError(
                message=f"Timeout after {self._timeout}s",
                source=self._source_name,
            ) from e
        except httpx.RequestError as e:
            raise UpstreamError(
                message=f"Request error: {e}",
                source=self._source_name,
            ) from e
        except httpx.HTTPStatusError as e:
            raise UpstreamError(
                message=f"HTTP {e.response.status_code}",
                source=self._source_name,
                status_code=e.response.status_code,
                response_body=e.response.text[:500] if e.response.text else None,
            ) from e

    def _create_retry_decorator(self) -> Callable:
        """Create tenacity retry decorator from self._retry_config."""
        cfg = self._retry_config
        initial_sec = getattr(cfg, "initial_delay_ms", 100) / 1000.0
        max_sec = getattr(cfg, "max_delay_ms", 30000) / 1000.0
        max_retries = getattr(cfg, "max_retries", 3)
        multiplier = getattr(cfg, "multiplier", 2.0)

        return retry(
            stop=stop_after_attempt(max_retries + 1),
            wait=wait_exponential_jitter(
                initial=initial_sec,
                max=max_sec,
                exp_base=multiplier,
            ),
            retry=(
                retry_if_exception_type((httpx.TimeoutException, httpx.RequestError))
                | retry_if_status_code(
                    getattr(cfg, "retryable_status_codes", [429, 502, 503, 504])
                )
            ),
            before_sleep=_create_before_sleep_loguru(self._source_name),
            reraise=True,
        )

    def _raise_for_status(self, response: httpx.Response) -> None:
        """Raise domain errors for common HTTP error status codes.

        Called automatically by _request() after receiving a response.
        Override in subclasses to customize error handling.

        Does nothing for 2xx/3xx responses.
        """
        code = response.status_code
        if code < 400:
            return

        # Import domain error types (avoids circular imports at module level)
        from ..clients.base import (
            AuthenticationError,
            ClientError,
            NotFoundError,
            RateLimitError,
        )

        if code == 404:
            raise NotFoundError(f"Resource not found: {response.request.url}")
        if code in (401, 403):
            raise AuthenticationError(f"Authentication failed: {code}")
        if code == 429:
            retry_after = response.headers.get("Retry-After")
            raise RateLimitError(
                "Rate limited",
                retry_after=float(retry_after) if retry_after else None,
            )
        if code < 500:
            raise ClientError(f"Client error: {code} {response.reason_phrase}")
        raise UpstreamError(
            message=f"Server error: {code}",
            source=self._source_name,
            status_code=code,
            response_body=response.text[:500] if response.text else None,
        )

    async def _get(self, path: str, **kwargs: Any) -> httpx.Response:
        """Convenience GET request."""
        return await self._request("GET", path, **kwargs)

    async def _post(self, path: str, **kwargs: Any) -> httpx.Response:
        """Convenience POST request."""
        return await self._request("POST", path, **kwargs)

    async def _put(self, path: str, **kwargs: Any) -> httpx.Response:
        """Convenience PUT request."""
        return await self._request("PUT", path, **kwargs)

    async def _delete(self, path: str, **kwargs: Any) -> httpx.Response:
        """Convenience DELETE request."""
        return await self._request("DELETE", path, **kwargs)

    # =========================================================================
    # Utility methods
    # =========================================================================

    @staticmethod
    def _normalize_address(address: str) -> str:
        """Normalize to lowercase with 0x prefix."""
        addr = address.lower()
        return addr if addr.startswith("0x") else f"0x{addr}"

    @staticmethod
    def _normalize_hex(hex_value: str) -> str:
        """Normalize hex to lowercase with 0x prefix."""
        val = hex_value.lower()
        return val if val.startswith("0x") else f"0x{val}"
