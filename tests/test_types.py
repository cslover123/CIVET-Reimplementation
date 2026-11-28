"""API-001: frozen contracts from PROJECT_SPEC §11 and Paper Problem 1.

These tests check validation and immutability only. They do not define a distance.
"""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from types import MappingProxyType

import pytest

import numpy as np

from civet.types import (
    MAX_INDEX_LENGTH,
    MAX_QUERY_LENGTH,
    MIN_LENGTH,
    BoundBox,
    CandidateID,
    IndexConfig,
    IndexMode,
    LengthRange,
    Match,
    QueryCache,
    SearchConfig,
    SearchResult,
    SearchStats,
    SeriesRecord,
    SeriesStore,
    validate_config,
)


def _series(series_id: int, values: list[float]) -> SeriesRecord:
    return SeriesRecord(series_id, np.asarray(values, dtype=np.float64))


def _cache_for_lengths_2_3() -> QueryCache:
    lengths = LengthRange(2, 3)
    z_by_length = (
        np.array([0.0, 0.0], dtype=np.float64),
        np.array([-1.0, 0.0, 1.0], dtype=np.float64),
    )
    lower = np.array([[-0.5], [-1.0]], dtype=np.float64)
    upper = np.array([[0.5], [1.0]], dtype=np.float64)
    box = BoundBox(
        np.array([-1.0], dtype=np.float64),
        np.array([1.0], dtype=np.float64),
    )
    return QueryCache(z_by_length, lower, upper, box, lengths)


def test_index_and_search_defaults_match_section_16() -> None:
    index = IndexConfig(LengthRange(32, 64))
    search = SearchConfig()
    assert index.m == 8
    assert index.W == 8
    assert index.H == 8
    assert index.ws == 4
    assert index.sax_bits == 8
    assert index.leaf_capacity == 64
    assert index.lengths.r == 33
    assert search.k == 1
    assert search.max_visit == 5
    assert search.method == "usi"
    assert search.certified_pruning is True
    assert search.enhanced_filter is False
    assert validate_config(index) is None
    assert validate_config(search) is None


def test_equal_index_configs_match_and_differing_ranges_do_not() -> None:
    built = IndexConfig(LengthRange(32, 64))
    same = IndexConfig(LengthRange(32, 64), m=8, W=8, H=8, ws=4, sax_bits=8, leaf_capacity=64)
    other = IndexConfig(LengthRange(32, 96))
    assert built == same
    assert built != other


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"lo": 1, "hi": 8}, "lo"),
        ({"lo": 8, "hi": 4}, "greater"),
        ({"lo": 2, "hi": MAX_INDEX_LENGTH + 1}, "hi"),
        ({"lo": True, "hi": 4}, "lo"),
    ],
)
def test_length_range_rejects_domain_violations(kwargs: dict[str, object], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        LengthRange(**kwargs)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"m": 0},
        {"m": 33},
        {"W": 0},
        {"H": -1},
        {"ws": True},
        {"sax_bits": 0},
        {"sax_bits": 9},
        {"leaf_capacity": 0},
    ],
)
def test_index_config_rejects_invalid_fields(kwargs: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        IndexConfig(LengthRange(32, 64), **kwargs)  # type: ignore[arg-type]


def test_segment_count_may_equal_minimum_length() -> None:
    config = IndexConfig(LengthRange(MIN_LENGTH, 4), m=MIN_LENGTH)
    assert config.m == MIN_LENGTH


@pytest.mark.parametrize(
    "kwargs",
    [
        {"k": 0},
        {"k": True},
        {"max_visit": -1},
        {"method": "exhaustive"},
        {"method": "USI"},
        {"certified_pruning": 1},
        {"enhanced_filter": 0},
    ],
)
def test_search_config_rejects_invalid_fields(kwargs: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        SearchConfig(**kwargs)  # type: ignore[arg-type]


def test_unlimited_seed_is_none_and_zero_means_flat() -> None:
    assert SearchConfig(max_visit=None).max_visit is None
    assert SearchConfig(max_visit=0).max_visit == 0


def test_index_mode_is_stored_as_its_spec_string() -> None:
    config = SearchConfig(method=IndexMode.ENVELOPE)
    assert config.method == "envelope"
    assert type(config.method) is str


def test_validate_config_rejects_unrelated_objects() -> None:
    with pytest.raises(ValueError, match="IndexConfig or SearchConfig"):
        validate_config(LengthRange(2, 4))
    with pytest.raises(ValueError, match="IndexConfig or SearchConfig"):
        validate_config(object())


def test_configs_and_identifiers_are_frozen() -> None:
    candidate = CandidateID(1, 0, 2)
    match = Match(0.0, 1, 0, 2)
    config = IndexConfig(LengthRange(32, 64))
    with pytest.raises(FrozenInstanceError):
        candidate.start = 1  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        match.distance = 1.0  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        config.m = 4  # type: ignore[misc]


def test_problem1_tie_orders_equal_distances_by_identifier() -> None:
    """Paper Problem 1 only requires the distance inequality.

    §7.7 adds a deterministic total order for equal canonical distances.
    """
    farther = Match(1.0, 0, 0, 2)
    low_id = Match(0.5, 0, 4, 3)
    high_id = Match(0.5, 1, 0, 2)
    assert low_id.key == (0.5, 0, 4, 3)
    assert low_id < high_id < farther
    assert sorted((farther, high_id, low_id)) == [low_id, high_id, farther]


def test_candidate_identity_is_zero_based_and_bounded() -> None:
    identifier = CandidateID(series_id=np.int64(7), start=np.int64(0), length=np.int64(512))
    assert identifier.as_tuple() == (7, 0, 512)
    assert type(identifier.series_id) is int
    with pytest.raises(ValueError):
        CandidateID(0, -1, 2)
    with pytest.raises(ValueError):
        CandidateID(0, 0, 1)
    with pytest.raises(ValueError):
        CandidateID(0, 0, MAX_INDEX_LENGTH + 1)


@pytest.mark.parametrize("distance", [float("nan"), float("inf"), -0.1, True, 1])
def test_match_rejects_non_finite_negative_or_non_float_distance(distance: object) -> None:
    with pytest.raises(ValueError):
        Match(distance, 0, 0, 2)  # type: ignore[arg-type]


def test_search_stats_require_a_complete_terminal_partition() -> None:
    stats = SearchStats(total_candidates=4, exact_evaluated=1, pruned_env=2, pruned_node=1)
    assert stats.pruned_candidates == 3
    assert stats.pruning_ratio == pytest.approx(0.75)
    assert SearchStats().pruning_ratio is None
    with pytest.raises(ValueError, match="terminal dispositions"):
        SearchStats(total_candidates=2, exact_evaluated=1, pruned_env=2)
    with pytest.raises(ValueError):
        SearchStats(total_candidates=0, bound_calls=-1)


def test_search_result_requires_strict_key_order_and_unique_ids() -> None:
    stats = SearchStats(total_candidates=1, exact_evaluated=1)
    first = Match(0.0, 0, 0, 2)
    second = Match(1.0, 0, 1, 2)
    result = SearchResult((first, second), stats, True)
    assert result.is_exact is True
    with pytest.raises(ValueError, match="strictly ordered"):
        SearchResult((second, first), stats, True)
    with pytest.raises(ValueError, match="duplicate"):
        SearchResult((first, Match(0.25, 0, 0, 2)), stats, False)
    with pytest.raises(ValueError):
        SearchResult((first,), stats, 1)  # type: ignore[arg-type]


def test_store_accepts_empty_collection_and_short_series() -> None:
    empty = SeriesStore(())
    assert tuple(empty) == ()
    short = SeriesStore((_series(3, [1.0]),))
    assert short[0].values.shape == (1,)
    assert len(short[0].values) < MIN_LENGTH


def test_store_rejects_unsorted_duplicate_empty_and_nonfinite_records() -> None:
    with pytest.raises(ValueError, match="strictly increasing"):
        SeriesStore((_series(1, [1.0, 2.0]), _series(0, [3.0, 4.0])))
    with pytest.raises(ValueError, match="strictly increasing"):
        SeriesStore((_series(1, [1.0, 2.0]), _series(1, [3.0, 4.0])))
    with pytest.raises(ValueError, match="non-empty"):
        SeriesRecord(0, np.array([], dtype=np.float64))
    with pytest.raises(ValueError, match="finite"):
        _series(0, [1.0, float("nan")])
    with pytest.raises(ValueError, match="float64"):
        SeriesRecord(0, np.array([1.0, 2.0], dtype=np.float32))


def test_store_rejects_noncontiguous_input_and_locks_its_copy() -> None:
    base = np.arange(6, dtype=np.float64)
    view = base[::2]
    assert view.flags.c_contiguous is False
    with pytest.raises(ValueError, match="C-contiguous"):
        SeriesRecord(0, view)
    record = _series(0, [1.0, 2.0])
    with pytest.raises(ValueError):
        record.values[0] = 9.0
    with pytest.raises(TypeError):
        record.metadata["unit"] = "kW"  # type: ignore[index]


def test_metadata_is_a_read_only_copy() -> None:
    raw = {"channel": "Global_active_power"}
    record = SeriesRecord(0, np.array([1.0, 2.0], dtype=np.float64), raw)
    raw["channel"] = "changed-after-construction"
    assert record.metadata["channel"] == "Global_active_power"


def test_series_values_are_a_bytes_snapshot() -> None:
    source = np.array([1.0, 2.0, 3.0], dtype=np.float64)
    writeable = source.flags.writeable
    record = SeriesRecord(0, source)
    source[0] = 99.0
    assert source.flags.writeable is writeable
    assert record.values.tolist() == [1.0, 2.0, 3.0]
    assert np.shares_memory(record.values, source) is False
    assert isinstance(record.values.base, bytes)
    with pytest.raises(ValueError):
        record.values.setflags(write=True)


def test_mapping_proxy_metadata_is_snapshotted() -> None:
    source = {"unit": "kW"}
    record = SeriesRecord(0, np.array([1.0, 2.0], dtype=np.float64), MappingProxyType(source))
    source["unit"] = "W"
    assert record.metadata["unit"] == "kW"
    with pytest.raises(TypeError):
        record.metadata["unit"] = "V"  # type: ignore[index]


def test_query_cache_checks_shapes_and_coverage_without_computing_upaa() -> None:
    cache = _cache_for_lengths_2_3()
    assert cache.z_by_length[0].shape == (2,)
    assert cache.z_by_length[1].shape == (3,)
    assert cache.lower_by_length.shape == (2, 1)
    assert cache.box == BoundBox(np.array([-1.0]), np.array([1.0]))
    lengths = LengthRange(2, 3)
    z_by_length = (
        np.array([0.0, 0.0], dtype=np.float64),
        np.array([0.0, 0.0], dtype=np.float64),
    )
    lower = np.zeros((2, 1), dtype=np.float64)
    upper = np.ones((2, 1), dtype=np.float64)
    with pytest.raises(ValueError, match="length 3"):
        QueryCache(z_by_length, lower, upper, cache.box, lengths)
    narrow = BoundBox(np.array([0.0]), np.array([0.0]))
    with pytest.raises(ValueError, match="cover"):
        QueryCache(cache.z_by_length, lower, upper, narrow, lengths)


def test_bound_box_rejects_inverted_and_nonfinite_endpoints() -> None:
    with pytest.raises(ValueError, match="componentwise"):
        BoundBox(np.array([1.0]), np.array([0.0]))
    with pytest.raises(ValueError, match="finite"):
        BoundBox(np.array([0.0]), np.array([float("inf")]))


def test_query_length_cap_constant_is_the_section_7_limit() -> None:
    assert MAX_QUERY_LENGTH == 4096


def test_bound_box_bytes_snapshot_rejects_reopened_writes() -> None:
    lower = np.array([-1.0, 0.0], dtype=np.float64)
    upper = np.array([1.0, 2.0], dtype=np.float64)
    original = lower.copy()
    writeable = bool(lower.flags.writeable)
    box = BoundBox(lower, upper)
    lower[0] = 9.0
    assert lower.flags.writeable is writeable
    assert np.array_equal(box.lower, original)
    assert np.shares_memory(box.lower, lower) is False
    assert np.shares_memory(box.upper, upper) is False
    assert box.lower.flags.writeable is False
    assert isinstance(box.lower.base, bytes)
    with pytest.raises(ValueError):
        box.lower.setflags(write=True)
    with pytest.raises(ValueError):
        box.lower[0] = 0.0


def test_query_cache_owns_an_independent_box_snapshot() -> None:
    lengths = LengthRange(2, 3)
    z_source = (
        np.array([0.0, 0.0], dtype=np.float64),
        np.array([-1.0, 0.0, 1.0], dtype=np.float64),
    )
    lower = np.array([[-0.5], [-1.0]], dtype=np.float64)
    upper = np.array([[0.5], [1.0]], dtype=np.float64)
    original_box = BoundBox(np.array([-1.0]), np.array([1.0]))
    cache = QueryCache(z_source, lower, upper, original_box, lengths)
    z_source[0][0] = 4.0
    lower[0, 0] = -9.0
    assert cache.box is not original_box
    assert cache.z_by_length[0].tolist() == [0.0, 0.0]
    assert cache.lower_by_length[0, 0] == -0.5
    assert cache.box.lower.tolist() == [-1.0]
    assert cache.lower_by_length.shape == (2, 1)
    assert isinstance(cache.lower_by_length.base.base, bytes)
    assert cache.z_by_length[1].flags.writeable is False
    with pytest.raises(ValueError):
        cache.box.lower.setflags(write=True)
    with pytest.raises(ValueError):
        cache.lower_by_length.setflags(write=True)
    with pytest.raises(ValueError):
        cache.z_by_length[0].setflags(write=True)


def test_public_package_exports_contracts_and_not_algorithms() -> None:
    import civet

    assert civet.__version__ == "0.0.1"
    assert civet.CandidateID is CandidateID
    assert not hasattr(civet, "distance_ed")
    assert "upaa" not in civet.__all__
    assert not hasattr(civet, "exact_search")
