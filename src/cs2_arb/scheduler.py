"""APScheduler runner that keeps prices and opportunities fresh."""

from __future__ import annotations

import asyncio
import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from .config import get_settings
from .scanner import expire_stale_opportunities, refresh_catalog, scan_items

logger = logging.getLogger(__name__)


async def run_forever() -> None:
    settings = get_settings()
    scheduler = AsyncIOScheduler()

    async def _refresh_catalog_job() -> None:
        try:
            count = await refresh_catalog()
            logger.info("scheduled catalog refresh: %s items", count)
        except Exception:
            logger.exception("catalog refresh failed")

    async def _scan_job() -> None:
        try:
            opps = await scan_items()
            logger.info("scheduled scan: %s opportunities", len(opps))
            expire_stale_opportunities()
        except Exception:
            logger.exception("scan failed")

    scheduler.add_job(
        _refresh_catalog_job, "interval", seconds=settings.catalog_refresh_seconds, id="catalog"
    )
    scheduler.add_job(
        _scan_job, "interval", seconds=settings.hot_refresh_seconds, id="scan"
    )

    scheduler.start()
    logger.info(
        "scheduler started: catalog every %ss, scan every %ss",
        settings.catalog_refresh_seconds,
        settings.hot_refresh_seconds,
    )

    # Kick off an immediate scan so we don't sit idle until the first interval.
    await _scan_job()

    try:
        while True:
            await asyncio.sleep(3600)
    except (KeyboardInterrupt, asyncio.CancelledError):
        scheduler.shutdown(wait=False)


__all__ = ["run_forever"]
