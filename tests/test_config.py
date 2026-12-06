"""Tests for src/config.py: every constant of Section 22.4 exists with its stated default."""
from __future__ import annotations

import pytest

from src import config

EXPECTED_DEFAULTS = {
    "MIN_METRIC_COVERAGE": 0.80,
    "PROXY_MIN_SPEARMAN": 0.85,
    "KMEANS_MIN_FEATURE_COVERAGE": 0.90,
    "HDD_CREDIT": 0.5,
    "MIN_PRIMARY_SSD_GB": 250,
    "SSD_500GB_BUDGET_LKR": 350000,
    "SSD_1TB_BUDGET_LKR": 650000,
    "SSD_2TB_BUDGET_LKR": 1200000,
    "NVME_PRIMARY_BONUS_BEST_PERF": 15,
    "NVME_PRIMARY_BONUS_UPGRADE": 25,
    "NVME_PRIMARY_BONUS_BEST_VALUE": 0,
    "GPU_PERCENTILE_FLOOR": {"1080p": 0, "1440p": 40, "4K": 60},
    "GAMING_HIGH_RES_RAM_TARGET_GB": 32,
    "GAMING_1080P_32GB_BUDGET_LKR": 450000,
    "BASE_SYSTEM_W": 50,
    "HDD_EXTRA_W": 10,
    "PSU_HARD_MARGIN_PCT": 120,
    "PSU_RECOMMEND_MARGIN_PCT": 130,
    "STANDARD_PSU_SIZES_W": (450, 550, 600, 650, 750, 850, 1000, 1200, 1600),
    "PSU_LOAD_GREEN_MAX_PCT": 60,
    "PSU_LOAD_AMBER_MAX_PCT": 80,
    "R7_WARNING_MIN_PCT": 80,
    "TIER_METHOD": "percentile_bands",
    "TIER_BAND_EDGES": (33, 67),
    "TIER_TIE_TOLERANCE_PCT": 1,
    "BALANCE_PCT_GAP": 30,
    "MIN_PARTS_FOR_KMEANS": 15,
    "KMEANS_K_RANGE_SMALL": (2, 4),
    "KMEANS_K_RANGE_LARGE": (2, 6),
    "RANDOM_SEED": 42,
    "PRICE_FLAG_PCT": 8,
    "TWO_SHOP_TOLERANCE": 0.02,
    "BUDGET_STEPS": ((500000, 10000), (1500000, 25000), (3000000, 100000)),
    "BUDGET_MAX_LKR": 3000000,
    "DEFAULT_STORAGE_MODE": "ssd_only",
    "VALUE_FLOOR_PCT": 60,
    "VALUE_LAMBDA_PCT": 50,
    "COOLING_HEADROOM_WEIGHT": 20,
    "COOLING_HEADROOM_WEIGHT_UPGRADE": 60,
    "COOLING_HEADROOM_WEIGHT_BEST_VALUE": 0,
    "COOLER_HIGH_CPU_MIN_W": 220,
    "COOLER_HIGH_CPU_POWER_W": 105,
    "COOLER_CAPACITY_CAP_W": 270,
    "COOLER_CAPACITY_WEIGHT_BEST_PERF": 30,
    "COOLER_CAPACITY_WEIGHT_UPGRADE": 50,
    "COOLER_CAPACITY_WEIGHT_BEST_VALUE": 0,
    "BOARD_HIGH_BUDGET_LKR": 700000,
    "BOARD_CLASS_BONUS_BEST_PERF": 25,
    "BOARD_CLASS_BONUS_UPGRADE": 45,
    "BOARD_CLASS_BONUS_BEST_VALUE": 0,
    "BOARD_CLASS_PENALTY": 30,
    "CASE_CLASS_3_MIN_GPU_MM": 390,
    "CASE_CLASS_3_MIN_COOLER_MM": 175,
    "CASE_CLASS_2_MIN_GPU_MM": 360,
    "CASE_CLASS_2_MIN_COOLER_MM": 160,
    "CASE_HIGH_GPU_POWER_W": 250,
    "CASE_MID_BUDGET_LKR": 400000,
    "CASE_HIGH_BUDGET_LKR": 700000,
    "CASE_CLASS_BONUS_BEST_PERF": 15,
    "CASE_CLASS_BONUS_UPGRADE": 30,
    "CASE_CLASS_BONUS_BEST_VALUE": 0,
    "CASE_CLASS_PENALTY": 20,
    "UPGRADE_PSU_WEIGHT": 60,
    "UPGRADE_PSU_CAP_W": 850,
    "UPGRADE_RAM_WEIGHT": 20,
    "UPGRADE_RAM_CAP_GB": 64,
    "UPGRADE_SOCKET_WEIGHT": 20,
    "CURRENT_SOCKETS": (),
    "LOCK_PENALTY": 150,
    "EDIT_PENALTY": 100000,
    "SOLVE_TIME_LIMIT_S": 60,
    "SOLVE_MAX_DETERMINISTIC_TIME": 20,
    "TEST_SOLVE_MAX_DETERMINISTIC_TIME": 5,
    "DATA_SOURCE": "real",
}


@pytest.mark.parametrize("name, expected", list(EXPECTED_DEFAULTS.items()))
def test_constant_default(name: str, expected: object) -> None:
    assert hasattr(config, name), f"config.{name} missing"
    assert getattr(config, name) == expected


def test_kmeans_large_threshold_is_40() -> None:
    assert config.KMEANS_LARGE_N_THRESHOLD == 40


def test_metrics() -> None:
    assert list(config.METRICS) == ["cpu_gaming", "cpu_mt", "gpu_gaming", "gpu_compute"]
    assert config.METRICS["cpu_gaming"]["candidate_source"] == "FPSHQ Open Data"
    assert config.METRICS["gpu_gaming"]["candidate_source"] == "FPSHQ Open Data"
    assert config.METRICS["cpu_mt"]["candidate_source"].startswith("Blender Open Data")
    assert config.METRICS["gpu_compute"]["candidate_source"].startswith("Blender Open Data")
    for name, m in config.METRICS.items():
        assert m["category"] == name.split("_")[0]


# Section 8.2 table: wCPU, wGPU, wRAM, wStorage, cpu_metric, gpu_metric, cpu_target, gpu_target, RAM GB, storage GB
USE_TABLE = {
    "gaming": (0.30, 0.50, 0.10, 0.10, "cpu_gaming", "gpu_gaming", 100, 100, 16, 1000),
    "video_editing": (0.35, 0.30, 0.20, 0.15, "cpu_mt", "gpu_compute", 100, 100, 32, 2000),
    "programming": (0.40, 0.10, 0.30, 0.20, "cpu_mt", "gpu_compute", 80, 50, 32, 500),
    "office": (0.40, 0.00, 0.30, 0.30, "cpu_mt", None, 40, None, 16, 500),
    "education": (0.35, 0.10, 0.30, 0.25, "cpu_mt", "gpu_gaming", 50, 40, 16, 500),
    "general": (0.35, 0.20, 0.25, 0.20, "cpu_mt", "gpu_gaming", 60, 50, 16, 500),
}


@pytest.mark.parametrize("use, row", list(USE_TABLE.items()))
def test_use_profiles_match_section_8_2(use: str, row: tuple) -> None:
    p = config.USE_PROFILES[use]
    w = p["weights"]
    assert (w["cpu"], w["gpu"], w["ram"], w["storage"]) == row[:4]
    assert sum(w.values()) == pytest.approx(1.0)
    assert (p["cpu_metric"], p["gpu_metric"], p["cpu_target_pct"], p["gpu_target_pct"],
            p["ram_target_gb"], p["storage_target_gb"]) == row[4:]


def test_six_uses_and_metric_cross_references() -> None:
    assert set(config.USE_PROFILES) == set(USE_TABLE)
    for p in config.USE_PROFILES.values():
        assert config.METRICS[p["cpu_metric"]]["category"] == "cpu"
        if p["gpu_metric"] is not None:
            assert config.METRICS[p["gpu_metric"]]["category"] == "gpu"


def test_catalogue_columns_cover_section_22_2() -> None:
    cols = config.CATALOGUE_COLUMNS
    assert len(cols) == len(set(cols))
    assert cols[:16] == config.CATALOGUE_COMMON_COLUMNS
    for m in config.METRICS:
        for s in ("key", "score", "type", "pct", "tier"):
            assert f"{m}_{s}" in cols
    assert "tier_method" in cols
    for slot_cols in config.CATALOGUE_SLOT_COLUMNS.values():
        assert set(slot_cols) <= set(cols)


def test_app_header_says_synthetic_data_for_sample() -> None:
    assert "SYNTHETIC DATA" in config.app_header("sample")
    assert "SYNTHETIC DATA" in config.SYNTHETIC_BANNER_TEXT
    assert "SYNTHETIC DATA" not in config.app_header("real")
    assert "SYNTHETIC_DATA" in config.CATALOGUE_FILES["sample"]["shop_a"].name
    assert "SYNTHETIC_DATA" in config.CATALOGUE_FILES["sample"]["shop_b"].name
