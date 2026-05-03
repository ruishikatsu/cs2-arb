from __future__ import annotations

from cs2_arb.arbitrage import compute_cross_market
from cs2_arb.db import (
    DIRECTION_SKINPORT_TO_STEAM,
    DIRECTION_STEAM_TO_SKINPORT,
    MARKET_SKINPORT,
    MARKET_STEAM,
)


def test_steam_to_skinport_when_skinport_pays_more() -> None:
    """If Skinport's lowest sell is high enough that 88% of it (after a 12%
    seller fee) still beats Steam's lowest sell, we should see a profitable
    Steam→Skinport opportunity."""
    opps = compute_cross_market(
        "AK-47 | Redline (FT)",
        steam_lowest_sell=10.00,
        steam_highest_buy=8.00,
        skinport_lowest_sell=15.00,
        skinport_seller_fee_pct=12.0,
        volume_24h=100,
    )

    s2sk = [o for o in opps if o.direction == DIRECTION_STEAM_TO_SKINPORT]
    assert len(s2sk) == 1
    opp = s2sk[0]
    # Buy on Steam at 10.00, sell on Skinport at 15 * 0.995 = 14.925
    # → 14.93 effective; net = 14.93 * 0.88 ≈ 13.1384.
    assert opp.buy_market == MARKET_STEAM
    assert opp.sell_market == MARKET_SKINPORT
    assert opp.buy_price == 10.00
    assert opp.sell_price == 14.93
    assert abs(opp.seller_net - 13.1384) < 0.01
    assert opp.profit > 0


def test_skinport_to_steam_when_steam_pays_more() -> None:
    """If Steam's lowest sell is high enough that Valve's seller-net beats the
    Skinport buy price, we should see a Skinport→Steam opportunity."""
    opps = compute_cross_market(
        "Item",
        steam_lowest_sell=20.00,
        steam_highest_buy=15.00,
        skinport_lowest_sell=10.00,
        skinport_seller_fee_pct=12.0,
        volume_24h=100,
    )

    sk2s = [o for o in opps if o.direction == DIRECTION_SKINPORT_TO_STEAM]
    assert len(sk2s) == 1
    opp = sk2s[0]
    assert opp.buy_market == MARKET_SKINPORT
    assert opp.sell_market == MARKET_STEAM
    assert opp.buy_price == 10.00
    # Seller net at 20 * 0.995 = $19.90 listing on Steam ≈ $17.30 to seller.
    assert opp.seller_net > 17.0
    assert opp.profit > 0


def test_no_opportunity_when_prices_match() -> None:
    """Equal prices, after fees, never produce a profitable spread."""
    opps = compute_cross_market(
        "Boring item",
        steam_lowest_sell=10.00,
        steam_highest_buy=8.00,
        skinport_lowest_sell=10.00,
        skinport_seller_fee_pct=12.0,
        volume_24h=100,
    )
    assert opps == []


def test_missing_skinport_price_skips_both_directions() -> None:
    """We can't compute cross-market opps without both legs."""
    opps = compute_cross_market(
        "Untracked on Skinport",
        steam_lowest_sell=10.00,
        steam_highest_buy=8.00,
        skinport_lowest_sell=None,
        skinport_seller_fee_pct=12.0,
        volume_24h=100,
    )
    assert opps == []


def test_lower_seller_fee_increases_steam_to_skinport_profit() -> None:
    """Sanity check: a 6% seller tier (top volume) yields more profit than 12%."""
    cheap = compute_cross_market(
        "X",
        steam_lowest_sell=10.00,
        steam_highest_buy=8.00,
        skinport_lowest_sell=12.00,
        skinport_seller_fee_pct=6.0,
        volume_24h=100,
    )
    pricey = compute_cross_market(
        "X",
        steam_lowest_sell=10.00,
        steam_highest_buy=8.00,
        skinport_lowest_sell=12.00,
        skinport_seller_fee_pct=12.0,
        volume_24h=100,
    )

    cheap_profit = next(o.profit for o in cheap if o.direction == DIRECTION_STEAM_TO_SKINPORT)
    pricey_profit_list = [
        o.profit for o in pricey if o.direction == DIRECTION_STEAM_TO_SKINPORT
    ]
    pricey_profit = pricey_profit_list[0] if pricey_profit_list else 0.0
    assert cheap_profit > pricey_profit
