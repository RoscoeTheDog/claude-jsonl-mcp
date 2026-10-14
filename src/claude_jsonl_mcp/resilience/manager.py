# [TEMPLATE:FILE id=01KR6N6ESP0C3PTMVVQQNGJ322]
"""Upstream manager skeleton for cascading fallback orchestration.

This skeleton provides the structure for orchestrating lookups across
multiple upstream sources with automatic fallback. Adopters fill in
their specific sources and define the fallback chain order.

The manager coordinates:
- Sequential fallback on failures (first success wins)
- Per-source health tracking
- CircuitBreaker integration (source-level fail-fast)
- EndpointRotator integration (URL-level failover)
- ServiceRegistry integration (dynamic endpoint discovery)
- HealthProbe integration (background monitoring)

Architecture::

    UpstreamManager
    |-- Source A (primary)     -> EndpointRotator([url1, url2])
    |-- Source B (secondary)   -> EndpointRotator([url3])
    |-- Source C (tertiary)    -> EndpointRotator([url4, url5, url6])
    |
    Fallback chain: A -> B -> C -> None (graceful degradation)

Values: APP_NAME, PACKAGE_NAME, DEFAULT_PORT (and the rest of the canonical set) come from the adopter-owned template_values module.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from loguru import logger

from .base import UpstreamError


class UpstreamManager:
    """Orchestrates upstream lookups with cascading fallback.

    Adopters customize this class by:
    1. Adding source clients in ``__init__()``
    2. Implementing lookup methods with the fallback chain
    3. Registering EndpointRotators with the HealthProbe

    Args:
        config: Adopter-defined config object with source settings.
        registry: Optional ServiceRegistry for dynamic endpoint discovery.
        health_probe: Optional HealthProbe for background monitoring.
    """

    def __init__(
        self,
        config=None,
        registry=None,
        health_probe=None,
    ) -> None:
        self._config = config
        self._registry = registry
        self._health_probe = health_probe

        # [TEMPLATE:BEGIN id=upstream_init v=1]
        # ADOPTER: initialize source clients here. Each client should be
        # assigned to self._<source_name>. Register rotators with the
        # health probe if provided. Example:
        #
        #   self._primary = PrimaryClient(config=config.primary)
        #   self._secondary = SecondaryClient(
        #       config=config.secondary, registry=registry
        #   )
        #   if health_probe:
        #       for rotator in self._secondary._rotators.values():
        #           health_probe.register(rotator)
        # [TEMPLATE:END id=upstream_init]

        # Per-source health tracking
        self._health_status: Dict[str, str] = {}

    async def close(self) -> None:
        """Close all upstream clients and release resources."""
        # [TEMPLATE:OPTIONAL id=upstream_close v=1]
        # ADOPTER: close each source client initialized in upstream_init.
        # Safe to leave as `pass` if clients do not need explicit closing.
        # Example:
        #   await self._primary.close()
        #   await self._secondary.close()
        pass
        # [TEMPLATE:END id=upstream_close]

    async def __aenter__(self) -> "UpstreamManager":
        return self

    async def __aexit__(self, *exc_info) -> None:
        await self.close()

    # =========================================================================
    # Fallback chain pattern (copy and customize)
    # =========================================================================

    async def _lookup_with_fallback(
        self,
        sources: list[tuple[str, Any]],
        lookup_fn_name: str,
        *args,
        **kwargs,
    ) -> Optional[Any]:
        """Generic cascading fallback across multiple sources.

        Tries each source in order. First successful result wins.
        Failures are logged and the next source is tried.

        Args:
            sources: List of (source_name, client) tuples in priority order.
            lookup_fn_name: Method name to call on each client.
            *args, **kwargs: Passed to the lookup method.

        Returns:
            Result from first successful source, or None.

        Example::

            result = await self._lookup_with_fallback(
                sources=[
                    ("primary", self._primary),
                    ("secondary", self._secondary),
                ],
                lookup_fn_name="get_data",
                query="example",
            )
        """
        for source_name, client in sources:
            if not getattr(client, 'enabled', True):
                continue

            try:
                method = getattr(client, lookup_fn_name)
                result = await method(*args, **kwargs)
                if result is not None:
                    self._health_status[source_name] = "healthy"
                    logger.info("[{}] Result found via {}", lookup_fn_name, source_name)
                    return result
                self._health_status[source_name] = "healthy"
            except UpstreamError as e:
                logger.warning("[{}] {} failed: {}", source_name, lookup_fn_name, e)
                self._health_status[source_name] = "error"
            except Exception as e:
                logger.warning("[{}] {} unexpected error: {}", source_name, lookup_fn_name, e)
                self._health_status[source_name] = "error"

        logger.debug("All sources exhausted for {}", lookup_fn_name)
        return None

    # =========================================================================
    # Health status
    # =========================================================================

    async def get_health_status(self) -> Dict[str, str]:
        """Get health status of all upstream sources.

        Returns:
            Dict mapping source name to status string:
            "healthy", "error", "disabled", "unknown".
        """
        return dict(self._health_status)
