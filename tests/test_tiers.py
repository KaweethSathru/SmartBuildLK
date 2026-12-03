"""Tests for src/tiers.py (Step 5 / Checkpoint 2: percentile bands, K-Means, small-sample skip)."""
from __future__ import annotations

import joblib
import pandas as pd
import pytest

from src import config, data_loader, reference_set, tiers


# ---------------------------------------------------------------------------
# percentile_rank (Section 22.6)
# ---------------------------------------------------------------------------
def test_percentile_rank_single_item_is_50() -> None:
    assert tiers.percentile_rank(123.4, [123.4]) == 50.0


def test_percentile_rank_empty_raises() -> None:
    with pytest.raises(ValueError):
        tiers.percentile_rank(10.0, [])


def test_percentile_rank_ordering_and_ties() -> None:
    ref = [10.0, 20.0, 20.0, 40.0]
    # 10: (0 + 0.5*1)/4 * 100 = 12.5
    assert tiers.percentile_rank(10.0, ref) == pytest.approx(12.5)
    # 20: (1 + 0.5*2)/4 * 100 = 50.0
    assert tiers.percentile_rank(20.0, ref) == pytest.approx(50.0)
    # 40: (3 + 0.5*1)/4 * 100 = 87.5
    assert tiers.percentile_rank(40.0, ref) == pytest.approx(87.5)


# ---------------------------------------------------------------------------
# assign_band_tiers (Section 7.1 & 22.6)
# ---------------------------------------------------------------------------
def test_assign_band_tiers_edges_and_tier_method() -> None:
    ref = pd.DataFrame([
        {"metric": "cpu_gaming", "category": "cpu", "benchmark_key": f"CPU_{i}", "benchmark_score": float(i * 100)}
        for i in range(1, 10)  # 9 distinct scores well separated (>1% apart)
    ])
    out = tiers.assign_band_tiers(ref, "cpu_gaming")
    assert len(out) == 9
    assert (out["tier_method"] == "percentile_bands").all()
    assert set(out["tier"]) == {0, 1, 2}
    # Monotonic non-decreasing tiers with ascending score
    assert list(out["tier"]) == sorted(out["tier"])
    assert list(out["tier"]).count(0) == 3
    assert list(out["tier"]).count(1) == 3
    assert list(out["tier"]).count(2) == 3


def test_assign_band_tiers_tie_tolerance_no_chaining() -> None:
    """Section 22.6: part within 1% of anchor moves down; chaining is strictly forbidden."""
    # 6 items -> percentiles: 8.33 (t0), 25.0 (t0), 41.67 (t1), 58.33 (t1), 75.0 (t2), 91.67 (t2)
    # Initial tier 0 anchor = 100.0
    # Item 3 = 100.8 (0.8% above 100.0 -> <= 1% -> moves down to tier 0!)
    # Item 4 = 101.5 (1.5% above anchor 100.0, even though only 0.69% above item 3 -> MUST NOT chain!)
    ref = pd.DataFrame([
        {"metric": "cpu_gaming", "category": "cpu", "benchmark_key": "A", "benchmark_score": 50.0},
        {"metric": "cpu_gaming", "category": "cpu", "benchmark_key": "B", "benchmark_score": 100.0},
        {"metric": "cpu_gaming", "category": "cpu", "benchmark_key": "C", "benchmark_score": 100.8},
        {"metric": "cpu_gaming", "category": "cpu", "benchmark_key": "D", "benchmark_score": 101.5},
        {"metric": "cpu_gaming", "category": "cpu", "benchmark_key": "E", "benchmark_score": 200.0},
        {"metric": "cpu_gaming", "category": "cpu", "benchmark_key": "F", "benchmark_score": 300.0},
    ])
    out = tiers.assign_band_tiers(ref, "cpu_gaming").set_index("benchmark_key")
    assert out.loc["B", "tier"] == 0
    assert out.loc["C", "tier"] == 0   # moved down (within 1% of anchor 100.0)
    assert out.loc["D", "tier"] == 1   # NOT chained (1.5% above anchor 100.0)
    assert out.loc["E", "tier"] == 2
    assert out.loc["F", "tier"] == 2


# ---------------------------------------------------------------------------
# fit_kmeans_comparison (Section 7.1)
# ---------------------------------------------------------------------------
def test_kmeans_sample_fits_and_orders_clusters_ascending() -> None:
    ref = pd.read_csv(config.MARKET_REFERENCE_SET_FILE)
    for metric in config.METRICS:
        km = tiers.fit_kmeans_comparison(ref, metric)
        assert km is not None, f"Expected K-Means fit for sample {metric}"
        assert km["n_used"] >= config.MIN_PARTS_FOR_KMEANS
        assert km["k_range"] == config.KMEANS_K_RANGE_SMALL
        assert km["best_k"] in range(km["k_range"][0], km["k_range"][1] + 1)
        assert -1.0 <= km["best_silhouette"] <= 1.0
        # Clusters must be ordered by mean benchmark_score ascending
        df_res = km["result_df"]
        means = df_res.groupby("kmeans_tier")["benchmark_score"].mean().tolist()
        assert means == sorted(means), f"{metric}: cluster means not ascending {means}"


def test_kmeans_feature_coverage_drops_sparse_features() -> None:
    """Features below KMEANS_MIN_FEATURE_COVERAGE (90%) are dropped cleanly (never zero-filled)."""
    ref_real = pd.read_csv(config.MARKET_REFERENCE_SET_FILE)

    # On real GPUs, mixed-VRAM chips (RTX 3050 & RTX 5060 Ti -> 14/16 = 87.5% < 90%) drop vram_gb,
    # while board_power_w is 15/16 = 93.75% >= 90% (RTX 3050 6GB 70W vs 8GB 115W/130W dropped, never zero-filled)
    km_gpu = tiers.fit_kmeans_comparison(ref_real, "gpu_gaming")
    assert km_gpu is not None
    assert km_gpu["n_total"] == 16
    assert km_gpu["n_used"] == 15
    assert km_gpu["dropped_rows"] == 1
    assert "vram_gb" in km_gpu["dropped_features"]
    assert "board_power_w" in km_gpu["selected_features"]

    # Sparse CPU DataFrame (missing cores, threads, processor_power_w) -> falls back to 1-D score only
    sparse_cpu = ref_real[ref_real["metric"] == "cpu_gaming"].copy()
    sparse_cpu["cores"] = None
    sparse_cpu["threads"] = None
    sparse_cpu["processor_power_w"] = None
    km_cpu = tiers.fit_kmeans_comparison(sparse_cpu, "cpu_gaming")
    assert km_cpu is not None
    assert "processor_power_w" in km_cpu["dropped_features"]
    assert km_cpu["selected_features"] == ["benchmark_score"]
    assert km_cpu["is_1d"] is True


def test_small_sample_skips_kmeans_and_keeps_band_tiers() -> None:
    """Section 16 small-sample test using SAMPLE_SMALL_FIXTURE_FILE (< 15 models)."""
    small_parts = data_loader.load_catalogue_from_path(config.SAMPLE_SMALL_FIXTURE_FILE)
    ref_small = reference_set.build_reference_set(small_parts, [])
    for metric in config.METRICS:
        band = tiers.assign_band_tiers(ref_small, metric)
        assert 0 < len(band) < config.MIN_PARTS_FOR_KMEANS
        assert (band["tier_method"] == "percentile_bands").all()
        assert band["tier"].isin([0, 1, 2]).all()
        assert tiers.fit_kmeans_comparison(ref_small, metric) is None


def test_sample_catalogues_have_populated_tiers_and_artifacts_exist() -> None:
    for shop in config.SHOP_IDS:
        parts = data_loader.load_catalogue(shop, "sample")
        for p in parts:
            if p.slot in ("cpu", "gpu"):
                for m_name, m_obj in p.metrics.items():
                    assert isinstance(m_obj.percentile, float)
                    assert 0.0 <= m_obj.percentile <= 100.0
                    assert isinstance(m_obj.tier, int) and m_obj.tier in (0, 1, 2)

    assert (config.MODELS_DIR / "tier_band_edges.json").is_file()
    for metric in config.METRICS:
        path = config.MODELS_DIR / f"kmeans_{metric}_sample.joblib"
        assert path.is_file(), path
        loaded = joblib.load(path)
        assert loaded["metric"] == metric and "scaler" in loaded and "model" in loaded

    assert (config.PROJECT_ROOT / "notebooks" / "04_cpu_gpu_tiers.ipynb").is_file()
    assert (config.REPORTS_DIR / "fig_05_tier_feature_correlations.png").is_file()
    assert (config.REPORTS_DIR / "fig_06_tier_comparison_and_stability.png").is_file()
