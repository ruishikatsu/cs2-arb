"""Helpers for parsing Steam Market response strings."""

from __future__ import annotations

import re

_PRICE_CLEAN_RE = re.compile(r"[^\d,.\s]")


def parse_price(value: object) -> float | None:
    """Parse a price string like ``"$1.23"``, ``"1,23 €"``, ``"1.234,56 ₽"`` to float."""
    if value is None:
        return None
    s = str(value).strip()
    if not s:
        return None

    s = _PRICE_CLEAN_RE.sub("", s).replace(" ", "")
    if not s:
        return None

    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        parts = s.split(",")
        s = "".join(parts) if len(parts) > 1 and len(parts[-1]) == 3 else s.replace(",", ".")
    elif "." in s:
        parts = s.split(".")
        if len(parts) > 1 and len(parts[-1]) == 3:
            s = "".join(parts)

    try:
        return float(s)
    except ValueError:
        return None


def parse_int(value: object, default: int = 0) -> int:
    parsed = parse_price(value)
    if parsed is None:
        return default
    return int(parsed)


_NAMEID_PATTERNS = [
    re.compile(r"Market_LoadOrderSpread\(\s*(\d+)\s*\)", re.IGNORECASE),
    re.compile(r"ItemActivityTicker\.Start\(\s*(\d+)\s*\)", re.IGNORECASE),
    re.compile(r"item_nameid[\"']?\s*[:=]\s*[\"']?(\d+)[\"']?", re.IGNORECASE),
    re.compile(r"Market_LoadItemOrderSpread\(\s*(\d+)\s*\)", re.IGNORECASE),
]


def parse_nameid_from_html(html: str) -> str | None:
    for pattern in _NAMEID_PATTERNS:
        match = pattern.search(html)
        if match:
            return match.group(1)
    return None


_RESTRICTION_MARKERS = (
    "The Market is unavailable for the following reason(s):",
    "Your account is limited",
    "valid Steam purchase",
    "does not have access to certain Steam features including the Steam Community Market",
)


def detect_market_restriction(html: str) -> bool:
    return any(marker in html for marker in _RESTRICTION_MARKERS)


__all__ = [
    "detect_market_restriction",
    "parse_int",
    "parse_nameid_from_html",
    "parse_price",
]
