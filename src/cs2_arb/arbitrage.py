"""Arbitrage scoring.

Two flavours of opportunity are produced here:

* **Steam-only** — buy via the highest buy order, sell via the lowest sell
  listing on Steam. ``compute_opportunity`` covers this case.
* **Cross-market** — buy on one venue (Steam or Skinport), sell on the other.
  ``compute_cross_market`` covers both directions.

Every opportunity carries the same shape (``Opportunity``) so the scanner and
dashboard can treat them uniformly; the ``direction`` / ``buy_market`` /
``sell_market`` fields disambiguate.
"""

from __future__ import annotations

from dataclasses import dataclass

from .db import (
    DIRECTION_SKINPORT_TO_STEAM,
    DIRECTION_STEAM_ONLY,
    DIRECTION_STEAM_TO_SKINPORT,
    MARKET_SKINPORT,
    MARKET_STEAM,
)
from .fees import seller_net_for_listing

# Cent-step undercut for a competing buy order. The market UI bumps in 1¢ steps.
BUY_UNDERCUT_USD = 0.01
# Defensive buffer when comparing to lowest sell — assume someone may undercut you by ~0.5%.
SELL_DEFENSIVE_BUFFER = 0.995


@dataclass(frozen=True, slots=True)
class Opportunity:
    market_hash_name: str
    buy_price: float
    sell_price: float
    seller_net: float
    profit: float
    spread_pct: float
    score: float
    volume_24h: int
    direction: str = DIRECTION_STEAM_ONLY
    buy_market: str = MARKET_STEAM
    sell_market: str = MARKET_STEAM

    @property
    def is_profitable(self) -> bool:
        return self.profit > 0


def compute_opportunity(
    market_hash_name: str,
    highest_buy_order: float | None,
    lowest_sell: float | None,
    volume_24h: int,
) -> Opportunity | None:
    """Steam-only spread: ``(highest_buy_order + 1¢)`` vs ``lowest_sell - fees``.

    Returns ``None`` if either input is missing or non-positive.
    """
    if highest_buy_order is None or lowest_sell is None:
        return None
    if highest_buy_order <= 0 or lowest_sell <= 0:
        return None

    buy_price = round(highest_buy_order + BUY_UNDERCUT_USD, 2)
    effective_sell = round(lowest_sell * SELL_DEFENSIVE_BUFFER, 2)
    seller_net = seller_net_for_listing(effective_sell)

    profit = round(seller_net - buy_price, 4)
    spread_pct = round((profit / buy_price) * 100.0, 4) if buy_price > 0 else 0.0

    score = _score(profit, spread_pct, volume_24h)

    return Opportunity(
        market_hash_name=market_hash_name,
        buy_price=buy_price,
        sell_price=effective_sell,
        seller_net=seller_net,
        profit=profit,
        spread_pct=spread_pct,
        score=score,
        volume_24h=volume_24h,
        direction=DIRECTION_STEAM_ONLY,
        buy_market=MARKET_STEAM,
        sell_market=MARKET_STEAM,
    )


def compute_cross_market(
    market_hash_name: str,
    *,
    steam_lowest_sell: float | None,
    steam_highest_buy: float | None,
    skinport_lowest_sell: float | None,
    skinport_seller_fee_pct: float,
    volume_24h: int,
) -> list[Opportunity]:
    """Return whichever of the two cross-market directions are profitable.

    * **steam → skinport**: pay the Steam ask now, list on Skinport at their
      current ask, receive ``min_price * (1 - fee)``. Profit if the Skinport
      net beats what we paid on Steam.
    * **skinport → steam**: pay the Skinport ask now, list on Steam at the
      current ask, receive Valve's seller-net (Steam fee tables). Profit if
      that beats what we paid on Skinport.

    Both directions include the same defensive sell buffer used by
    ``compute_opportunity`` so we don't claim profit that disappears the moment
    someone undercuts us.
    """
    out: list[Opportunity] = []

    if steam_lowest_sell and skinport_lowest_sell and steam_lowest_sell > 0 and skinport_lowest_sell > 0:
        # Direction A: buy on Steam, sell on Skinport.
        skinport_effective_sell = round(skinport_lowest_sell * SELL_DEFENSIVE_BUFFER, 2)
        skinport_seller_net = round(
            skinport_effective_sell * (1.0 - skinport_seller_fee_pct / 100.0), 4
        )
        steam_buy_price = round(steam_lowest_sell, 2)
        profit = round(skinport_seller_net - steam_buy_price, 4)
        spread_pct = round((profit / steam_buy_price) * 100.0, 4) if steam_buy_price > 0 else 0.0
        if profit > 0:
            out.append(
                Opportunity(
                    market_hash_name=market_hash_name,
                    buy_price=steam_buy_price,
                    sell_price=skinport_effective_sell,
                    seller_net=skinport_seller_net,
                    profit=profit,
                    spread_pct=spread_pct,
                    score=_score(profit, spread_pct, volume_24h),
                    volume_24h=volume_24h,
                    direction=DIRECTION_STEAM_TO_SKINPORT,
                    buy_market=MARKET_STEAM,
                    sell_market=MARKET_SKINPORT,
                )
            )

        # Direction B: buy on Skinport, sell on Steam (using Valve's fee table).
        steam_effective_sell = round(steam_lowest_sell * SELL_DEFENSIVE_BUFFER, 2)
        steam_seller_net = seller_net_for_listing(steam_effective_sell)
        skinport_buy_price = round(skinport_lowest_sell, 2)
        profit = round(steam_seller_net - skinport_buy_price, 4)
        spread_pct = round((profit / skinport_buy_price) * 100.0, 4) if skinport_buy_price > 0 else 0.0
        if profit > 0:
            out.append(
                Opportunity(
                    market_hash_name=market_hash_name,
                    buy_price=skinport_buy_price,
                    sell_price=steam_effective_sell,
                    seller_net=steam_seller_net,
                    profit=profit,
                    spread_pct=spread_pct,
                    score=_score(profit, spread_pct, volume_24h),
                    volume_24h=volume_24h,
                    direction=DIRECTION_SKINPORT_TO_STEAM,
                    buy_market=MARKET_SKINPORT,
                    sell_market=MARKET_STEAM,
                )
            )

    # ``steam_highest_buy`` is unused here, but accepted in the signature so
    # callers don't need a separate code path. Future direction: arbitrage
    # against Skinport using Steam buy-orders as the exit.
    _ = steam_highest_buy
    return out


def _score(profit: float, spread_pct: float, volume_24h: int) -> float:
    """Liquidity-weighted score used for the dashboard sort order."""
    liquidity_score = min(volume_24h / 100.0, 1.0)
    return round(profit * 0.7 + spread_pct * 0.2 + liquidity_score * 0.1, 4)


__all__ = [
    "BUY_UNDERCUT_USD",
    "SELL_DEFENSIVE_BUFFER",
    "Opportunity",
    "compute_cross_market",
    "compute_opportunity",
]
