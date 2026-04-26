"""Async HTTP client for Steam Market with rate limiting and proxy rotation.

Steam allows roughly 20 requests/min from a single IP before returning HTTP 429.
We default to 18 rpm and back off aggressively on 429/5xx. If a proxy pool is
configured, requests rotate through proxies round-robin and each proxy gets its
own bucket.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

import httpx

from ..config import Settings, get_settings

logger = logging.getLogger(__name__)


@dataclass
class _Bucket:
    """Token-style rate limit per proxy."""

    rpm: int
    last_refill: float = field(default_factory=time.monotonic)
    tokens: float = 0.0

    def __post_init__(self) -> None:
        self.tokens = float(self.rpm)

    async def take(self) -> None:
        while True:
            now = time.monotonic()
            elapsed = now - self.last_refill
            self.tokens = min(self.rpm, self.tokens + elapsed * (self.rpm / 60.0))
            self.last_refill = now
            if self.tokens >= 1:
                self.tokens -= 1
                return
            wait = (1 - self.tokens) * (60.0 / self.rpm)
            await asyncio.sleep(wait)


class SteamClient:
    """Thin async wrapper over httpx with rate limiting and proxy rotation."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._proxies = self.settings.proxy_list()
        self._proxy_idx = 0
        # If no proxies, single bucket on the direct connection.
        self._buckets: dict[str | None, _Bucket] = {
            None: _Bucket(self.settings.requests_per_minute)
        } if not self._proxies else {p: _Bucket(self.settings.requests_per_minute) for p in self._proxies}
        self._clients: dict[str | None, httpx.AsyncClient] = {}
        self._lock = asyncio.Lock()

    async def __aenter__(self) -> SteamClient:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        for client in self._clients.values():
            await client.aclose()
        self._clients.clear()

    def _next_proxy(self) -> str | None:
        if not self._proxies:
            return None
        proxy = self._proxies[self._proxy_idx % len(self._proxies)]
        self._proxy_idx += 1
        return proxy

    async def _client_for(self, proxy: str | None) -> httpx.AsyncClient:
        async with self._lock:
            client = self._clients.get(proxy)
            if client is None:
                client = httpx.AsyncClient(
                    timeout=self.settings.request_timeout,
                    headers={
                        "User-Agent": self.settings.user_agent,
                        "Accept": "application/json,text/html;q=0.9,*/*;q=0.5",
                        "Accept-Language": "en-US,en;q=0.9",
                    },
                    proxy=proxy,
                    follow_redirects=True,
                )
                self._clients[proxy] = client
            return client

    @asynccontextmanager
    async def request(
        self, method: str, url: str, **kwargs: object
    ) -> AsyncIterator[httpx.Response]:
        proxy = self._next_proxy()
        bucket = self._buckets.get(proxy) or next(iter(self._buckets.values()))
        await bucket.take()
        client = await self._client_for(proxy)

        last_exc: Exception | None = None
        for attempt in range(self.settings.max_retries + 1):
            try:
                response = await client.request(method, url, **kwargs)  # type: ignore[arg-type]
            except httpx.HTTPError as exc:
                last_exc = exc
                logger.warning("HTTP error on %s (attempt %s): %s", url, attempt, exc)
                await asyncio.sleep(min(2**attempt, 30))
                continue

            if response.status_code in (429, 500, 502, 503, 504):
                logger.warning(
                    "retryable status %s on %s (attempt %s)",
                    response.status_code,
                    url,
                    attempt,
                )
                await asyncio.sleep(min(2**attempt, 60))
                continue

            yield response
            return

        raise RuntimeError(f"Exhausted retries for {url}") from last_exc

    async def get_json(self, url: str, **kwargs: object) -> dict[str, object] | None:
        async with self.request("GET", url, **kwargs) as response:
            if response.status_code != 200:
                return None
            try:
                data = response.json()
            except ValueError:
                return None
            if not isinstance(data, dict):
                return None
            return data

    async def get_text(self, url: str, **kwargs: object) -> tuple[int, str]:
        async with self.request("GET", url, **kwargs) as response:
            return response.status_code, response.text


__all__ = ["SteamClient"]
