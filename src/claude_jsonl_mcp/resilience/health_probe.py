# [TEMPLATE:FILE id=01KR6N6ESN477SQ1B2X7K609GE]
"""Background health probe for active endpoints.

Periodically probes endpoints that have been used by real requests,
updating their health status and latency in the EndpointRotator.

Only endpoints with total_requests > 0 are probed -- this ensures
we never waste resources probing services the user hasn't queried.
This is the demand-driven principle: the system only monitors what
it actually uses.

The probe sends lightweight requests:
- HTTP endpoints: HEAD request
- JSON-RPC endpoints: eth_chainId call (detected by URL heuristic)

Adopters can override ``_probe_endpoint()`` for custom probe logic.

Values: APP_NAME, PACKAGE_NAME, DEFAULT_PORT (and the rest of the canonical set) come from the adopter-owned template_values module.
"""

from __future__ import annotations

import asyncio
import time
from typing import Optional

import httpx
from loguru import logger

from .endpoint_rotator import EndpointRotator


class HealthProbe:
    """Background task that probes active endpoints on a schedule.

    Register EndpointRotators via ``register()``, then ``start()`` to
    begin the background probe loop. The probe only checks endpoints
    that have handled at least one real request.

    Args:
        probe_interval: Seconds between probe cycles (default 300 = 5 min).
        probe_timeout: HTTP timeout per probe request (default 5s).

    Usage::

        probe = HealthProbe(probe_interval=300)
        probe.register(my_rotator)
        await probe.start()
        # ... server runs ...
        await probe.stop()
    """

    def __init__(
        self,
        probe_interval: float = 300.0,
        probe_timeout: float = 5.0,
    ) -> None:
        self._interval = probe_interval
        self._timeout = probe_timeout
        self._rotators: list[EndpointRotator] = []
        self._task: Optional[asyncio.Task] = None

    def register(self, rotator: EndpointRotator) -> None:
        """Register a rotator for background probing.

        Duplicate registrations are ignored.
        """
        if rotator not in self._rotators:
            self._rotators.append(rotator)

    async def start(self) -> None:
        """Start the background probe loop."""
        if self._task is not None:
            return
        self._task = asyncio.create_task(self._probe_loop(), name="health-probe")
        logger.info("HealthProbe started (interval={}s)", int(self._interval))

    async def stop(self) -> None:
        """Stop the background probe loop."""
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
            logger.info("HealthProbe stopped")

    async def _probe_loop(self) -> None:
        """Main probe loop. Runs until cancelled."""
        try:
            while True:
                await asyncio.sleep(self._interval)
                await self._probe_all()
        except asyncio.CancelledError:
            pass

    async def _probe_all(self) -> None:
        """Probe all registered rotators' active endpoints."""
        probed = 0
        for rotator in self._rotators:
            for ep in rotator.endpoints.values():
                if ep.total_requests > 0:  # Only probe if ever used
                    await self._probe_endpoint(rotator, ep.url)
                    probed += 1
        if probed > 0:
            logger.debug("HealthProbe: probed {} active endpoints", probed)

    async def _probe_endpoint(self, rotator: EndpointRotator, url: str) -> None:
        """Probe a single endpoint and update its health/latency.

        Override this method for custom probe logic (e.g., specific
        health check paths, authentication headers).
        """
        t0 = time.monotonic()
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                if self._is_jsonrpc_endpoint(url):
                    response = await client.post(
                        url,
                        json={"jsonrpc": "2.0", "id": 1, "method": "net_version", "params": []},
                        headers={"Content-Type": "application/json"},
                    )
                else:
                    response = await client.head(url, follow_redirects=True)

                latency_ms = (time.monotonic() - t0) * 1000

                if response.status_code < 500:
                    rotator.record_success(url, latency_ms)
                else:
                    rotator.record_failure(url)

        except Exception:
            rotator.record_failure(url)

    @staticmethod
    def _is_jsonrpc_endpoint(url: str) -> bool:
        """Heuristic to detect JSON-RPC endpoints vs HTTP APIs.

        Override for domain-specific detection logic.
        """
        lower = url.lower()
        rpc_patterns = ["/rpc", "llamarpc", "ankr.com", "drpc.org", "publicnode", "infura.io", "alchemy.com"]
        if any(p in lower for p in rpc_patterns):
            return True
        api_patterns = ["/api/", "blockscout", "etherscan", "sourcify"]
        if any(p in lower for p in api_patterns):
            return False
        return False
