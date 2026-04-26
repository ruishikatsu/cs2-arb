"""Command-line interface."""

from __future__ import annotations

import asyncio
import logging

import typer
import uvicorn
from rich.console import Console
from rich.table import Table

from .config import get_settings
from .db import init_db
from .scanner import expire_stale_opportunities, refresh_catalog, scan_items
from .scheduler import run_forever

app = typer.Typer(add_completion=False, help="CS2 skin arbitrage scanner.")
console = Console()


def _configure_logging(verbose: bool) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


@app.callback()
def _root(verbose: bool = typer.Option(False, "--verbose", "-v")) -> None:
    _configure_logging(verbose)


@app.command("init-db")
def init_db_cmd() -> None:
    """Create database tables."""
    init_db()
    console.print("[green]Database initialised.[/green]")


@app.command("refresh-catalog")
def refresh_catalog_cmd(
    max_items: int = typer.Option(0, help="Override max items (0 = use config)."),
) -> None:
    """Pull the CS2 catalog from Steam Market and upsert items."""
    limit = max_items if max_items > 0 else None
    count = asyncio.run(refresh_catalog(max_items=limit))
    console.print(f"[green]Catalog refreshed: {count} items.[/green]")


@app.command()
def scan(limit: int = typer.Option(0, help="Limit how many items to scan (0 = all active).")) -> None:
    """Scan active items, persist price snapshots, surface arbitrage opportunities."""
    cap = limit if limit > 0 else None
    opportunities = asyncio.run(scan_items(limit=cap))
    expire_stale_opportunities()

    if not opportunities:
        console.print("[yellow]No opportunities passed filters.[/yellow]")
        return

    table = Table(title="Top opportunities")
    table.add_column("Item")
    table.add_column("Buy", justify="right")
    table.add_column("Sell", justify="right")
    table.add_column("Net", justify="right")
    table.add_column("Profit", justify="right", style="green")
    table.add_column("Spread %", justify="right")
    table.add_column("24h vol", justify="right")
    table.add_column("Score", justify="right")

    for opp in opportunities[:25]:
        table.add_row(
            opp.market_hash_name,
            f"${opp.buy_price:.2f}",
            f"${opp.sell_price:.2f}",
            f"${opp.seller_net:.2f}",
            f"${opp.profit:.2f}",
            f"{opp.spread_pct:.2f}",
            str(opp.volume_24h),
            f"{opp.score:.4f}",
        )
    console.print(table)


@app.command()
def watch() -> None:
    """Run the scheduler forever (catalog + scan + expiry)."""
    asyncio.run(run_forever())


@app.command()
def dashboard(
    host: str | None = typer.Option(None, help="Bind host (default from config)."),
    port: int | None = typer.Option(None, help="Bind port (default from config)."),
) -> None:
    """Launch the FastAPI dashboard at /."""
    settings = get_settings()
    uvicorn.run(
        "cs2_arb.dashboard.app:app",
        host=host or settings.dashboard_host,
        port=port or settings.dashboard_port,
        reload=False,
    )


def main() -> None:
    app()


if __name__ == "__main__":
    main()
