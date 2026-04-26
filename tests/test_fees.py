"""Sanity-check the fee math against Valve's forward formula.

The pairs below are derived directly from the forward formula
``buyer = R + max(floor(R*0.05),1) + max(floor(R*0.10),1)`` so the inverse
(implemented as a binary search) must reproduce them exactly.
"""

from __future__ import annotations

import pytest

from cs2_arb.fees import _forward, fees_for_buyer_price, seller_net_for_listing


@pytest.mark.parametrize(
    ("buyer_cents", "expected_seller_cents"),
    [
        (3, 1),
        (10, 8),
        (23, 20),
        (99, 87),
        (100, 88),
        (115, 100),
        (123, 108),
        (1000, 870),
        (1150, 1000),
        (9999, 8696),
        (10000, 8697),
    ],
)
def test_inverse_matches_forward(buyer_cents: int, expected_seller_cents: int) -> None:
    breakdown = fees_for_buyer_price(buyer_cents)
    assert breakdown.seller_receives_cents == expected_seller_cents
    assert (
        breakdown.seller_receives_cents
        + breakdown.steam_fee_cents
        + breakdown.publisher_fee_cents
        == buyer_cents
    )


@pytest.mark.parametrize("seller_cents", [1, 8, 20, 87, 100, 870, 1000, 8696, 100_000])
def test_round_trip_via_forward(seller_cents: int) -> None:
    _, _, buyer = _forward(seller_cents, 0.10)
    assert fees_for_buyer_price(buyer).seller_receives_cents == seller_cents


def test_seller_net_float_helper() -> None:
    assert seller_net_for_listing(1.15) == pytest.approx(1.00, abs=1e-9)
    assert seller_net_for_listing(0.0) == 0.0


def test_zero_amount() -> None:
    breakdown = fees_for_buyer_price(0)
    assert breakdown.seller_receives_cents == 0
    assert breakdown.total_fee_cents == 0
