from __future__ import annotations

from collections.abc import Iterator

import pytest

from cs2_arb import config, db
from cs2_arb.arbitrage import Opportunity
from cs2_arb.scanner import _passes_filters


@pytest.fixture(autouse=True)
def isolate_db(tmp_path: object, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("CS2ARB_DATABASE_URL", f"sqlite:///{tmp_path}/test.db")
    config.reset_settings_cache()
    db._engine = None
    db._SessionLocal = None
    db.init_db()
    yield


def _opp(profit: float, spread: float, vol: int, buy: float = 1.0) -> Opportunity:
    return Opportunity(
        market_hash_name="X",
        buy_price=buy,
        sell_price=buy + profit + 0.2,
        seller_net=buy + profit,
        profit=profit,
        spread_pct=spread,
        score=profit,
        volume_24h=vol,
    )


def test_passes_filters_volume_gate() -> None:
    assert not _passes_filters(_opp(0.5, 5.0, 5), 100, 1.0, 0.10, 0.5, 200.0)
    assert _passes_filters(_opp(0.5, 5.0, 50), 100, 1.0, 0.10, 0.5, 200.0)


def test_passes_filters_price_range() -> None:
    assert not _passes_filters(_opp(0.5, 5.0, 50, buy=0.10), 0, 0, 0, 0.5, 200.0)
    assert not _passes_filters(_opp(0.5, 5.0, 50, buy=500.0), 0, 0, 0, 0.5, 200.0)
