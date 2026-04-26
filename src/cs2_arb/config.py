"""Runtime configuration loaded from environment / .env."""

from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All tunables for the scanner. Override via env vars or `.env`."""

    model_config = SettingsConfigDict(
        env_prefix="CS2ARB_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_id: int = 730
    currency: int = 1

    database_url: str = "sqlite:///arb.db"

    max_items: int = 10000
    # Steam silently caps `count` at ~10 on /market/search/render, so we use 10.
    catalog_page_size: int = 10

    min_weekly_volume: int = 100
    min_spread_pct: float = 1.0
    min_profit_usd: float = 0.10
    min_price: float = 0.50
    max_price: float = 200.0

    user_agent: str = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/123.0.0.0 Safari/537.36"
    )
    request_timeout: float = 25.0
    requests_per_minute: int = 18
    max_retries: int = 4
    concurrency: int = 4

    proxies: str = ""

    hot_refresh_seconds: int = 600
    full_refresh_seconds: int = 21600
    catalog_refresh_seconds: int = 86400

    dashboard_host: str = "127.0.0.1"
    dashboard_port: int = 8000

    def proxy_list(self) -> list[str]:
        return [p.strip() for p in self.proxies.split(",") if p.strip()]


_settings: Settings | None = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings


def reset_settings_cache() -> None:
    """Mostly used in tests."""
    global _settings
    _settings = None


__all__ = ["Settings", "get_settings", "reset_settings_cache"]
