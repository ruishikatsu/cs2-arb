"""Skinport (https://skinport.com) public price feed.

Skinport exposes a fully public, key-less read API documented at
https://docs.skinport.com/. The endpoint we care about is::

    GET https://api.skinport.com/v1/items?app_id=<appid>&currency=USD&tradable=0

It returns a JSON array of every listed item for the given game in a single
~600 KB response (Brotli-compressed). Skinport caches this aggressively
server-side — pulling more than once every 5 minutes returns identical data.
"""

from __future__ import annotations

import logging
from typing import Any

import httpx

from ..config import get_settings
from ..games import Game
from .base import ExternalQuote

logger = logging.getLogger(__name__)


SKINPORT_API_URL = "https://api.skinport.com/v1/items"
MARKET_NAME = "skinport"


def _build_client(settings: Any) -> httpx.AsyncClient:
    """Construct an httpx client for Skinport, optionally via a proxy.

    Skinport's edge geo-blocks several regions; ``settings.skinport_proxy``
    lets the caller route only this client through a proxy without affecting
    Steam Market traffic.
    """
    kwargs: dict[str, Any] = {"timeout": settings.request_timeout}
    proxy = (settings.skinport_proxy or "").strip()
    if proxy:
        kwargs["proxy"] = proxy
    return httpx.AsyncClient(**kwargs)


async def fetch_skinport_quotes(
    game: Game,
    *,
    client: httpx.AsyncClient | None = None,
    currency: str | None = None,
    tradable_only: bool = False,
) -> list[ExternalQuote]:
    """Pull every Skinport listing for ``game`` as ``ExternalQuote`` rows.

    By default we pass ``tradable=0`` which returns *all* items (including those
    on Steam trade hold), since we want full price coverage. Set
    ``tradable_only=True`` to only see items deliverable immediately.
    """
    settings = get_settings()
    params: dict[str, str | int] = {
        "app_id": game.app_id,
        "currency": currency or settings.skinport_currency,
        "tradable": 1 if tradable_only else 0,
    }
    headers = {
        # Skinport rejects requests without Brotli support — httpx negotiates
        # it automatically when the ``brotli`` package is installed.
        "Accept-Encoding": "br, gzip",
        "User-Agent": settings.user_agent,
    }

    owns_client = client is None
    http = client or _build_client(settings)
    try:
        response = await http.get(SKINPORT_API_URL, params=params, headers=headers)
    finally:
        if owns_client:
            await http.aclose()

    response.raise_for_status()
    data = response.json()
    if not isinstance(data, list):
        logger.warning("skinport returned non-list payload: %r", type(data))
        return []

    quotes: list[ExternalQuote] = []
    for raw in data:
        quote = _parse_quote(raw)
        if quote is not None:
            quotes.append(quote)
    return quotes


def _parse_quote(raw: Any) -> ExternalQuote | None:
    if not isinstance(raw, dict):
        return None
    name = raw.get("market_hash_name")
    if not isinstance(name, str) or not name:
        return None
    return ExternalQuote(
        market=MARKET_NAME,
        market_hash_name=name,
        lowest_sell=_coerce_float(raw.get("min_price")),
        suggested_price=_coerce_float(raw.get("suggested_price")),
        quantity=_coerce_int(raw.get("quantity")),
    )


def _coerce_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _coerce_int(value: Any) -> int:
    if value is None:
        return 0
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


__all__ = ["MARKET_NAME", "SKINPORT_API_URL", "_build_client", "fetch_skinport_quotes"]
