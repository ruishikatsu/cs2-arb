from __future__ import annotations

import pytest

from cs2_arb.games import Game


def test_known_app_ids() -> None:
    assert Game.CS2.app_id == 730
    assert Game.RUST.app_id == 252490


def test_display_names() -> None:
    assert Game.CS2.display_name == "CS2"
    assert Game.RUST.display_name == "Rust"


def test_from_str_accepts_lowercase_and_mixed_case() -> None:
    assert Game.from_str("cs2") is Game.CS2
    assert Game.from_str("CS2") is Game.CS2
    assert Game.from_str(" Rust ") is Game.RUST


def test_from_str_rejects_unknown() -> None:
    with pytest.raises(ValueError, match="unknown game"):
        Game.from_str("dota2")


def test_enum_value_is_canonical_short_name() -> None:
    """The DB stores ``Game.value`` as a string, so the value must match the
    canonical lowercase short name we use on the CLI / in URLs."""
    assert Game.CS2.value == "cs2"
    assert Game.RUST.value == "rust"
