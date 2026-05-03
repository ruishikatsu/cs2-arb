"""Database models and session factory."""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    create_engine,
    func,
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    Session,
    mapped_column,
    relationship,
    sessionmaker,
)

from .config import get_settings

# Direction tags for ArbitrageOpportunity. We keep them as plain strings to
# avoid a SQL ENUM (and the migration headaches that come with adding values).
DIRECTION_STEAM_ONLY = "steam_only"
DIRECTION_STEAM_TO_SKINPORT = "steam_to_skinport"
DIRECTION_SKINPORT_TO_STEAM = "skinport_to_steam"

MARKET_STEAM = "steam"
MARKET_SKINPORT = "skinport"


class Base(DeclarativeBase):
    pass


class Item(Base):
    __tablename__ = "items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    game: Mapped[str] = mapped_column(String(16), index=True)
    market_hash_name: Mapped[str] = mapped_column(String(255), index=True)
    name: Mapped[str] = mapped_column(String(255))
    name_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )

    snapshots: Mapped[list[PriceSnapshot]] = relationship(back_populates="item")
    opportunities: Mapped[list[ArbitrageOpportunity]] = relationship(back_populates="item")
    external_snapshots: Mapped[list[ExternalSnapshot]] = relationship(back_populates="item")

    __table_args__ = (
        UniqueConstraint("game", "market_hash_name", name="uq_items_game_hash"),
    )


class PriceSnapshot(Base):
    """Steam-specific snapshot. Has fields that only Steam exposes
    (highest_buy, median_sell, volume_24h)."""

    __tablename__ = "price_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), index=True)
    taken_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)

    lowest_sell: Mapped[float | None] = mapped_column(Float, nullable=True)
    median_sell: Mapped[float | None] = mapped_column(Float, nullable=True)
    highest_buy: Mapped[float | None] = mapped_column(Float, nullable=True)
    volume_24h: Mapped[int] = mapped_column(Integer, default=0)

    item: Mapped[Item] = relationship(back_populates="snapshots")

    __table_args__ = (Index("ix_snapshot_item_time", "item_id", "taken_at"),)


class ExternalSnapshot(Base):
    """Snapshot from a non-Steam marketplace (Skinport, CSFloat, ...).

    Kept in a separate table from ``PriceSnapshot`` because external markets
    have a much simpler shape — typically just ``min_price`` and ``quantity``.
    """

    __tablename__ = "external_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), index=True)
    market: Mapped[str] = mapped_column(String(32), index=True)
    taken_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)

    lowest_sell: Mapped[float | None] = mapped_column(Float, nullable=True)
    suggested_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    quantity: Mapped[int] = mapped_column(Integer, default=0)

    item: Mapped[Item] = relationship(back_populates="external_snapshots")

    __table_args__ = (
        Index("ix_external_snap_market_time", "market", "taken_at"),
        Index("ix_external_snap_item_market", "item_id", "market"),
    )


class ArbitrageOpportunity(Base):
    __tablename__ = "arbitrage_opportunities"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), index=True)
    detected_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)

    direction: Mapped[str] = mapped_column(String(32), index=True, default=DIRECTION_STEAM_ONLY)
    buy_market: Mapped[str] = mapped_column(String(16), default=MARKET_STEAM)
    sell_market: Mapped[str] = mapped_column(String(16), default=MARKET_STEAM)

    buy_price: Mapped[float] = mapped_column(Float)
    sell_price: Mapped[float] = mapped_column(Float)
    seller_net: Mapped[float] = mapped_column(Float)
    profit: Mapped[float] = mapped_column(Float, index=True)
    spread_pct: Mapped[float] = mapped_column(Float, index=True)
    score: Mapped[float] = mapped_column(Float, index=True)
    volume_24h: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default="open")

    item: Mapped[Item] = relationship(back_populates="opportunities")


class RequestLog(Base):
    __tablename__ = "request_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)
    endpoint: Mapped[str] = mapped_column(String(64), index=True)
    status_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error: Mapped[str | None] = mapped_column(String(255), nullable=True)
    elapsed_ms: Mapped[int] = mapped_column(Integer, default=0)
    proxy: Mapped[str | None] = mapped_column(String(255), nullable=True)


_engine: Engine | None = None
_SessionLocal: sessionmaker[Session] | None = None


def get_engine() -> Engine:
    global _engine, _SessionLocal
    if _engine is None:
        settings = get_settings()
        connect_args = (
            {"check_same_thread": False}
            if settings.database_url.startswith("sqlite")
            else {}
        )
        _engine = create_engine(settings.database_url, future=True, connect_args=connect_args)
        _SessionLocal = sessionmaker(_engine, expire_on_commit=False, future=True)
    return _engine


def init_db() -> None:
    """Create all tables. For local SQLite this is fine; for postgres prefer Alembic."""
    engine = get_engine()
    Base.metadata.create_all(engine)


def reset_db() -> None:
    """Drop and recreate all tables. Wipes data — used by ``init-db --reset``."""
    engine = get_engine()
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)


@contextmanager
def session_scope() -> Generator[Session, None, None]:
    get_engine()
    assert _SessionLocal is not None
    session = _SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


__all__ = [
    "DIRECTION_SKINPORT_TO_STEAM",
    "DIRECTION_STEAM_ONLY",
    "DIRECTION_STEAM_TO_SKINPORT",
    "MARKET_SKINPORT",
    "MARKET_STEAM",
    "ArbitrageOpportunity",
    "Base",
    "ExternalSnapshot",
    "Item",
    "PriceSnapshot",
    "RequestLog",
    "get_engine",
    "init_db",
    "reset_db",
    "session_scope",
]
