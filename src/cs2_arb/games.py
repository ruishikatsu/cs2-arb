"""Supported games. Each maps to a Steam appid."""

from __future__ import annotations

from enum import StrEnum


class Game(StrEnum):
    """Games we can scan. The string value is the canonical short name we use
    in the database, CLI flags, and URLs (``cs2``, ``rust``, ...).
    """

    CS2 = "cs2"
    RUST = "rust"

    @property
    def app_id(self) -> int:
        return _APP_IDS[self]

    @property
    def display_name(self) -> str:
        return _DISPLAY_NAMES[self]

    @classmethod
    def from_str(cls, value: str) -> Game:
        """Parse a CLI flag / config value. Raises ``ValueError`` on unknown."""
        normalised = value.strip().lower()
        for game in cls:
            if game.value == normalised:
                return game
        raise ValueError(
            f"unknown game {value!r} — supported: {', '.join(g.value for g in cls)}"
        )


_APP_IDS: dict[Game, int] = {
    Game.CS2: 730,
    Game.RUST: 252490,
}

_DISPLAY_NAMES: dict[Game, str] = {
    Game.CS2: "CS2",
    Game.RUST: "Rust",
}


__all__ = ["Game"]
