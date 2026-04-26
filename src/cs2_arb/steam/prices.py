"""Per-item price snapshot via priceoverview + itemordershistogram + nameid."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from urllib.parse import quote

from ..config import get_settings
from ..parsing import detect_market_restriction, parse_int, parse_nameid_from_html, parse_price
from .client import SteamClient

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class PriceSnapshotData:
    market_hash_name: str
    name_id: str | None
    lowest_sell: float | None
    median_sell: float | None
    highest_buy: float | None
    volume_24h: int
    error: str | None = None


def _listing_url(market_hash_name: str) -> str:
    settings = get_settings()
    return (
        f"https://steamcommunity.com/market/listings/{settings.app_id}/"
        f"{quote(market_hash_name, safe='')}"
    )


def _priceoverview_url(market_hash_name: str) -> str:
    settings = get_settings()
    return (
        "https://steamcommunity.com/market/priceoverview/"
        f"?appid={settings.app_id}&currency={settings.currency}"
        f"&market_hash_name={quote(market_hash_name, safe='')}"
    )


def _histogram_url(name_id: str) -> str:
    settings = get_settings()
    return (
        "https://steamcommunity.com/market/itemordershistogram"
        f"?country=US&language=english&currency={settings.currency}"
        f"&item_nameid={name_id}&norender=1"
    )


async def fetch_name_id(client: SteamClient, market_hash_name: str) -> tuple[str | None, str | None]:
    status, html = await client.get_text(_listing_url(market_hash_name))
    if status != 200:
        return None, f"nameid_http_{status}"
    if detect_market_restriction(html):
        return None, "market_restricted"
    nameid = parse_nameid_from_html(html)
    if not nameid:
        return None, "nameid_not_found"
    return nameid, None


async def fetch_price_snapshot(
    client: SteamClient, market_hash_name: str, *, name_id: str | None = None
) -> PriceSnapshotData:
    """Build a full snapshot. Looks up name_id via the listing page if missing."""
    if name_id is None:
        name_id, err = await fetch_name_id(client, market_hash_name)
        if err and not name_id:
            return PriceSnapshotData(market_hash_name, None, None, None, None, 0, error=err)

    overview = await client.get_json(_priceoverview_url(market_hash_name))
    if not overview or not overview.get("success"):
        return PriceSnapshotData(
            market_hash_name, name_id, None, None, None, 0, error="priceoverview_failed"
        )

    lowest_sell = parse_price(overview.get("lowest_price"))
    median_sell = parse_price(overview.get("median_price"))
    volume_24h = parse_int(overview.get("volume"))

    highest_buy: float | None = None
    if name_id:
        histogram = await client.get_json(_histogram_url(name_id))
        if histogram is not None:
            graph = histogram.get("buy_order_graph")
            if isinstance(graph, list) and graph:
                first = graph[0]
                if isinstance(first, list) and first:
                    try:
                        highest_buy = float(first[0])
                    except (TypeError, ValueError):
                        highest_buy = None

    return PriceSnapshotData(
        market_hash_name=market_hash_name,
        name_id=name_id,
        lowest_sell=lowest_sell,
        median_sell=median_sell,
        highest_buy=highest_buy,
        volume_24h=volume_24h,
    )


__all__ = ["PriceSnapshotData", "fetch_name_id", "fetch_price_snapshot"]
