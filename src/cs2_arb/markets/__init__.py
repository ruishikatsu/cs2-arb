"""External marketplace adapters (non-Steam).

Each adapter pulls public price data and produces ``ExternalQuote`` records,
which the scanner persists into the ``external_snapshots`` table.
"""

from .base import ExternalQuote

__all__ = ["ExternalQuote"]
