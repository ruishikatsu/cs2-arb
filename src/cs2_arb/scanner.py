"""High-level orchestrator: refresh catalog, scan items, persist results.

Multi-game aware: every persistence call is scoped to a ``Game`` so we never
mix CS2 and Rust items in the same query. Multi-market aware: Steam-only
opportunities are still produced via ``scan_items``, while ``pull_skinport``
fetches Skinport's price feed and ``compute_cross_market_opportunities``
joins the latest Steam + Skinport snapshots into cross-venue opportunities.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Iterable, Sequence
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .arbitrage import Opportunity, compute_cross_market, compute_opportunity
from .config import get_settings
from .db import (
    DIRECTION_STEAM_ONLY,
    MARKET_SKINPORT,
    ArbitrageOpportunity,
    ExternalSnapshot,
    Item,
    PriceSnapshot,
    init_db,
    session_scope,
)
from .games import Game
from .markets.skinport import MARKET_NAME as SKINPORT_MARKET
from .markets.skinport import fetch_skinport_quotes
from .steam.catalog import iter_catalog
from .steam.client import SteamClient
from .steam.prices import PriceSnapshotData, fetch_price_snapshot

logger = logging.getLogger(__name__)


async def refresh_catalog(game: Game, max_items: int | None = None) -> int:
    """Fetch the catalog for ``game`` from Steam and upsert into ``items``.

    Returns the number of catalog rows we touched.
    """
    init_db()
    touched = 0

    async with SteamClient() as client:
        async for entry in iter_catalog(client, game, max_items=max_items):
            with session_scope() as db:
                item = db.execute(
                    select(Item).where(
                        Item.game == game.value,
                        Item.market_hash_name == entry.market_hash_name,
                    )
                ).scalar_one_or_none()
                if item is None:
                    item = Item(
                        game=game.value,
                        market_hash_name=entry.market_hash_name,
                        name=entry.name,
                        is_active=True,
                    )
                    db.add(item)
                else:
                    item.name = entry.name
                    item.is_active = True
                    item.last_seen_at = datetime.utcnow()
            touched += 1
    logger.info("catalog refresh for %s upserted %d items", game.value, touched)
    return touched


def _select_items_to_scan(db: Session, game: Game, limit: int) -> list[Item]:
    return list(
        db.execute(
            select(Item)
            .where(Item.game == game.value, Item.is_active.is_(True))
            .limit(limit)
        )
        .scalars()
        .all()
    )


async def _scan_single(
    client: SteamClient, game: Game, market_hash_name: str, name_id: str | None
) -> PriceSnapshotData:
    try:
        return await fetch_price_snapshot(client, game, market_hash_name, name_id=name_id)
    except Exception as exc:
        logger.exception("scan failed for %s/%s", game.value, market_hash_name)
        return PriceSnapshotData(market_hash_name, name_id, None, None, None, 0, error=str(exc))


async def scan_items(game: Game, limit: int | None = None) -> list[Opportunity]:
    """Pull fresh Steam prices for active items in ``game``, persist snapshots,
    return live Steam-only opportunities."""
    init_db()
    settings = get_settings()
    cap = limit if limit is not None else settings.max_items

    with session_scope() as db:
        items = _select_items_to_scan(db, game, cap)
        item_specs = [(item.id, item.market_hash_name, item.name_id) for item in items]

    if not item_specs:
        logger.info("no active %s items to scan; run refresh-catalog first", game.value)
        return []

    semaphore = asyncio.Semaphore(settings.concurrency)
    results: list[tuple[int, PriceSnapshotData]] = []

    async with SteamClient() as client:
        async def worker(item_id: int, hash_name: str, name_id: str | None) -> None:
            async with semaphore:
                snapshot = await _scan_single(client, game, hash_name, name_id)
                results.append((item_id, snapshot))

        await asyncio.gather(*(worker(iid, hn, nid) for iid, hn, nid in item_specs))

    return _persist_steam_snapshots(results)


def _persist_steam_snapshots(
    results: Sequence[tuple[int, PriceSnapshotData]],
) -> list[Opportunity]:
    settings = get_settings()
    opportunities: list[Opportunity] = []
    with session_scope() as db:
        for item_id, snapshot in results:
            if snapshot.error and snapshot.lowest_sell is None and snapshot.highest_buy is None:
                continue

            item = db.get(Item, item_id)
            if item is None:
                continue

            if snapshot.name_id and not item.name_id:
                item.name_id = snapshot.name_id

            db.add(
                PriceSnapshot(
                    item_id=item_id,
                    lowest_sell=snapshot.lowest_sell,
                    median_sell=snapshot.median_sell,
                    highest_buy=snapshot.highest_buy,
                    volume_24h=snapshot.volume_24h,
                )
            )

            opp = compute_opportunity(
                snapshot.market_hash_name,
                snapshot.highest_buy,
                snapshot.lowest_sell,
                snapshot.volume_24h,
            )
            if opp is None:
                continue
            if not _passes_filters(
                opp,
                settings.min_weekly_volume,
                settings.min_spread_pct,
                settings.min_profit_usd,
                settings.min_price,
                settings.max_price,
            ):
                continue
            db.add(_opportunity_row(item_id, opp))
            opportunities.append(opp)

    opportunities.sort(key=lambda o: o.score, reverse=True)
    return opportunities


def _opportunity_row(item_id: int, opp: Opportunity) -> ArbitrageOpportunity:
    return ArbitrageOpportunity(
        item_id=item_id,
        direction=opp.direction,
        buy_market=opp.buy_market,
        sell_market=opp.sell_market,
        buy_price=opp.buy_price,
        sell_price=opp.sell_price,
        seller_net=opp.seller_net,
        profit=opp.profit,
        spread_pct=opp.spread_pct,
        score=opp.score,
        volume_24h=opp.volume_24h,
        status="open",
    )


def _passes_filters(
    opp: Opportunity,
    min_weekly_volume: int,
    min_spread_pct: float,
    min_profit_usd: float,
    min_price: float,
    max_price: float,
) -> bool:
    weekly_estimate = opp.volume_24h * 7
    if weekly_estimate < min_weekly_volume and opp.direction == DIRECTION_STEAM_ONLY:
        # Cross-market opportunities don't depend on Steam volume, so skip the
        # weekly-volume filter for them.
        return False
    if opp.profit < min_profit_usd:
        return False
    if opp.spread_pct < min_spread_pct:
        return False
    return not (opp.buy_price < min_price or opp.buy_price > max_price)


async def pull_skinport(game: Game) -> int:
    """Pull Skinport's full price feed for ``game`` and persist a snapshot per
    item we already know about. Returns the number of rows inserted.

    Items that exist on Skinport but not in our ``items`` table are ignored —
    we only need Skinport prices for the things we're already scanning on
    Steam, since cross-market opps require *both* sides.
    """
    init_db()
    quotes = await fetch_skinport_quotes(game)
    if not quotes:
        logger.warning("skinport returned no items for %s", game.value)
        return 0

    by_name = {q.market_hash_name: q for q in quotes}
    inserted = 0
    with session_scope() as db:
        items = list(
            db.execute(select(Item).where(Item.game == game.value)).scalars().all()
        )
        for item in items:
            quote = by_name.get(item.market_hash_name)
            if quote is None:
                continue
            db.add(
                ExternalSnapshot(
                    item_id=item.id,
                    market=SKINPORT_MARKET,
                    lowest_sell=quote.lowest_sell,
                    suggested_price=quote.suggested_price,
                    quantity=quote.quantity,
                )
            )
            inserted += 1
    logger.info("skinport pull for %s persisted %d snapshots", game.value, inserted)
    return inserted


def compute_cross_market_opportunities(game: Game) -> list[Opportunity]:
    """Join the most recent Steam + Skinport snapshot for every item in the
    given game and produce cross-market opportunities.

    Persists the surviving rows into ``arbitrage_opportunities`` (so the
    dashboard sees them) and returns them sorted by score.
    """
    settings = get_settings()
    opportunities: list[Opportunity] = []

    with session_scope() as db:
        items = list(
            db.execute(select(Item).where(Item.game == game.value)).scalars().all()
        )
        for item in items:
            steam = _latest_steam_snapshot(db, item.id)
            skinport = _latest_external_snapshot(db, item.id, MARKET_SKINPORT)
            if steam is None or skinport is None:
                continue
            opps = compute_cross_market(
                item.market_hash_name,
                steam_lowest_sell=steam.lowest_sell,
                steam_highest_buy=steam.highest_buy,
                skinport_lowest_sell=skinport.lowest_sell,
                skinport_seller_fee_pct=settings.skinport_seller_fee_pct,
                volume_24h=steam.volume_24h,
            )
            for opp in opps:
                if not _passes_filters(
                    opp,
                    settings.min_weekly_volume,
                    settings.min_spread_pct,
                    settings.min_profit_usd,
                    settings.min_price,
                    settings.max_price,
                ):
                    continue
                db.add(_opportunity_row(item.id, opp))
                opportunities.append(opp)

    opportunities.sort(key=lambda o: o.score, reverse=True)
    return opportunities


def _latest_steam_snapshot(db: Session, item_id: int) -> PriceSnapshot | None:
    return db.execute(
        select(PriceSnapshot)
        .where(PriceSnapshot.item_id == item_id)
        .order_by(PriceSnapshot.taken_at.desc())
        .limit(1)
    ).scalar_one_or_none()


def _latest_external_snapshot(
    db: Session, item_id: int, market: str
) -> ExternalSnapshot | None:
    return db.execute(
        select(ExternalSnapshot)
        .where(ExternalSnapshot.item_id == item_id, ExternalSnapshot.market == market)
        .order_by(ExternalSnapshot.taken_at.desc())
        .limit(1)
    ).scalar_one_or_none()


def expire_stale_opportunities(max_age_minutes: int = 60) -> int:
    """Mark older opportunities as expired so the dashboard only shows fresh ones."""
    cutoff = datetime.utcnow() - timedelta(minutes=max_age_minutes)
    with session_scope() as db:
        rows = db.execute(
            select(ArbitrageOpportunity).where(
                ArbitrageOpportunity.status == "open",
                ArbitrageOpportunity.detected_at < cutoff,
            )
        ).scalars().all()
        for row in rows:
            row.status = "expired"
        return len(rows)


def parse_games(values: Iterable[str]) -> list[Game]:
    """Resolve a list of game flags / config strings to ``Game`` enum members."""
    out: list[Game] = []
    seen: set[Game] = set()
    for value in values:
        game = Game.from_str(value)
        if game in seen:
            continue
        seen.add(game)
        out.append(game)
    return out


__all__ = [
    "compute_cross_market_opportunities",
    "expire_stale_opportunities",
    "parse_games",
    "pull_skinport",
    "refresh_catalog",
    "scan_items",
]
