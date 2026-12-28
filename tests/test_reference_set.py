"""Tests for src/reference_set.py (Step 4: market reference set & Section 16 invariance)."""
from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from src import config, data_loader, reference_set
from src.models import Metric, Part


def _pct_rank(score: float, ref_scores: list[float]) -> float:
    """Section 22.6 percentile formula used to verify invariance."""
    n = len(ref_scores)
    if n == 1:
        return 50.0
    below = sum(s < score for s in ref_scores)
    equal = sum(s == score for s in ref_scores)
    return 100.0 * (below + 0.5 * equal) / n


def test_build_reference_set_sample_schema_and_counts() -> None:
    cat_a = data_loader.load_catalogue("shop_a", "sample")
    cat_b = data_loader.load_catalogue("shop_b", "sample")
    ref = reference_set.build_reference_set(cat_a, cat_b)

    assert tuple(ref.columns) == config.MARKET_REFERENCE_SET_COLUMNS
    assert not ref.duplicated(subset=["metric", "benchmark_key"]).any()
    assert (ref["reference_only"] == False).all()  # noqa: E712

    counts = ref.groupby("metric").size().to_dict()
    assert counts == {
        "cpu_gaming": 24,
        "cpu_mt": 23,
        "gpu_gaming": 23,
        "gpu_compute": 22,
    }
    assert len(ref) == 92

    # Multiple board variants sharing one GPU chip collapse to a single row with all part_ids
    rtx4060 = ref[(ref["metric"] == "gpu_gaming") & (ref["benchmark_key"] == "SYN GeForce SX 4060 8GB")]
    assert len(rtx4060) == 1
    pids = rtx4060.iloc[0]["part_ids"].split(";")
    assert len(pids) == 4  # 2 board variants x 2 shops
    assert rtx4060.iloc[0]["shops"] == "shop_a;shop_b"

    # Trap parts without a metric are excluded from that metric only
    assert "SYN AMD Ryzen S7 9700X" in set(ref.loc[ref["metric"] == "cpu_gaming", "benchmark_key"])
    assert "SYN AMD Ryzen S7 9700X" not in set(ref.loc[ref["metric"] == "cpu_mt", "benchmark_key"])
    assert "SYN Radeon SX 9060 XT 16GB" in set(ref.loc[ref["metric"] == "gpu_gaming", "benchmark_key"])
    assert "SYN Radeon SX 9060 XT 16GB" not in set(ref.loc[ref["metric"] == "gpu_compute", "benchmark_key"])


def test_non_applicable_spec_columns_stay_none() -> None:
    cat_a = data_loader.load_catalogue("shop_a", "sample")
    cat_b = data_loader.load_catalogue("shop_b", "sample")
    ref = reference_set.build_reference_set(cat_a, cat_b)

    cpu_rows = ref[ref["category"] == "cpu"]
    gpu_rows = ref[ref["category"] == "gpu"]
    assert cpu_rows["vram_gb"].isna().all()
    assert cpu_rows["board_power_w"].isna().all()
    assert gpu_rows["cores"].isna().all()
    assert gpu_rows["threads"].isna().all()
    assert gpu_rows["processor_power_w"].isna().all()


def test_gpu_mixed_vram_becomes_none_and_consistent_vram_preserved() -> None:
    m = Metric(benchmark_key="GeForce RTX 5060 Ti", score=5000.0, type="modelled", percentile=None, tier=None)  # type: ignore[arg-type]
    p_8g = Part(
        part_id="shop_a:gpu:0001", slot="gpu", shop="shop_a", name="Card 8GB", brand="ASUS",
        price_lkr=150000, price_date="2026-11-14",
        specs={"gpu_model": "GeForce RTX 5060 Ti", "vram_gb": 8, "board_power_w": 180},
        metrics={"gpu_gaming": m},
    )
    p_16g = Part(
        part_id="shop_b:gpu:0001", slot="gpu", shop="shop_b", name="Card 16GB", brand="MSI",
        price_lkr=180000, price_date="2026-11-14",
        specs={"gpu_model": "GeForce RTX 5060 Ti", "vram_gb": 16, "board_power_w": 180},
        metrics={"gpu_gaming": m},
    )
    m2 = Metric(benchmark_key="GeForce RTX 5080", score=8500.0, type="modelled", percentile=None, tier=None)  # type: ignore[arg-type]
    p_5080 = Part(
        part_id="shop_a:gpu:0002", slot="gpu", shop="shop_a", name="Card 5080 16GB", brand="MSI",
        price_lkr=450000, price_date="2026-11-14",
        specs={"gpu_model": "GeForce RTX 5080", "vram_gb": 16, "board_power_w": 360},
        metrics={"gpu_gaming": m2},
    )

    ref = reference_set.build_reference_set([p_8g, p_5080], [p_16g])
    row_5060ti = ref[ref["benchmark_key"] == "GeForce RTX 5060 Ti"].iloc[0]
    row_5080 = ref[ref["benchmark_key"] == "GeForce RTX 5080"].iloc[0]
    assert pd.isna(row_5060ti["vram_gb"])
    assert row_5060ti["board_power_w"] == 180
    assert row_5080["vram_gb"] == 16


def test_adding_old_dataset_only_parts_does_not_change_reference_set_or_percentiles() -> None:
    """Section 16 property test: external/old dataset-only parts must not shift shop percentiles."""
    cat_a = data_loader.load_catalogue("shop_a", "sample")
    cat_b = data_loader.load_catalogue("shop_b", "sample")
    ref_base = reference_set.build_reference_set(cat_a, cat_b)

    # Inject old dataset-only CPUs and GPUs (reference_only=True) with extreme low scores
    old_cpu = Part(
        part_id="dataset:cpu:old1", slot="cpu", shop="shop_a", name="Old Core 2 Duo", brand="Intel",
        price_lkr=5000, price_date="2010-01-01",
        specs={"cores": 2, "threads": 2, "processor_power_w": 65},
        metrics={
            "cpu_gaming": Metric("Old Core 2 Duo", 5.0, "measured", None, None),  # type: ignore[arg-type]
            "cpu_mt": Metric("Old Core 2 Duo", 10.0, "measured", None, None),     # type: ignore[arg-type]
        },
        reference_only=True,
    )
    old_gpu = Part(
        part_id="dataset:gpu:old1", slot="gpu", shop="shop_b", name="Old GT 710", brand="Nvidia",
        price_lkr=8000, price_date="2014-01-01",
        specs={"gpu_model": "GT 710", "vram_gb": 2, "board_power_w": 19},
        metrics={
            "gpu_gaming": Metric("GT 710", 50.0, "modelled", None, None),         # type: ignore[arg-type]
            "gpu_compute": Metric("GT 710", 15.0, "measured", None, None),        # type: ignore[arg-type]
        },
        reference_only=True,
    )

    ref_with_old = reference_set.build_reference_set([*cat_a, old_cpu], [*cat_b, old_gpu])
    pd.testing.assert_frame_equal(ref_base, ref_with_old)

    # Explicitly confirm every shop part's percentile is identical
    for m in config.METRICS:
        s_base = ref_base.loc[ref_base["metric"] == m, "benchmark_score"].tolist()
        s_with = ref_with_old.loc[ref_with_old["metric"] == m, "benchmark_score"].tolist()
        for score in s_base:
            assert _pct_rank(score, s_base) == pytest.approx(_pct_rank(score, s_with))


def test_generate_reference_sets_reads_the_folder_it_writes_to(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The reference set must describe data/processed/, even when a different snapshot is published."""
    assert config.active_snapshot_id() != config.DEFAULT_SNAPSHOT_ID  # otherwise this test proves nothing
    monkeypatch.setattr(config, "MARKET_REFERENCE_SET_FILE", tmp_path / "market_reference_set.csv")
    monkeypatch.setattr(config, "INTERIM_DIR", tmp_path)
    paths = reference_set.generate_reference_sets()

    processed = [data_loader.load_catalogue_from_path(config.PROCESSED_DIR / f"catalogue_{s}.csv") for s in config.SHOP_IDS]
    expected = reference_set.save_reference_set(reference_set.build_reference_set(*processed), tmp_path / "expected.csv")
    published = [data_loader.load_catalogue(s, "real") for s in config.SHOP_IDS]
    other = reference_set.save_reference_set(reference_set.build_reference_set(*published), tmp_path / "published.csv")
    for path in paths.values():
        assert path.read_bytes() == expected.read_bytes()
        assert path.read_bytes() != other.read_bytes()


def test_real_preview_reference_set_counts_and_saved_artifacts() -> None:
    # Frozen Snapshot-1 baseline counts
    s1_dir = config.active_processed_dir(config.DEFAULT_SNAPSHOT_ID)
    real_a = data_loader.load_catalogue_from_path(s1_dir / "catalogue_shop_a.csv")
    real_b = data_loader.load_catalogue_from_path(s1_dir / "catalogue_shop_b.csv")
    ref_real = reference_set.build_reference_set(real_a, real_b)

    counts = ref_real.groupby("metric").size().to_dict()
    assert counts == {
        "cpu_gaming": 39,
        "cpu_mt": 39,     # 34 distinct Blender measured keys + 5 unique ML-3 est: keys (8500G & PRO 8600G share 1)
        "gpu_gaming": 16,
        "gpu_compute": 16,
    }
    # Active snapshot reference set also builds cleanly
    live_ref = reference_set.build_reference_set(
        data_loader.load_catalogue("shop_a", "real"),
        data_loader.load_catalogue("shop_b", "real"),
    )
    live_counts = live_ref.groupby("metric").size().to_dict()
    assert live_counts["cpu_gaming"] >= 39 and live_counts["cpu_mt"] >= 39
    assert live_counts["gpu_gaming"] >= 16 and live_counts["gpu_compute"] >= 16
    # Mixed-VRAM chips must have empty vram_gb in the real preview
    gpu_g = ref_real[ref_real["metric"] == "gpu_gaming"].set_index("benchmark_key")
    assert pd.isna(gpu_g.loc["GeForce RTX 3050", "vram_gb"])
    assert pd.isna(gpu_g.loc["GeForce RTX 5060 Ti", "vram_gb"])

    assert config.MARKET_REFERENCE_SET_FILE.is_file()
    saved = pd.read_csv(config.MARKET_REFERENCE_SET_FILE)
    assert tuple(saved.columns) == config.MARKET_REFERENCE_SET_COLUMNS
    expected_len = 110 if config.DATA_SOURCE == "real" else 92
    assert len(saved) == expected_len
    assert (config.INTERIM_DIR / "market_reference_set_real_preview.csv").is_file()
    assert (config.PROJECT_ROOT / "notebooks" / "03_exploratory_analysis.ipynb").is_file()
    for fig in (
        "fig_01_catalogue_overview.png",
        "fig_02_shop_price_comparison.png",
        "fig_03_performance_vs_price.png",
        "fig_04_gaming_vs_productivity_agreement.png",
    ):
        assert (config.REPORTS_DIR / fig).is_file(), fig
