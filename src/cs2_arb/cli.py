"""Command-line interface."""

from __future__ import annotations

import asyncio
import logging

import typer
import uvicorn
from rich.console import Console
from rich.table import Table

from .arbitrage import Opportunity
from .config import get_settings
from .db import init_db, reset_db
from .games import Game
from .scanner import (
    compute_cross_market_opportunities,
    expire_stale_opportunities,
    pull_skinport,
    refresh_catalog,
    scan_items,
)
from .scheduler import run_forever

app = typer.Typer(add_completion=False, help="Multi-game / multi-market skin arbitrage scanner.")
console = Console()


def _configure_logging(verbose: bool) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


def _resolve_game(value: str | None) -> Game:
    """Pick the game from the CLI flag, falling back to ``CS2ARB_DEFAULT_GAME``."""
    raw = value or get_settings().default_game
    try:
        return Game.from_str(raw)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc


GameOption = typer.Option(
    None,
    "--game",
    "-g",
    help="Game to operate on (cs2 / rust). Defaults to CS2ARB_DEFAULT_GAME.",
)


@app.callback()
def _root(verbose: bool = typer.Option(False, "--verbose", "-v")) -> None:
    _configure_logging(verbose)


@app.command("init-db")
def init_db_cmd(
    reset: bool = typer.Option(
        False, "--reset", help="Drop and recreate all tables. Wipes data."
    ),
) -> None:
    """Create database tables. ``--reset`` rebuilds the schema from scratch."""
    if reset:
        reset_db()
        console.print("[yellow]Database reset: all tables recreated.[/yellow]")
    else:
        init_db()
        console.print("[green]Database initialised.[/green]")


@app.command("refresh-catalog")
def refresh_catalog_cmd(
    game: str | None = GameOption,
    max_items: int = typer.Option(0, help="Override max items (0 = use config)."),
) -> None:
    """Pull a game's catalog from Steam Market and upsert items."""
    target = _resolve_game(game)
    limit = max_items if max_items > 0 else None
    count = asyncio.run(refresh_catalog(target, max_items=limit))
    console.print(f"[green]Catalog refreshed for {target.display_name}: {count} items.[/green]")


@app.command()
def scan(
    game: str | None = GameOption,
    limit: int = typer.Option(0, help="Limit how many items to scan (0 = all active)."),
) -> None:
    """Scan active items for ``game``, persist Steam snapshots, surface
    Steam-only arbitrage opportunities."""
    target = _resolve_game(game)
    cap = limit if limit > 0 else None
    opportunities = asyncio.run(scan_items(target, limit=cap))
    expire_stale_opportunities()
    _print_opportunities(target, opportunities, title=f"Top Steam-only opportunities ({target.display_name})")


@app.command("pull-skinport")
def pull_skinport_cmd(game: str | None = GameOption) -> None:
    """Pull Skinport's full price feed for ``game`` and persist a snapshot
    per known item."""
    target = _resolve_game(game)
    count = asyncio.run(pull_skinport(target))
    console.print(
        f"[green]Skinport snapshot saved for {target.display_name}: {count} items.[/green]"
    )


@app.command("cross-market")
def cross_market_cmd(game: str | None = GameOption) -> None:
    """Recompute cross-market opportunities (Steam <-> Skinport) from the latest
    persisted snapshots. No HTTP calls are made — run ``scan`` and
    ``pull-skinport`` first."""
    target = _resolve_game(game)
    opportunities = compute_cross_market_opportunities(target)
    expire_stale_opportunities()
    _print_opportunities(
        target,
        opportunities,
        title=f"Top cross-market opportunities ({target.display_name})",
    )


@app.command()
def watch() -> None:
    """Run the scheduler forever (catalog + scan + Skinport pull + expiry)."""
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


def _print_opportunities(game: Game, opportunities: list[Opportunity], title: str) -> None:
    if not opportunities:
        console.print(f"[yellow]No {game.display_name} opportunities passed filters.[/yellow]")
        return

    table = Table(title=title)
    table.add_column("Item")
    table.add_column("Direction")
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
            opp.direction,
            f"${opp.buy_price:.2f}",
            f"${opp.sell_price:.2f}",
            f"${opp.seller_net:.2f}",
            f"${opp.profit:.2f}",
            f"{opp.spread_pct:.2f}",
            str(opp.volume_24h),
            f"{opp.score:.4f}",
        )
    console.print(table)


def main() -> None:
    app()


if __name__ == "__main__":
    main()
