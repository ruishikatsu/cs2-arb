"""APScheduler runner that keeps prices and opportunities fresh.

Runs three recurring jobs per enabled game:

* ``catalog:<game>`` — refresh the Steam catalog
* ``scan:<game>`` — Steam price snapshots + Steam-only opportunities
* ``skinport:<game>`` — Skinport price snapshots (if enabled)

Plus a global cross-market job that joins the latest Steam + Skinport
snapshots into cross-venue opportunities.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from .config import get_settings
from .games import Game
from .scanner import (
    compute_cross_market_opportunities,
    expire_stale_opportunities,
    pull_skinport,
    refresh_catalog,
    scan_items,
)

logger = logging.getLogger(__name__)


async def run_forever() -> None:
    settings = get_settings()
    scheduler = AsyncIOScheduler()

    games: list[Game] = []
    for raw in settings.enabled_games_list():
        try:
            games.append(Game.from_str(raw))
        except ValueError:
            logger.warning("ignoring unknown game in CS2ARB_ENABLED_GAMES: %s", raw)
    if not games:
        games = [Game.from_str(settings.default_game)]

    for game in games:
        scheduler.add_job(
            _wrap(_refresh_catalog_job, game),
            "interval",
            seconds=settings.catalog_refresh_seconds,
            id=f"catalog:{game.value}",
        )
        scheduler.add_job(
            _wrap(_scan_job, game),
            "interval",
            seconds=settings.hot_refresh_seconds,
            id=f"scan:{game.value}",
        )
        if settings.skinport_enabled:
            scheduler.add_job(
                _wrap(_skinport_job, game),
                "interval",
                seconds=settings.skinport_pull_seconds,
                id=f"skinport:{game.value}",
            )
            scheduler.add_job(
                _wrap(_cross_market_job, game),
                "interval",
                seconds=settings.hot_refresh_seconds,
                id=f"cross-market:{game.value}",
            )

    scheduler.start()
    logger.info(
        "scheduler started for %s (catalog %ss, scan %ss, skinport %ss)",
        ",".join(g.value for g in games),
        settings.catalog_refresh_seconds,
        settings.hot_refresh_seconds,
        settings.skinport_pull_seconds,
    )

    # Kick off an immediate scan per game so we don't sit idle until the first interval.
    for game in games:
        await _scan_job(game)
        if settings.skinport_enabled:
            try:
                await _skinport_job(game)
                await _cross_market_job(game)
            except Exception:
                logger.exception("initial skinport pass failed for %s", game.value)

    try:
        while True:
            await asyncio.sleep(3600)
    except (KeyboardInterrupt, asyncio.CancelledError):
        scheduler.shutdown(wait=False)


_GameJob = Callable[[Game], Awaitable[None]]
_NoArgJob = Callable[[], Awaitable[None]]


def _wrap(fn: _GameJob, game: Game) -> _NoArgJob:
    """Bind ``game`` to a job function so APScheduler can register it without args."""

    async def runner() -> None:
        try:
            await fn(game)
        except Exception:
            logger.exception("scheduled job failed for %s", game.value)

    return runner


async def _refresh_catalog_job(game: Game) -> None:
    count = await refresh_catalog(game)
    logger.info("scheduled catalog refresh (%s): %s items", game.value, count)


async def _scan_job(game: Game) -> None:
    opps = await scan_items(game)
    logger.info("scheduled scan (%s): %s steam-only opportunities", game.value, len(opps))
    expire_stale_opportunities()


async def _skinport_job(game: Game) -> None:
    count = await pull_skinport(game)
    logger.info("scheduled skinport pull (%s): %s snapshots", game.value, count)


async def _cross_market_job(game: Game) -> None:
    opps = compute_cross_market_opportunities(game)
    logger.info(
        "scheduled cross-market join (%s): %s opportunities", game.value, len(opps)
    )


__all__ = ["run_forever"]
