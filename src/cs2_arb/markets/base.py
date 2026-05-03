"""Shared types for external marketplace adapters."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ExternalQuote:
    """One row from a non-Steam marketplace price list.

    Adapters normalise their native response shape into this struct so the
    scanner doesn't need to know about per-marketplace JSON quirks.
    """

    market: str
    market_hash_name: str
    lowest_sell: float | None
    suggested_price: float | None
    quantity: int


__all__ = ["ExternalQuote"]
