# [TEMPLATE:FILE id=01KR6N6ESKJQZVNAB5J17NMX55]
"""Endpoint rotation with health + latency tracking for multi-URL sources.

Provides automatic failover between multiple URLs for the same service,
sorted by health status then observed latency. Endpoints that fail
repeatedly are marked unhealthy and skipped until a cooldown expires.

MANDATORY: Every external HTTP endpoint MUST be wrapped in an
EndpointRotator, even single-URL sources. This provides uniform health
tracking, latency metrics, and zero-code extensibility when backup
URLs are added later. See ADR-026.

Latency is tracked via exponential moving average from real requests,
giving the most accurate picture of each endpoint's performance from
the current host.

Values: APP_NAME, PACKAGE_NAME, DEFAULT_PORT (and the rest of the canonical set) come from the adopter-owned template_values module.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Optional

from loguru import logger


@dataclass
class EndpointHealth:
    """Per-URL health and performance tracking.

    Attributes:
        url: The endpoint URL.
        healthy: Whether the endpoint is considered healthy.
        latency_ms: Rolling average latency (EMA, alpha=0.3).
        last_success: Monotonic timestamp of last success.
        last_failure: Monotonic timestamp of last failure.
        consecutive_failures: Failures since last success.
        total_requests: Lifetime request count.
        total_failures: Lifetime failure count.
    """
    url: str
    healthy: bool = True
    latency_ms: float = 0.0
    last_success: float = 0.0
    last_failure: float = 0.0
    consecutive_failures: int = 0
    total_requests: int = 0
    total_failures: int = 0


class EndpointRotator:
    """Latency-aware URL rotation with health tracking.

    URLs are sorted by health (healthy first) then by observed latency
    (lowest first). On failure, an endpoint is marked unhealthy after
    ``failure_threshold`` consecutive failures and skipped until a
    cooldown period expires.

    Usage (ADR-026 compliant)::

        # Even for a single URL, always use EndpointRotator
        rotator = EndpointRotator(["https://api.example.com"])

        url = rotator.get_best_url()
        t0 = time.monotonic()
        try:
            result = await fetch(url)
            latency = (time.monotonic() - t0) * 1000
            rotator.record_success(url, latency)
        except Exception:
            rotator.record_failure(url)
            url = rotator.get_best_url()  # tries next best

    Args:
        urls: List of endpoint URLs. Must have at least one.
        cooldown_seconds: How long to skip an unhealthy endpoint before
            allowing a recovery probe. Default 60s.
        failure_threshold: Consecutive failures before marking unhealthy.
            Default 3.
    """

    def __init__(
        self,
        urls: list[str],
        cooldown_seconds: float = 60.0,
        failure_threshold: int = 3,
    ) -> None:
        if not urls:
            raise ValueError("EndpointRotator requires at least one URL")
        self._endpoints: dict[str, EndpointHealth] = {
            url: EndpointHealth(url=url) for url in urls
        }
        self._cooldown = cooldown_seconds
        self._failure_threshold = failure_threshold

    @property
    def urls(self) -> list[str]:
        """All configured URLs (healthy and unhealthy)."""
        return list(self._endpoints.keys())

    @property
    def endpoints(self) -> dict[str, EndpointHealth]:
        """Direct access to endpoint health data (used by HealthProbe)."""
        return self._endpoints

    def get_best_url(self) -> Optional[str]:
        """Return the healthiest URL with lowest latency.

        Selection order:
        1. Healthy endpoints sorted by latency (lowest first)
        2. Recovering endpoints (cooldown expired) sorted by latency
        3. None if all are unhealthy within cooldown

        Returns:
            Best URL string, or None if all endpoints are unavailable.
        """
        now = time.monotonic()
        candidates = []

        for ep in self._endpoints.values():
            if ep.healthy:
                candidates.append((False, ep.latency_ms, ep))
            elif ep.last_failure and (now - ep.last_failure >= self._cooldown):
                # Cooldown expired -- eligible for recovery probe
                candidates.append((True, ep.latency_ms, ep))

        if not candidates:
            return None

        # Sort: healthy before recovering, then by latency ascending
        candidates.sort(key=lambda t: (t[0], t[1]))
        return candidates[0][2].url

    def record_success(self, url: str, latency_ms: float = 0.0) -> None:
        """Record a successful request with observed latency.

        Args:
            url: The endpoint URL.
            latency_ms: Observed round-trip latency in milliseconds.
                If 0, latency tracking is skipped (backward compat).
        """
        ep = self._endpoints.get(url)
        if not ep:
            return
        was_unhealthy = not ep.healthy
        ep.healthy = True
        ep.consecutive_failures = 0
        ep.last_success = time.monotonic()
        ep.total_requests += 1
        if latency_ms > 0:
            if ep.latency_ms == 0:
                ep.latency_ms = latency_ms
            else:
                # Exponential moving average (alpha=0.3)
                ep.latency_ms = ep.latency_ms * 0.7 + latency_ms * 0.3
        if was_unhealthy:
            logger.info("EndpointRotator: recovered: {} (latency={:.0f}ms)", url, ep.latency_ms)

    def record_failure(self, url: str) -> None:
        """Record a failed request. Marks unhealthy after threshold consecutive failures."""
        ep = self._endpoints.get(url)
        if not ep:
            return
        ep.consecutive_failures += 1
        ep.total_failures += 1
        ep.total_requests += 1
        ep.last_failure = time.monotonic()
        if ep.consecutive_failures >= self._failure_threshold and ep.healthy:
            ep.healthy = False
            logger.warning("EndpointRotator: marked unhealthy: {}", url)

    def add_urls(self, urls: list[str]) -> None:
        """Add new URLs discovered from a service registry. No-op for existing URLs."""
        for url in urls:
            if url not in self._endpoints:
                self._endpoints[url] = EndpointHealth(url=url)
                logger.debug("EndpointRotator: added new endpoint: {}", url)

    # Backward compatibility aliases
    def get_healthy_url(self) -> Optional[str]:
        """Alias for get_best_url()."""
        return self.get_best_url()

    def mark_success(self, url: str) -> None:
        """Alias for record_success(url, 0)."""
        self.record_success(url, 0.0)

    def mark_failed(self, url: str) -> None:
        """Alias for record_failure(url)."""
        self.record_failure(url)

    @property
    def all_degraded(self) -> bool:
        """True if every URL is currently unavailable."""
        return self.get_best_url() is None

    def get_status(self) -> dict[str, dict]:
        """Get health status for all URLs.

        Returns:
            Dict mapping URL to status dict with state, latency, request counts.
        """
        now = time.monotonic()
        status = {}
        for url, ep in self._endpoints.items():
            if ep.healthy:
                state = "healthy"
            elif ep.last_failure and (now - ep.last_failure >= self._cooldown):
                state = "recovering"
            else:
                state = "unhealthy"
            status[url] = {
                "state": state,
                "latency_ms": round(ep.latency_ms, 1),
                "total_requests": ep.total_requests,
                "total_failures": ep.total_failures,
                "consecutive_failures": ep.consecutive_failures,
            }
        return status
