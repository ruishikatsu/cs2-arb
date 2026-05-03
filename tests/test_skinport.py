from __future__ import annotations

import httpx
import pytest
import respx

from cs2_arb.games import Game
from cs2_arb.markets.skinport import SKINPORT_API_URL, fetch_skinport_quotes


@pytest.fixture(autouse=True)
def reset_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CS2ARB_REQUEST_TIMEOUT", "5")
    from cs2_arb import config

    config.reset_settings_cache()


@respx.mock
async def test_fetch_skinport_quotes_parses_each_item() -> None:
    payload = [
        {
            "market_hash_name": "AK-47 | Redline (Field-Tested)",
            "min_price": 12.34,
            "suggested_price": 13.5,
            "quantity": 42,
        },
        {
            "market_hash_name": "Garbage with no price",
            "min_price": None,
            "suggested_price": None,
            "quantity": 0,
        },
        {"not": "a real item"},  # Missing market_hash_name → skipped.
        "literal-string",  # Wrong shape entirely → skipped.
    ]
    respx.get(SKINPORT_API_URL).mock(return_value=httpx.Response(200, json=payload))

    quotes = await fetch_skinport_quotes(Game.CS2)

    assert len(quotes) == 2
    assert quotes[0].market_hash_name == "AK-47 | Redline (Field-Tested)"
    assert quotes[0].lowest_sell == 12.34
    assert quotes[0].suggested_price == 13.5
    assert quotes[0].quantity == 42
    assert quotes[0].market == "skinport"

    assert quotes[1].market_hash_name == "Garbage with no price"
    assert quotes[1].lowest_sell is None
    assert quotes[1].quantity == 0


@respx.mock
async def test_fetch_skinport_quotes_passes_app_id_for_rust() -> None:
    request = respx.get(SKINPORT_API_URL).mock(return_value=httpx.Response(200, json=[]))

    await fetch_skinport_quotes(Game.RUST)

    assert request.called
    sent = request.calls[0].request
    assert "app_id=252490" in str(sent.url)
    assert "currency=USD" in str(sent.url)


@respx.mock
async def test_fetch_skinport_quotes_returns_empty_on_non_list_payload() -> None:
    respx.get(SKINPORT_API_URL).mock(
        return_value=httpx.Response(200, json={"errors": [{"id": "boom"}]})
    )

    quotes = await fetch_skinport_quotes(Game.CS2)

    assert quotes == []
