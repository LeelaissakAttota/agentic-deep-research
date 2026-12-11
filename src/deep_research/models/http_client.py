"""Per-instance managed ``httpx.AsyncClient`` lifecycle (P2-02).

Clients are reused within a provider instance, configured with explicit connection limits,
and owned clients are closed through ``aclose()``. Injected clients are never closed by the
manager, preserving dependency injection and test isolation. No process-global client exists.
"""

from __future__ import annotations

import httpx

DEFAULT_MAX_CONNECTIONS = 20
DEFAULT_MAX_KEEPALIVE = 10


def client_limits(max_connections: int = DEFAULT_MAX_CONNECTIONS, max_keepalive: int = DEFAULT_MAX_KEEPALIVE) -> httpx.Limits:
    """Return bounded connection-pool limits; invalid values fall back to defaults."""
    return httpx.Limits(
        max_connections=max_connections if max_connections > 0 else DEFAULT_MAX_CONNECTIONS,
        max_keepalive_connections=max_keepalive if max_keepalive >= 0 else DEFAULT_MAX_KEEPALIVE,
    )


class ManagedAsyncClient:
    """Lazily creates or wraps one async client and owns only clients it creates."""

    def __init__(
        self,
        *,
        client: httpx.AsyncClient | None = None,
        timeout: float = 60.0,
        max_connections: int = DEFAULT_MAX_CONNECTIONS,
        max_keepalive: int = DEFAULT_MAX_KEEPALIVE,
    ) -> None:
        self._external = client
        self._owned: httpx.AsyncClient | None = None
        self._timeout = timeout
        self._limits = client_limits(max_connections, max_keepalive)

    def get(self) -> httpx.AsyncClient:
        if self._external is not None:
            return self._external
        if self._owned is None:
            self._owned = httpx.AsyncClient(limits=self._limits, timeout=self._timeout)
        return self._owned

    @property
    def limits(self) -> httpx.Limits:
        return self._limits

    @property
    def owns_client(self) -> bool:
        return self._owned is not None

    async def aclose(self) -> None:
        if self._owned is not None:
            await self._owned.aclose()
            self._owned = None
