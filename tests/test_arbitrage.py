from __future__ import annotations

from cs2_arb.arbitrage import compute_opportunity


def test_no_opportunity_when_inputs_missing() -> None:
    assert compute_opportunity("Foo", None, 1.0, 100) is None
    assert compute_opportunity("Foo", 1.0, None, 100) is None


def test_negative_when_undercut_after_fees() -> None:
    # Highest buy 1.00, lowest sell 1.05 → after fees seller nets ~$0.91 → loss.
    opp = compute_opportunity("Foo", 1.00, 1.05, 50)
    assert opp is not None
    assert opp.profit < 0


def test_profitable_when_spread_is_wide() -> None:
    # Highest buy 0.50, lowest sell 1.50 → buy at 0.51, net ~$1.30 → ~$0.78 profit.
    opp = compute_opportunity("Foo", 0.50, 1.50, 100)
    assert opp is not None
    assert opp.profit > 0.5
    assert opp.spread_pct > 50.0
    assert opp.score > 0


def test_volume_drives_score_up_to_cap() -> None:
    low_vol = compute_opportunity("Foo", 0.50, 1.50, 10)
    high_vol = compute_opportunity("Foo", 0.50, 1.50, 5000)
    assert low_vol is not None and high_vol is not None
    # Liquidity is capped at 1.0; once we exceed 100 vol the contribution plateaus.
    assert high_vol.score >= low_vol.score
