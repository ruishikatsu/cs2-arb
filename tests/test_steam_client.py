from __future__ import annotations

import httpx
import pytest
import respx

from cs2_arb.config import Settings
from cs2_arb.games import Game
from cs2_arb.steam.catalog import SEARCH_URL, iter_catalog
from cs2_arb.steam.client import SteamClient
from cs2_arb.steam.prices import fetch_price_snapshot


@pytest.fixture
def fast_settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    monkeypatch.setenv("CS2ARB_REQUESTS_PER_MINUTE", "600")
    monkeypatch.setenv("CS2ARB_MAX_RETRIES", "0")
    monkeypatch.setenv("CS2ARB_CONCURRENCY", "2")
    monkeypatch.setenv("CS2ARB_CATALOG_PAGE_SIZE", "2")
    monkeypatch.setenv("CS2ARB_MAX_ITEMS", "5")
    from cs2_arb import config

    config.reset_settings_cache()
    return config.get_settings()


@respx.mock
async def test_iter_catalog_keeps_paging_when_steam_caps_page_size(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression: Steam silently caps `count` at ~10 — pagination must not stop
    just because the page came back smaller than requested."""
    monkeypatch.setenv("CS2ARB_REQUESTS_PER_MINUTE", "600")
    monkeypatch.setenv("CS2ARB_MAX_RETRIES", "0")
    monkeypatch.setenv("CS2ARB_CONCURRENCY", "2")
    monkeypatch.setenv("CS2ARB_CATALOG_PAGE_SIZE", "50")
    monkeypatch.setenv("CS2ARB_MAX_ITEMS", "9")
    from cs2_arb import config

    config.reset_settings_cache()
    settings = config.get_settings()

    page = {"total_count": 100, "results": [
        {"hash_name": "Item A", "name": "A", "sell_price": 100, "sell_listings": 1},
        {"hash_name": "Item B", "name": "B", "sell_price": 200, "sell_listings": 1},
        {"hash_name": "Item C", "name": "C", "sell_price": 300, "sell_listings": 1},
    ]}
    page2 = {"total_count": 100, "results": [
        {"hash_name": "Item D", "name": "D", "sell_price": 400, "sell_listings": 1},
        {"hash_name": "Item E", "name": "E", "sell_price": 500, "sell_listings": 1},
        {"hash_name": "Item F", "name": "F", "sell_price": 600, "sell_listings": 1},
    ]}
    page3 = {"total_count": 100, "results": [
        {"hash_name": "Item G", "name": "G", "sell_price": 700, "sell_listings": 1},
        {"hash_name": "Item H", "name": "H", "sell_price": 800, "sell_listings": 1},
        {"hash_name": "Item I", "name": "I", "sell_price": 900, "sell_listings": 1},
    ]}

    respx.get(SEARCH_URL).mock(
        side_effect=[
            httpx.Response(200, json=page),
            httpx.Response(200, json=page2),
            httpx.Response(200, json=page3),
        ]
    )

    async with SteamClient(settings) as client:
        names = [entry.market_hash_name async for entry in iter_catalog(client, Game.CS2)]

    assert len(names) == 9
    assert names[0] == "Item A"
    assert names[-1] == "Item I"


@respx.mock
async def test_iter_catalog_pagination(fast_settings: Settings) -> None:
    page1 = {
        "results": [
            {"hash_name": "AK-47 | Redline (Field-Tested)", "name": "AK-47 | Redline (FT)", "sell_price": 1234, "sell_listings": 50},
            {"hash_name": "M4A4 | Howl (Factory New)", "name": "M4A4 | Howl (FN)", "sell_price": 999999, "sell_listings": 1},
        ]
    }
    page2 = {"results": [{"hash_name": "AWP | Asiimov (FT)", "name": "AWP | Asiimov (FT)", "sell_price": 5500, "sell_listings": 25}]}

    respx.get(SEARCH_URL).mock(
        side_effect=[
            httpx.Response(200, json=page1),
            httpx.Response(200, json=page2),
            httpx.Response(200, json={"results": []}),
        ]
    )

    async with SteamClient(fast_settings) as client:
        names = [entry.market_hash_name async for entry in iter_catalog(client, Game.CS2)]

    assert names == [
        "AK-47 | Redline (Field-Tested)",
        "M4A4 | Howl (Factory New)",
        "AWP | Asiimov (FT)",
    ]


@respx.mock
async def test_fetch_price_snapshot(fast_settings: Settings) -> None:
    listing_html = """
        <html><body>
          <script>Market_LoadOrderSpread( 12345 );</script>
        </body></html>
    """
    respx.get(url__startswith="https://steamcommunity.com/market/listings/730/").mock(
        return_value=httpx.Response(200, text=listing_html)
    )
    respx.get(url__startswith="https://steamcommunity.com/market/priceoverview/").mock(
        return_value=httpx.Response(
            200,
            json={
                "success": True,
                "lowest_price": "$1.50",
                "median_price": "$1.55",
                "volume": "200",
            },
        )
    )
    respx.get(url__startswith="https://steamcommunity.com/market/itemordershistogram").mock(
        return_value=httpx.Response(
            200,
            json={
                "success": 1,
                "buy_order_graph": [[0.85, 5, "5 buy orders at $0.85 or higher"]],
                "sell_order_graph": [[1.50, 10, "10 sell orders at $1.50 or lower"]],
            },
        )
    )

    async with SteamClient(fast_settings) as client:
        snapshot = await fetch_price_snapshot(client, Game.CS2, "AK-47 | Redline (Field-Tested)")

    assert snapshot.error is None
    assert snapshot.name_id == "12345"
    assert snapshot.lowest_sell == 1.50
    assert snapshot.highest_buy == 0.85
    assert snapshot.volume_24h == 200


@respx.mock
async def test_lowest_sell_prefers_histogram_over_stale_priceoverview(
    fast_settings: Settings,
) -> None:
    """Regression: priceoverview is cached and can lag minutes behind the live
    order book. We must use the histogram's sell_order_graph[0][0] when present."""
    listing_html = "<script>Market_LoadOrderSpread( 99 );</script>"
    respx.get(url__startswith="https://steamcommunity.com/market/listings/730/").mock(
        return_value=httpx.Response(200, text=listing_html)
    )
    respx.get(url__startswith="https://steamcommunity.com/market/priceoverview/").mock(
        return_value=httpx.Response(
            200,
            json={
                "success": True,
                "lowest_price": "$12.35",
                "median_price": "$8.61",
                "volume": "442",
            },
        )
    )
    respx.get(url__startswith="https://steamcommunity.com/market/itemordershistogram").mock(
        return_value=httpx.Response(
            200,
            json={
                "success": 1,
                "buy_order_graph": [[7.82, 75666, "75666 buy orders"]],
                "sell_order_graph": [[8.98, 12, "12 sell orders"]],
            },
        )
    )

    async with SteamClient(fast_settings) as client:
        snapshot = await fetch_price_snapshot(client, Game.CS2, "AK-47 | Phantom Disruptor (FT)")

    assert snapshot.lowest_sell == 8.98
    assert snapshot.highest_buy == 7.82
    assert snapshot.median_sell == 8.61
    assert snapshot.volume_24h == 442


@respx.mock
async def test_lowest_sell_falls_back_to_priceoverview_when_histogram_empty(
    fast_settings: Settings,
) -> None:
    """If the histogram has no sell orders, keep the cached priceoverview value."""
    listing_html = "<script>Market_LoadOrderSpread( 42 );</script>"
    respx.get(url__startswith="https://steamcommunity.com/market/listings/730/").mock(
        return_value=httpx.Response(200, text=listing_html)
    )
    respx.get(url__startswith="https://steamcommunity.com/market/priceoverview/").mock(
        return_value=httpx.Response(
            200,
            json={
                "success": True,
                "lowest_price": "$2.00",
                "median_price": "$2.05",
                "volume": "10",
            },
        )
    )
    respx.get(url__startswith="https://steamcommunity.com/market/itemordershistogram").mock(
        return_value=httpx.Response(
            200,
            json={
                "success": 1,
                "buy_order_graph": [[1.50, 3, "3 buy orders"]],
                "sell_order_graph": [],
            },
        )
    )

    async with SteamClient(fast_settings) as client:
        snapshot = await fetch_price_snapshot(client, Game.CS2, "Some Illiquid Item")

    assert snapshot.lowest_sell == 2.00
    assert snapshot.highest_buy == 1.50
