"""FastAPI dashboard for browsing opportunities and item history."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select

from ..db import ArbitrageOpportunity, Item, PriceSnapshot, init_db, session_scope

app = FastAPI(title="cs2-arb dashboard")
templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))


@app.on_event("startup")
def _startup() -> None:
    init_db()


@app.get("/", response_class=HTMLResponse)
def index(request: Request, limit: int = 50) -> HTMLResponse:
    with session_scope() as db:
        rows = (
            db.execute(
                select(ArbitrageOpportunity, Item)
                .join(Item, Item.id == ArbitrageOpportunity.item_id)
                .where(ArbitrageOpportunity.status == "open")
                .order_by(ArbitrageOpportunity.score.desc())
                .limit(limit)
            )
            .all()
        )
        opportunities = [
            {
                "name": item.market_hash_name,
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
        request, "index.html", {"opportunities": opportunities}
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
        item_view = {"id": item.id, "name": item.market_hash_name}
    return templates.TemplateResponse(
        request, "item.html", {"item": item_view, "snapshots": snapshot_rows}
    )


__all__ = ["app"]
