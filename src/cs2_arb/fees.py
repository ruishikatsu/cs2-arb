"""Steam Community Market fee model.

Mirrors Valve's market fee math by inverting the *forward* fee formula via a
binary search. The forward formula (also used by Steam's market.js) is:

    steam_fee     = max(floor(receivable * 0.05), 1)
    publisher_fee = max(floor(receivable * publisher_fee_rate), 1)
    buyer_pays    = receivable + steam_fee + publisher_fee

Given a buyer-paid amount we want the largest receivable ``R`` such that
``forward(R) <= buyer_pays``; if there's a 1¢ slack left over, Valve attributes
it to the Steam fee. All amounts are integer cents to avoid float drift.
"""

from __future__ import annotations

from dataclasses import dataclass

DEFAULT_PUBLISHER_FEE = 0.10
STEAM_FEE_RATE = 0.05


@dataclass(frozen=True, slots=True)
class FeeBreakdown:
    buyer_pays_cents: int
    seller_receives_cents: int
    steam_fee_cents: int
    publisher_fee_cents: int

    @property
    def total_fee_cents(self) -> int:
        return self.steam_fee_cents + self.publisher_fee_cents


def _forward(received_cents: int, publisher_fee: float) -> tuple[int, int, int]:
    """Given the seller's receivable, return ``(steam_fee, publisher_fee, buyer_pays)``."""
    if received_cents <= 0:
        return 0, 0, 0
    steam_fee = int(max(received_cents * STEAM_FEE_RATE, 1))
    pub_fee = int(max(received_cents * publisher_fee, 1)) if publisher_fee > 0 else 0
    return steam_fee, pub_fee, received_cents + steam_fee + pub_fee


def fees_for_buyer_price(
    buyer_pays_cents: int, publisher_fee: float = DEFAULT_PUBLISHER_FEE
) -> FeeBreakdown:
    """Invert the forward formula via binary search."""
    if buyer_pays_cents <= 0:
        return FeeBreakdown(0, 0, 0, 0)

    lo, hi = 0, buyer_pays_cents
    while lo < hi:
        mid = (lo + hi + 1) // 2
        _, _, total = _forward(mid, publisher_fee)
        if total <= buyer_pays_cents:
            lo = mid
        else:
            hi = mid - 1

    received = lo
    steam_fee, pub_fee, total = _forward(received, publisher_fee)
    # Slack from rounding goes to Steam (matches Valve's reconciliation step).
    slack = buyer_pays_cents - total
    if slack > 0:
        steam_fee += slack

    return FeeBreakdown(
        buyer_pays_cents=buyer_pays_cents,
        seller_receives_cents=received,
        steam_fee_cents=steam_fee,
        publisher_fee_cents=pub_fee,
    )


def seller_net_for_listing(listing_price: float, publisher_fee: float = DEFAULT_PUBLISHER_FEE) -> float:
    """Convenience wrapper accepting/returning major-currency floats."""
    cents = round(listing_price * 100)
    breakdown = fees_for_buyer_price(cents, publisher_fee)
    return breakdown.seller_receives_cents / 100.0


__all__ = [
    "DEFAULT_PUBLISHER_FEE",
    "FeeBreakdown",
    "fees_for_buyer_price",
    "seller_net_for_listing",
]
