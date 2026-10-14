# [TEMPLATE:FILE id=01KR6N6ESR6SW54DDCP3W50TP1]
"""Abstract service registry with demand-driven fetch and file cache.

Provides a base class for discovering external service endpoints from
HTTP-JSON registries. Data is fetched lazily on first use per key and
cached to disk for a configurable TTL (default 24h).

Adopters implement ``_fetch_urls()`` to pull from their specific
registry source. The base class handles:
- In-memory caching (dict)
- File-based persistence (survives restarts)
- TTL expiration and re-fetch
- Graceful degradation (fetch failure returns empty list)

Example concrete implementation (blockchain RPC discovery)::

    class ChainRegistry(ServiceRegistry):
        async def _fetch_urls(self, key: str) -> list[str]:
            url = f"https://raw.githubusercontent.com/.../eip155-{key}.json"
            async with httpx.AsyncClient(timeout=10) as client:
                r = await client.get(url)
                rpcs = r.json().get("rpc", [])
                return [u for u in rpcs if u.startswith("https://")]

    registry = ChainRegistry(cache_dir=data_dir / "chain_registry")
    rpcs = await registry.get_urls("1")  # Ethereum RPCs

Values: APP_NAME, PACKAGE_NAME, DEFAULT_PORT (and the rest of the canonical set) come from the adopter-owned template_values module.
"""

from __future__ import annotations

import json
import time
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Optional

from loguru import logger


class ServiceRegistry(ABC):
    """Abstract base for HTTP-JSON service registries.

    Subclasses implement ``_fetch_urls()`` to pull endpoint lists from
    their specific registry source. The base class provides caching
    and TTL management.

    Args:
        cache_dir: Directory for file-cached registry data. Created if missing.
        ttl_seconds: How long cached data is valid (default 86400 = 24h).
    """

    def __init__(
        self,
        cache_dir: Path,
        ttl_seconds: float = 86400.0,
    ) -> None:
        self._cache_dir = cache_dir
        self._ttl = ttl_seconds
        self._memory_cache: dict[str, list[str]] = {}

    async def get_urls(self, key: str) -> list[str]:
        """Get endpoint URLs for a key.

        Lookup order:
        1. In-memory cache (instant)
        2. File cache (if not expired)
        3. Live fetch via ``_fetch_urls()``
        4. Empty list (graceful degradation)

        Args:
            key: Registry-specific lookup key (e.g., chain ID, service name).

        Returns:
            List of endpoint URLs, or empty list if not found.
        """
        # 1. Memory cache
        if key in self._memory_cache:
            return self._memory_cache[key]

        # 2. File cache
        cached = self._read_file_cache(f"{self._cache_prefix}_{key}.json")
        if cached is not None:
            self._memory_cache[key] = cached
            return cached

        # 3. Live fetch
        try:
            urls = await self._fetch_urls(key)
        except Exception as e:
            logger.warning("[{}] Fetch failed for key '{}': {}", self._registry_name, key, e)
            urls = []

        # Cache result (even empty, to avoid repeated failed fetches)
        self._memory_cache[key] = urls
        if urls:
            self._write_file_cache(f"{self._cache_prefix}_{key}.json", urls)

        return urls

    @abstractmethod
    async def _fetch_urls(self, key: str) -> list[str]:
        """Fetch endpoint URLs from the registry source.

        Subclasses implement this to call their specific HTTP-JSON API.

        Args:
            key: Registry-specific lookup key.

        Returns:
            List of endpoint URLs. Return empty list if not found.

        Raises:
            Any exception on fetch failure (caught by ``get_urls()``).
        """
        ...

    @property
    def _registry_name(self) -> str:
        """Human-readable registry name for logging. Override in subclass."""
        return self.__class__.__name__

    @property
    def _cache_prefix(self) -> str:
        """File cache prefix. Override in subclass for custom naming."""
        return "registry"

    # =========================================================================
    # File cache helpers
    # =========================================================================

    def _read_file_cache(self, filename: str) -> Optional[list[str]]:
        """Read from file cache if not expired."""
        cache_file = self._cache_dir / filename
        if not cache_file.exists():
            return None

        try:
            data = json.loads(cache_file.read_text(encoding="utf-8"))
            cached_at = data.get("_cached_at", 0)
            if time.time() - cached_at > self._ttl:
                logger.debug("[{}] Cache expired: {}", self._registry_name, filename)
                return None
            result = data.get("data")
            if isinstance(result, list):
                return result
            return None
        except (json.JSONDecodeError, OSError) as e:
            logger.debug("[{}] Cache read error: {}: {}", self._registry_name, filename, e)
            return None

    def _write_file_cache(self, filename: str, data: Any) -> None:
        """Write to file cache with timestamp."""
        try:
            self._cache_dir.mkdir(parents=True, exist_ok=True)
            cache_file = self._cache_dir / filename
            payload = {
                "_cached_at": time.time(),
                "data": data,
            }
            cache_file.write_text(
                json.dumps(payload, indent=2),
                encoding="utf-8",
            )
        except OSError as e:
            logger.debug("[{}] Cache write error: {}: {}", self._registry_name, filename, e)

    def invalidate(self, key: str) -> None:
        """Remove a key from memory and file cache."""
        self._memory_cache.pop(key, None)
        cache_file = self._cache_dir / f"{self._cache_prefix}_{key}.json"
        try:
            cache_file.unlink(missing_ok=True)
        except OSError:
            pass

    def invalidate_all(self) -> None:
        """Clear all cached data."""
        self._memory_cache.clear()
        try:
            for f in self._cache_dir.glob(f"{self._cache_prefix}_*.json"):
                f.unlink(missing_ok=True)
        except OSError:
            pass
