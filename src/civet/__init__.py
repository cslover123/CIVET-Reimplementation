"""Public package surface for the CIVET course reimplementation.

This version exposes the contracts in :mod:`civet.types`. Canonical distance
is implemented in :mod:`civet.distance`. Exhaustive search lives in
:mod:`civet.baseline`. UPAA features live in :mod:`civet.upaa`. Squared lower
bounds live in :mod:`civet.bounds` and are not an index search. Nonempty
block summaries live in :mod:`civet.blocks`. SAX and invSAX live in
:mod:`civet.sax`. Compact envelopes live in :mod:`civet.envelopes`. Flat exact search
lives in :mod:`civet.search`. A static USI tree lives in :mod:`civet.usi`.
Trusted USI search is available through ``civet.search.exact_search``.
"""

from __future__ import annotations

from civet.types import (
    BoundBox,
    CandidateID,
    IndexConfig,
    IndexMode,
    LengthRange,
    Match,
    MemoryBudgetExceeded,
    NumericalError,
    QueryCache,
    SearchConfig,
    SearchResult,
    SearchStats,
    SeriesRecord,
    SeriesStore,
    validate_config,
)

__version__ = "0.0.1"

__all__ = [
    "BoundBox",
    "CandidateID",
    "IndexConfig",
    "IndexMode",
    "LengthRange",
    "Match",
    "MemoryBudgetExceeded",
    "NumericalError",
    "QueryCache",
    "SearchConfig",
    "SearchResult",
    "SearchStats",
    "SeriesRecord",
    "SeriesStore",
    "__version__",
    "validate_config",
]
