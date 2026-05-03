"""FastAPI dashboard for browsing opportunities and item history."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select

from ..db import (
    ArbitrageOpportunity,
    ExternalSnapshot,
    Item,
    PriceSnapshot,
    init_db,
    session_scope,
)
from ..games import Game

templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))

app = FastAPI(title="cs2-arb dashboard")


@app.on_event("startup")
def _startup() -> None:
    init_db()


def _enabled_games_view() -> list[dict[str, str]]:
    return [{"value": g.value, "display_name": g.display_name} for g in Game]


@app.get("/", response_class=HTMLResponse)
def index(
    request: Request,
    limit: int = 50,
    game: str | None = None,
    direction: str | None = None,
) -> HTMLResponse:
    """Top opportunities filtered by game and direction.

    * ``game`` — ``cs2`` / ``rust``; ``None`` means all games.
    * ``direction`` — ``steam_only`` / ``steam_to_skinport`` / ``skinport_to_steam``;
      ``None`` means all directions.
    """
    with session_scope() as db:
        stmt = (
            select(ArbitrageOpportunity, Item)
            .join(Item, Item.id == ArbitrageOpportunity.item_id)
            .where(ArbitrageOpportunity.status == "open")
        )
        if game:
            stmt = stmt.where(Item.game == game)
        if direction:
            stmt = stmt.where(ArbitrageOpportunity.direction == direction)
        stmt = stmt.order_by(ArbitrageOpportunity.score.desc()).limit(limit)

        rows = db.execute(stmt).all()
        opportunities = [
            {
                "name": item.market_hash_name,
                "game": item.game,
                "direction": opp.direction,
                "buy_market": opp.buy_market,
                "sell_market": opp.sell_market,
                "buy_price": opp.buy_price,
                "sell_price": opp.sell_price,
                "seller_net": opp.seller_net,
                "profit": opp.profit,
                "spread_pct": opp.spread_pct,
                "score": opp.score,
                "volume_24h": opp.volume_24h,
                "detected_at": opp.detected_at,
                "item_id": item.id,
            }
            for opp, item in rows
        ]
    return templates.TemplateResponse(
        request,
        "index.html",
        {
            "opportunities": opportunities,
            "games": _enabled_games_view(),
            "selected_game": game or "",
            "selected_direction": direction or "",
        },
    )


@app.get("/items/{item_id}", response_class=HTMLResponse)
def item_detail(request: Request, item_id: int, history: int = 200) -> HTMLResponse:
    with session_scope() as db:
        item = db.get(Item, item_id)
        if item is None:
            return HTMLResponse("Not found", status_code=404)
        snapshots = list(
            db.execute(
                select(PriceSnapshot)
                .where(PriceSnapshot.item_id == item_id)
                .order_by(PriceSnapshot.taken_at.desc())
                .limit(history)
            )
            .scalars()
            .all()
        )
        externals = list(
            db.execute(
                select(ExternalSnapshot)
                .where(ExternalSnapshot.item_id == item_id)
                .order_by(ExternalSnapshot.taken_at.desc())
                .limit(history)
            )
            .scalars()
            .all()
        )
        snapshot_rows = [
            {
                "taken_at": s.taken_at,
                "lowest_sell": s.lowest_sell,
                "highest_buy": s.highest_buy,
                "median_sell": s.median_sell,
                "volume_24h": s.volume_24h,
            }
            for s in snapshots
        ]
        external_rows = [
            {
                "market": s.market,
                "taken_at": s.taken_at,
                "lowest_sell": s.lowest_sell,
                "suggested_price": s.suggested_price,
                "quantity": s.quantity,
            }
            for s in externals
        ]
        try:
            game_obj = Game.from_str(item.game)
            app_id = game_obj.app_id
        except ValueError:
            app_id = 0
        item_view = {
            "id": item.id,
            "name": item.market_hash_name,
            "game": item.game,
            "app_id": app_id,
        }
    return templates.TemplateResponse(
        request,
        "item.html",
        {
            "item": item_view,
            "snapshots": snapshot_rows,
            "external_snapshots": external_rows,
        },
    )


__all__ = ["app"]
