# cs2-arb

Async scanner that watches Steam Community Market for CS2 skins where the
**highest buy order + 1¢** is significantly below **lowest sell − fees** —
the classic "auto-buy ↔ market sell" spread. Snapshots are written to a local
SQLite database, opportunities are surfaced via CLI and a tiny FastAPI
dashboard, and a built-in scheduler keeps everything fresh.

> Single-source-of-truth for fee math: this project re-implements Valve's
> exact iterative fee formula (`CalculateFeeAmount`), so quoted profit numbers
> match what you actually see on the listing page — no flat 13% approximation.

## Features

- Async `httpx` client with per-IP rate limiting (default 18 rpm) and optional
  HTTP/SOCKS proxy rotation.
- Catalog auto-refresh from `/market/search/render/` — no manual `items.json`.
- `priceoverview` + `itemordershistogram` fetched in parallel under a
  configurable concurrency limit.
- SQLite storage: `items`, `price_snapshots`, `arbitrage_opportunities`,
  `request_log`. History is preserved across runs.
- APScheduler-driven `watch` loop (catalog daily, prices every ~10 min by
  default).
- FastAPI dashboard at `http://127.0.0.1:8000` with sortable opportunities and
  per-item price history.
- Strict typing (`mypy --strict`), `ruff` lint, `pytest` with mocked Steam
  responses via `respx`.

## Quickstart

```bash
# 1. Install (uses uv; pip works equally well)
uv sync --all-extras

# 2. Configure
cp .env.example .env
# edit values you care about — at minimum CS2ARB_MIN_WEEKLY_VOLUME

# 3. Build the database and pull the catalog (~10k items)
uv run cs2-arb init-db
uv run cs2-arb refresh-catalog

# 4. Scan once and print the top 25
uv run cs2-arb scan

# 5. Or run continuously
uv run cs2-arb watch

# 6. Browse opportunities in the UI
uv run cs2-arb dashboard
```

If you don't use `uv`, swap `uv run` for `python -m`:

```bash
python -m venv .venv
source .venv/bin/activate           # on Windows: .venv\Scripts\activate
pip install -e ".[dev]"
cs2-arb init-db
cs2-arb refresh-catalog
cs2-arb scan
```

## How it values an opportunity

For every active item we compute, in cents:

```
buy_price  = highest_buy_order + 0.01
sell_price = lowest_sell * 0.995          # defensive undercut buffer
seller_net = sell_price - steam_fee - publisher_fee   # exact Valve formula
profit     = seller_net - buy_price
spread_%   = profit / buy_price * 100
score      = profit*0.7 + spread_%*0.2 + min(volume_24h/100, 1)*0.1
```

Items only become opportunities if they pass the configurable filters:
weekly volume, minimum profit, minimum spread %, and a price band.

## Proxy rotation

Set `CS2ARB_PROXIES` to a comma-separated list of HTTP/SOCKS URLs:

```env
CS2ARB_PROXIES=http://user:pass@proxy1:8080,socks5://proxy2:1080
CS2ARB_REQUESTS_PER_MINUTE=18
```

Each proxy gets its own rate-limit bucket, so total throughput is
`requests_per_minute * len(proxies)`. With 3 GB/month of proxy traffic and the
default 10k-item catalog, a full price refresh costs roughly 30 MB — that's
about 100 full sweeps per month before you hit the cap.

## Layout

```
src/cs2_arb/
├── arbitrage.py      # spread + scoring math
├── cli.py            # Typer CLI: init-db, refresh-catalog, scan, watch, dashboard
├── config.py         # pydantic-settings; reads env / .env
├── dashboard/        # FastAPI + Jinja2 UI
├── db.py             # SQLAlchemy models, session_scope()
├── fees.py           # Valve's exact CalculateFeeAmount, in integer cents
├── parsing.py        # price/nameid/restriction parsing helpers
├── scanner.py        # high-level orchestrator
├── scheduler.py      # APScheduler runner for `watch`
└── steam/
    ├── catalog.py    # /market/search/render/?norender=1
    ├── client.py     # async httpx wrapper, rate limit, proxy pool
    └── prices.py     # priceoverview + itemordershistogram + nameid
```

## Development

```bash
uv run ruff check .
uv run mypy src
uv run pytest
```

## Roadmap (intentionally not in MVP)

- Adapters for Skinport / CSFloat (interfaces are sketched but not wired).
- Telegram/Discord notifier for fresh opportunities.
- Inventory module that closes the loop with a real Steam account.

PRs welcome — but always remember the 7-day Steam trade hold and that
"profit" on paper isn't profit until you've actually sold the item.
