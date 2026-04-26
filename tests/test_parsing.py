from __future__ import annotations

from cs2_arb.parsing import (
    detect_market_restriction,
    parse_int,
    parse_nameid_from_html,
    parse_price,
)


def test_parse_price_variants() -> None:
    assert parse_price("$1.23") == 1.23
    assert parse_price("1,23 €") == 1.23
    assert parse_price("1.234,56 ₽") == 1234.56
    assert parse_price("1,234.56 USD") == 1234.56
    assert parse_price("") is None
    assert parse_price(None) is None


def test_parse_int_falls_back() -> None:
    assert parse_int("12,345") == 12345
    assert parse_int(None, default=7) == 7


def test_parse_nameid_from_html() -> None:
    html = """
    <html><body>
      <script>
        Market_LoadOrderSpread( 176321160 );
      </script>
    </body></html>
    """
    assert parse_nameid_from_html(html) == "176321160"


def test_detect_market_restriction() -> None:
    assert detect_market_restriction(
        "<p>The Market is unavailable for the following reason(s):</p>"
    )
    assert not detect_market_restriction("<p>All good.</p>")
