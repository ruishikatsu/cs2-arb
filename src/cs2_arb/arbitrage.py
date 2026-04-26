"""Arbitrage scoring: turn (buy_orders, sell_price, volume) into an opportunity."""

from __future__ import annotations

from dataclasses import dataclass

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

    @property
    def is_profitable(self) -> bool:
        return self.profit > 0


def compute_opportunity(
    market_hash_name: str,
    highest_buy_order: float | None,
    lowest_sell: float | None,
    volume_24h: int,
) -> Opportunity | None:
    """Compute spread between (highest_buy_order + 1¢) and lowest_sell - fees.

    Returns None when input is missing — callers decide how to log that.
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

    # Liquidity bias: items with daily volume > 100 dampen toward 1.0.
    liquidity_score = min(volume_24h / 100.0, 1.0)
    score = round(profit * 0.7 + spread_pct * 0.2 + liquidity_score * 0.1, 4)

    return Opportunity(
        market_hash_name=market_hash_name,
        buy_price=buy_price,
        sell_price=effective_sell,
        seller_net=seller_net,
        profit=profit,
        spread_pct=spread_pct,
        score=score,
        volume_24h=volume_24h,
    )


__all__ = ["BUY_UNDERCUT_USD", "SELL_DEFENSIVE_BUFFER", "Opportunity", "compute_opportunity"]
