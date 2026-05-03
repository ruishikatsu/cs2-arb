"""Integration-ish tests: persistence layer behaves correctly across games and
the cross-market join wires Steam + Skinport snapshots together."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from sqlalchemy import select

from cs2_arb import config, db
from cs2_arb.db import (
    DIRECTION_STEAM_TO_SKINPORT,
    MARKET_SKINPORT,
    ArbitrageOpportunity,
    ExternalSnapshot,
    Item,
    PriceSnapshot,
    session_scope,
)
from cs2_arb.games import Game
from cs2_arb.scanner import compute_cross_market_opportunities


@pytest.fixture(autouse=True)
def isolate_db(tmp_path: object, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("CS2ARB_DATABASE_URL", f"sqlite:///{tmp_path}/test.db")
    monkeypatch.setenv("CS2ARB_MIN_WEEKLY_VOLUME", "0")
    monkeypatch.setenv("CS2ARB_MIN_PROFIT_USD", "0.01")
    monkeypatch.setenv("CS2ARB_MIN_SPREAD_PCT", "0.0")
    monkeypatch.setenv("CS2ARB_MIN_PRICE", "0.0")
    monkeypatch.setenv("CS2ARB_MAX_PRICE", "10000.0")
    monkeypatch.setenv("CS2ARB_SKINPORT_SELLER_FEE_PCT", "12.0")
    config.reset_settings_cache()
    db._engine = None
    db._SessionLocal = None
    db.init_db()
    yield


def test_same_hash_name_can_exist_in_both_games() -> None:
    """The unique constraint is on ``(game, market_hash_name)`` — Rust and CS2
    can share a name without a clash."""
    with session_scope() as s:
        s.add(Item(game=Game.CS2.value, market_hash_name="Pretty Skin", name="Pretty Skin"))
        s.add(Item(game=Game.RUST.value, market_hash_name="Pretty Skin", name="Pretty Skin"))

    with session_scope() as s:
        rows = list(s.execute(select(Item)).scalars().all())
    assert {(r.game, r.market_hash_name) for r in rows} == {
        ("cs2", "Pretty Skin"),
        ("rust", "Pretty Skin"),
    }


def test_compute_cross_market_persists_opportunity_with_direction() -> None:
    """Seed Steam + Skinport snapshots so that a Steam→Skinport spread exists,
    then assert the join produces an opportunity row tagged correctly."""
    with session_scope() as s:
        item = Item(game=Game.CS2.value, market_hash_name="AK-47 | Redline (FT)", name="AK-47 | Redline")
        s.add(item)
        s.flush()
        item_id = item.id

        s.add(
            PriceSnapshot(
                item_id=item_id,
                lowest_sell=10.00,
                median_sell=10.00,
                highest_buy=8.00,
                volume_24h=200,
            )
        )
        s.add(
            ExternalSnapshot(
                item_id=item_id,
                market=MARKET_SKINPORT,
                lowest_sell=15.00,
                suggested_price=14.0,
                quantity=10,
            )
        )

    opps = compute_cross_market_opportunities(Game.CS2)
    assert any(o.direction == DIRECTION_STEAM_TO_SKINPORT for o in opps)

    with session_scope() as s:
        rows = list(s.execute(select(ArbitrageOpportunity)).scalars().all())
    assert any(r.direction == DIRECTION_STEAM_TO_SKINPORT for r in rows)


def test_compute_cross_market_only_uses_latest_snapshots() -> None:
    """If two snapshots exist, ``compute_cross_market_opportunities`` must use
    the most recent of each. Inject an old expensive Skinport snap that would
    have killed the spread, then a fresh cheap one that revives it."""
    from datetime import datetime, timedelta

    with session_scope() as s:
        item = Item(game=Game.CS2.value, market_hash_name="X", name="X")
        s.add(item)
        s.flush()
        item_id = item.id

        s.add(
            PriceSnapshot(
                item_id=item_id,
                lowest_sell=10.00,
                median_sell=10.00,
                highest_buy=8.00,
                volume_24h=200,
            )
        )
        # Old Skinport snapshot — too cheap, would NOT yield a spread.
        s.add(
            ExternalSnapshot(
                item_id=item_id,
                market=MARKET_SKINPORT,
                lowest_sell=8.0,
                suggested_price=8.0,
                quantity=10,
                taken_at=datetime.utcnow() - timedelta(hours=1),
            )
        )
        # New Skinport snapshot — Steam→Skinport profitable.
        s.add(
            ExternalSnapshot(
                item_id=item_id,
                market=MARKET_SKINPORT,
                lowest_sell=15.0,
                suggested_price=15.0,
                quantity=10,
                taken_at=datetime.utcnow(),
            )
        )

    opps = compute_cross_market_opportunities(Game.CS2)
    assert any(o.direction == DIRECTION_STEAM_TO_SKINPORT for o in opps)
