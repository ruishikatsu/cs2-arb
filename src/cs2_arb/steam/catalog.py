"""Pull the CS2 item catalog from /market/search/render."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass

from ..config import get_settings
from .client import SteamClient

logger = logging.getLogger(__name__)


SEARCH_URL = "https://steamcommunity.com/market/search/render/"


@dataclass(frozen=True, slots=True)
class CatalogEntry:
    market_hash_name: str
    name: str
    sell_price: float | None
    sell_listings: int


async def iter_catalog(client: SteamClient, max_items: int | None = None) -> AsyncIterator[CatalogEntry]:
    """Iterate over CS2 market items, paging via ?start=...&count=...

    Steam's `total_count` is unreliable on big appids — we stop when we get
    fewer items than we asked for, or when we hit ``max_items``.
    """
    settings = get_settings()
    limit = max_items if max_items is not None else settings.max_items
    page_size = settings.catalog_page_size
    seen = 0
    start = 0

    while seen < limit:
        page_count = min(page_size, limit - seen)
        params: dict[str, str | int] = {
            "appid": settings.app_id,
            "norender": 1,
            "start": start,
            "count": page_count,
            "search_descriptions": 0,
            "sort_column": "popular",
            "sort_dir": "desc",
        }
        data = await client.get_json(SEARCH_URL, params=params)
        if not data:
            logger.warning("catalog page %s returned empty payload", start)
            return
        results = data.get("results")
        if not isinstance(results, list) or not results:
            return

        for raw in results:
            if not isinstance(raw, dict):
                continue
            hash_name = raw.get("hash_name") or raw.get("name")
            if not hash_name:
                continue
            sell_price_cents = raw.get("sell_price")
            sell_price = sell_price_cents / 100.0 if isinstance(sell_price_cents, int) else None
            entry = CatalogEntry(
                market_hash_name=str(hash_name),
                name=str(raw.get("name") or hash_name),
                sell_price=sell_price,
                sell_listings=int(raw.get("sell_listings") or 0),
            )
            seen += 1
            yield entry
            if seen >= limit:
                return

        if len(results) < page_count:
            return
        start += len(results)


__all__ = ["SEARCH_URL", "CatalogEntry", "iter_catalog"]
