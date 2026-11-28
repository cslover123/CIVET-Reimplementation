"""EXT-001 generator, provenance, width, and offline tightness checks.

These tests do not start a formal benchmark and do not certify pruning.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np

from civet.bounds import environment_certified
from civet.extension import (
    QUERY_STREAM_OFFSET,
    _ratio,
    apply_ar1,
    data_innovations,
    diagnose_store,
    kept_series,
    mean_width,
    publish_minimum_matrix,
    query_innovations,
    sample_ranks,
)
from civet.types import SeriesRecord, SeriesStore
from civet.workload import load_workload

ROOT = Path(__file__).resolve().parents[1]
SYN_CORE_MANIFEST = "f1a68c11765bac01580b990f0a0462b6e2eaa24daf29ad32bacdf39258b49e38"
SYN_CORE_WORKLOAD = "955c505aede8168026581dc1fba08f3a52103d8f5527c890840b8ac0985cb9ba"


def test_ar1_innovations_are_paired_and_queries_are_independent():
    epsilon = data_innovations(101)
    again = data_innovations(101)
    other = data_innovations(102)
    assert np.array_equal(epsilon, again)
    assert not np.array_equal(epsilon, other)
    low = kept_series(epsilon, 0.0)
    high = kept_series(epsilon, 0.95)
    assert low.shape == (5000,)
    assert not np.array_equal(low, high)
    assert np.array_equal(low, epsilon[256:])
    queries = query_innovations(101)
    repeated = query_innovations(101)
    assert queries.shape == (10, 48)
    assert np.array_equal(queries, repeated)
    assert not np.array_equal(queries.reshape(-1)[:48], epsilon[:48])
    manual = np.random.Generator(np.random.PCG64(101 + QUERY_STREAM_OFFSET)).standard_normal((10, 48))
    assert np.allclose(queries, manual)
    rho_query = apply_ar1(queries[0], 0.95)
    assert rho_query.shape == (48,)
    assert not np.array_equal(rho_query, queries[0])


def test_width_and_tightness_units():
    assert mean_width(np.array([0.0, 0.0]), np.array([2.0, 4.0])) == 3.0
    ratio, status = _ratio(4.0, 2.0)
    assert ratio == 1.0
    assert status == "ok"
    excluded, reason = _ratio(4.0, 1e-13)
    assert excluded is None and reason == "distance_excluded"
    illegal, illegal_reason = _ratio(-1.0, 2.0)
    assert illegal is None and illegal_reason == "illegal_lb2"


def test_candidate_sample_does_not_depend_on_rho():
    first = sample_ranks(101, 1, 163449)
    second = sample_ranks(101, 1, 163449)
    other_query = sample_ranks(101, 2, 163449)
    assert np.array_equal(first, second)
    assert first.shape == (100,)
    assert not np.array_equal(first, other_query)


def test_published_core_workload_identity_is_unchanged():
    path = ROOT / "data" / "queries" / "syn_core" / "workload.json"
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    assert digest == SYN_CORE_MANIFEST
    loaded = load_workload(path)
    assert loaded["workload_sha256"] == SYN_CORE_WORKLOAD
    assert loaded["mode"] == "remolded"
    assert "extension" not in loaded
    assert environment_certified() is False


def test_minimum_matrix_publishes_paired_queries(tmp_path: Path):
    catalog = publish_minimum_matrix(tmp_path)
    assert len(catalog) == 6
    by_seed: dict[int, list[dict[str, object]]] = {}
    for item in catalog:
        by_seed.setdefault(int(item["seed"]), []).append(item)
        assert item["candidate_count"] == 163449
    for rows in by_seed.values():
        assert rows[0]["data_innovation_sha256"] == rows[1]["data_innovation_sha256"]
        assert rows[0]["query_innovation_sha256"] == rows[1]["query_innovation_sha256"]
        assert rows[0]["series_sha256"] != rows[1]["series_sha256"]
        low = load_workload(tmp_path / str(rows[0]["workload_manifest"]))
        high = load_workload(tmp_path / str(rows[1]["workload_manifest"]))
        assert low["mode"] == "paired_ar1"
        assert low["queries"][0]["self_match_possible"] is False
        assert low["queries"][0]["generation"] == "paired_ar1"
        assert low["extension"]["query_burn_in"] == 0
        assert len(low["compatible_datasets"]) == 1
        assert low["compatible_datasets"][0]["role"] == "paired_search_store"
        assert low["compatible_datasets"][0]["queries"][0]["self_match_possible"] is False
        assert low["queries"][0]["source_window_sha256"] == high["queries"][0]["source_window_sha256"]
        assert low["queries"][0]["query_sha256"] != high["queries"][0]["query_sha256"]
    again = publish_minimum_matrix(tmp_path)
    assert [item["series_sha256"] for item in again] == [item["series_sha256"] for item in catalog]


def test_offline_diagnostic_uses_distance_units_and_stays_uncertified():
    epsilon = data_innovations(101, n=80, burn_in=16)
    values = kept_series(epsilon, 0.0, burn_in=16)
    store = SeriesStore((SeriesRecord(1, values),))
    query = apply_ar1(query_innovations(101, count=1, length=48)[0], 0.0)
    measured = diagnose_store(store, 101, 0.0, [query])
    assert measured["runtime_certified"] is False
    assert environment_certified() is False
    assert int(measured["block_widths"].size) == measured["block_count"]
    assert np.isfinite(measured["block_widths"]).all()
    assert np.isfinite(measured["envelope_widths"]).all()
    assert measured["decoded_infinite_endpoints"] >= 0
    positive = [sample for sample in measured["samples"] if float(sample["block_lb2"]) > 0.0]
    assert positive
    sample = positive[0]
    ratio, status = _ratio(float(sample["block_lb2"]), float(sample["distance"]))
    assert status == "ok"
    assert ratio == np.sqrt(float(sample["block_lb2"])) / float(sample["distance"])
    repeated = sample_ranks(101, 1, int(measured["candidate_count"]))
    assert repeated[0] == measured["samples"][0]["candidate_rank"]
