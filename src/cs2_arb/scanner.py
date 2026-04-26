"""High-level orchestrator: refresh catalog, scan items, persist results."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .arbitrage import Opportunity, compute_opportunity
from .config import get_settings
from .db import ArbitrageOpportunity, Item, PriceSnapshot, init_db, session_scope
from .steam.catalog import iter_catalog
from .steam.client import SteamClient
from .steam.prices import PriceSnapshotData, fetch_price_snapshot

logger = logging.getLogger(__name__)


async def refresh_catalog(max_items: int | None = None) -> int:
    """Fetch the CS2 catalog and upsert into ``items``. Returns the number of rows touched."""
    init_db()
    touched = 0

    async with SteamClient() as client:
        async for entry in iter_catalog(client, max_items=max_items):
            with session_scope() as db:
                item = db.execute(
                    select(Item).where(Item.market_hash_name == entry.market_hash_name)
                ).scalar_one_or_none()
                if item is None:
                    item = Item(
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
    logger.info("catalog refresh upserted %d items", touched)
    return touched


def _select_items_to_scan(db: Session, limit: int) -> list[Item]:
    return list(
        db.execute(select(Item).where(Item.is_active.is_(True)).limit(limit))
        .scalars()
        .all()
    )


async def _scan_single(client: SteamClient, market_hash_name: str, name_id: str | None) -> PriceSnapshotData:
    try:
        return await fetch_price_snapshot(client, market_hash_name, name_id=name_id)
    except Exception as exc:
        logger.exception("scan failed for %s", market_hash_name)
        return PriceSnapshotData(market_hash_name, name_id, None, None, None, 0, error=str(exc))


async def scan_items(limit: int | None = None) -> list[Opportunity]:
    """Pull fresh prices for active items, persist snapshots, return live opportunities."""
    init_db()
    settings = get_settings()
    cap = limit if limit is not None else settings.max_items

    with session_scope() as db:
        items = _select_items_to_scan(db, cap)
        item_specs = [(item.id, item.market_hash_name, item.name_id) for item in items]

    if not item_specs:
        logger.info("no active items to scan; run refresh-catalog first")
        return []

    semaphore = asyncio.Semaphore(settings.concurrency)
    results: list[tuple[int, PriceSnapshotData]] = []

    async with SteamClient() as client:
        async def worker(item_id: int, hash_name: str, name_id: str | None) -> None:
            async with semaphore:
                snapshot = await _scan_single(client, hash_name, name_id)
                results.append((item_id, snapshot))

        await asyncio.gather(*(worker(iid, hn, nid) for iid, hn, nid in item_specs))

    return _persist_snapshots(results)


def _persist_snapshots(results: list[tuple[int, PriceSnapshotData]]) -> list[Opportunity]:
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
            if not _passes_filters(opp, settings.min_weekly_volume, settings.min_spread_pct,
                                   settings.min_profit_usd, settings.min_price, settings.max_price):
                continue
            db.add(
                ArbitrageOpportunity(
                    item_id=item_id,
                    buy_price=opp.buy_price,
                    sell_price=opp.sell_price,
                    seller_net=opp.seller_net,
                    profit=opp.profit,
                    spread_pct=opp.spread_pct,
                    score=opp.score,
                    volume_24h=opp.volume_24h,
                    status="open",
                )
            )
            opportunities.append(opp)

    opportunities.sort(key=lambda o: o.score, reverse=True)
    return opportunities


def _passes_filters(
    opp: Opportunity,
    min_weekly_volume: int,
    min_spread_pct: float,
    min_profit_usd: float,
    min_price: float,
    max_price: float,
) -> bool:
    weekly_estimate = opp.volume_24h * 7
    if weekly_estimate < min_weekly_volume:
        return False
    if opp.profit < min_profit_usd:
        return False
    if opp.spread_pct < min_spread_pct:
        return False
    return not (opp.buy_price < min_price or opp.buy_price > max_price)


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


__all__ = [
    "expire_stale_opportunities",
    "refresh_catalog",
    "scan_items",
]
