"""Per-item price snapshot via priceoverview + itemordershistogram + nameid."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from urllib.parse import quote

from ..config import get_settings
from ..games import Game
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


def _listing_url(game: Game, market_hash_name: str) -> str:
    return (
        f"https://steamcommunity.com/market/listings/{game.app_id}/"
        f"{quote(market_hash_name, safe='')}"
    )


def _priceoverview_url(game: Game, market_hash_name: str) -> str:
    settings = get_settings()
    return (
        "https://steamcommunity.com/market/priceoverview/"
        f"?appid={game.app_id}&currency={settings.currency}"
        f"&market_hash_name={quote(market_hash_name, safe='')}"
    )


def _histogram_url(name_id: str) -> str:
    settings = get_settings()
    return (
        "https://steamcommunity.com/market/itemordershistogram"
        f"?country=US&language=english&currency={settings.currency}"
        f"&item_nameid={name_id}&norender=1"
    )


async def fetch_name_id(
    client: SteamClient, game: Game, market_hash_name: str
) -> tuple[str | None, str | None]:
    status, html = await client.get_text(_listing_url(game, market_hash_name))
    if status != 200:
        return None, f"nameid_http_{status}"
    if detect_market_restriction(html):
        return None, "market_restricted"
    nameid = parse_nameid_from_html(html)
    if not nameid:
        return None, "nameid_not_found"
    return nameid, None


async def fetch_price_snapshot(
    client: SteamClient,
    game: Game,
    market_hash_name: str,
    *,
    name_id: str | None = None,
) -> PriceSnapshotData:
    """Build a full snapshot. Looks up name_id via the listing page if missing."""
    if name_id is None:
        name_id, err = await fetch_name_id(client, game, market_hash_name)
        if err and not name_id:
            return PriceSnapshotData(market_hash_name, None, None, None, None, 0, error=err)

    overview = await client.get_json(_priceoverview_url(game, market_hash_name))
    if not overview or not overview.get("success"):
        return PriceSnapshotData(
            market_hash_name, name_id, None, None, None, 0, error="priceoverview_failed"
        )

    # priceoverview is documented-cached by Valve and can lag the live order
    # book by minutes. We trust it only for `volume` and `median_price`; the
    # histogram provides real-time `lowest_sell` and `highest_buy`. Fall back
    # to the cached `lowest_price` only if the histogram is unavailable.
    overview_lowest_sell = parse_price(overview.get("lowest_price"))
    median_sell = parse_price(overview.get("median_price"))
    volume_24h = parse_int(overview.get("volume"))

    histogram_lowest_sell: float | None = None
    highest_buy: float | None = None
    if name_id:
        histogram = await client.get_json(_histogram_url(name_id))
        if histogram is not None:
            highest_buy = _top_of_graph(histogram.get("buy_order_graph"))
            histogram_lowest_sell = _top_of_graph(histogram.get("sell_order_graph"))

    lowest_sell = (
        histogram_lowest_sell if histogram_lowest_sell is not None else overview_lowest_sell
    )

    return PriceSnapshotData(
        market_hash_name=market_hash_name,
        name_id=name_id,
        lowest_sell=lowest_sell,
        median_sell=median_sell,
        highest_buy=highest_buy,
        volume_24h=volume_24h,
    )


def _top_of_graph(graph: object) -> float | None:
    """Return graph[0][0] as float, or None if the structure isn't usable."""
    if not isinstance(graph, list) or not graph:
        return None
    first = graph[0]
    if not isinstance(first, list) or not first:
        return None
    try:
        return float(first[0])
    except (TypeError, ValueError):
        return None


__all__ = ["PriceSnapshotData", "fetch_name_id", "fetch_price_snapshot"]
