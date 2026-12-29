"""Tests for v3.6 Step 15 ML-3 live integration (`src/ml3_apply.py`, Section 24.1.12)."""
from __future__ import annotations

import ast
import csv
import json
import shutil
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src import config, data_loader, explain, ml3_apply, ml3_regression, recommender, scoring
from src.models import Build, Metric, Part, Recommendation, Request, SolveResult

PROJECT_ROOT = config.PROJECT_ROOT


# ---------------------------------------------------------------------------
# 1. Model selection & 1 percentage-point simplicity tie-break (24.1.4)
# ---------------------------------------------------------------------------
def test_choose_best_candidate_lowest_mape_and_1pp_tie_break() -> None:
    # Clear winner: random_forest beats linear and ensemble by > 1 pp
    clear = {
        "linear": {"mape": 18.0, "r2": 0.70, "mae": 60.0},
        "ensemble_mean": {"mape": 16.5, "r2": 0.72, "mae": 55.0},
        "random_forest": {"mape": 14.2, "r2": 0.75, "mae": 50.0},
    }
    assert ml3_apply.choose_best_candidate(clear) == "random_forest"

    # Tie within 1.0 pp between linear and random_forest -> simpler linear wins
    tie_lin = {
        "linear": {"mape": 15.0, "r2": 0.71, "mae": 56.0},
        "ensemble_mean": {"mape": 14.4, "r2": 0.72, "mae": 54.0},
        "random_forest": {"mape": 14.2, "r2": 0.73, "mae": 53.0},
    }
    assert ml3_apply.choose_best_candidate(tie_lin) == "linear"

    # Tie within 1.0 pp between ensemble_mean and random_forest (linear > 1 pp worse) -> ensemble_mean wins
    tie_ens = {
        "linear": {"mape": 17.5, "r2": 0.68, "mae": 62.0},
        "ensemble_mean": {"mape": 14.9, "r2": 0.72, "mae": 55.0},
        "random_forest": {"mape": 14.1, "r2": 0.73, "mae": 53.0},
    }
    assert ml3_apply.choose_best_candidate(tie_ens) == "ensemble_mean"


# ---------------------------------------------------------------------------
# 2. Gate failure writes nothing and leaves catalogues byte-identical (24.1.5)
# ---------------------------------------------------------------------------
def test_gate_failure_leaves_catalogues_byte_identical(tmp_path: Path) -> None:
    proc = tmp_path / "processed"
    proc.mkdir()
    src_a = config.CATALOGUE_FILES["real"]["shop_a"]
    src_b = config.CATALOGUE_FILES["real"]["shop_b"]
    dst_a = proc / "catalogue_shop_a.csv"
    dst_b = proc / "catalogue_shop_b.csv"
    shutil.copy2(src_a, dst_a)
    shutil.copy2(src_b, dst_b)

    bytes_a_before = dst_a.read_bytes()
    bytes_b_before = dst_b.read_bytes()

    res = ml3_apply.apply_estimates(
        snapshot_id="test_snap_fail",
        metric="gpu_compute",
        processed_dir=proc,
        models_dir=tmp_path / "models",
    )
    assert res["gate_passed"] is False
    assert res["estimated_rows"] == 0
    assert len(res["gate_reasons"]) >= 1
    assert dst_a.read_bytes() == bytes_a_before
    assert dst_b.read_bytes() == bytes_b_before


# ---------------------------------------------------------------------------
# 3. Measured scores never overwritten; missing feature excluded & template written
# ---------------------------------------------------------------------------
def test_measured_never_overwritten_missing_feature_excluded_and_intervals(tmp_path: Path) -> None:
    sel = ml3_apply.select_model("cpu_mt", "unit_test", models_dir=tmp_path / "models", save_artifacts=False)
    assert sel["gate_passed"] is True
    assert sel["chosen_model"] == "linear"
    assert sel["interval"]["conformal_q"] > 0

    measured_part = Part(
        part_id="shop_a:cpu:9001",
        slot="cpu",
        shop="shop_a",
        name="AMD RYZEN 7 9800X3D",
        brand="AMD",
        price_lkr=180000,
        price_date="2026-11-14",
        specs={"cores": 8, "threads": 16, "boost_clock_ghz": 5.2, "socket": "AM5", "processor_power_w": 120},
        metrics={"cpu_mt": Metric("AMD Ryzen 7 9800X3D", 321.5, "measured", 85.0, 2)},
    )
    missing_feat_part = Part(
        part_id="shop_a:cpu:9002",
        slot="cpu",
        shop="shop_a",
        name="MYSTERY UNRELEASED CPU 9999Z",
        brand="AMD",
        price_lkr=90000,
        price_date="2026-11-14",
        specs={"cores": 6, "threads": 12, "socket": "AM5", "processor_power_w": 65},
        metrics={},
    )
    complete_part = Part(
        part_id="shop_a:cpu:9003",
        slot="cpu",
        shop="shop_a",
        name="AMD RYZEN 5 8400F",
        brand="AMD",
        price_lkr=55000,
        price_date="2026-11-14",
        specs={"cores": 6, "threads": 12, "boost_clock_ghz": 4.7, "socket": "AM5", "processor_power_w": 65},
        metrics={"cpu_gaming": Metric("Ryzen 5 8400F", 5000.0, "measured", 45.0, 1)},
    )

    tmpl_path = tmp_path / "05_ml3_features_manual_entry.csv"
    df_est = ml3_apply.estimate_missing_scores(
        [measured_part, missing_feat_part, complete_part],
        "cpu_mt",
        sel,
        manual_entry_path=tmpl_path,
        update_manual_template=True,
    )

    # Measured part is never in the estimate DataFrame (never overwritten)
    assert "shop_a:cpu:9001" not in set(df_est["part_id"])

    # Missing-feature part gets no estimate and is written to manual-entry template
    miss_row = df_est[df_est["part_id"] == "shop_a:cpu:9002"].iloc[0]
    assert miss_row["status"] == "missing_features"
    assert "release_year" in str(miss_row["missing_features"])
    assert tmpl_path.is_file()
    with tmpl_path.open("r", newline="", encoding="utf-8") as fh:
        tmpl_rows = list(csv.DictReader(fh))
    assert any(r["product_id"] == "shop_a:cpu:9002" for r in tmpl_rows)

    # Complete part receives a valid estimated score & conformal interval (0 <= low <= score <= high)
    ok_row = df_est[df_est["part_id"] == "shop_a:cpu:9003"].iloc[0]
    assert ok_row["status"] == "estimated"
    assert ok_row["type"] == "estimated"
    assert str(ok_row["benchmark_key"]).startswith("est:")
    assert 0.0 <= float(ok_row["est_low"]) <= float(ok_row["score"]) <= float(ok_row["est_high"])

    # Coverage summary accurately reports the unestimated part as missing
    cov = recommender.metric_coverage_summary({"shop_a": [measured_part, missing_feat_part], "shop_b": []}, data_source="real")
    row_a_mt = next(r for r in cov if r["shop"] == "Gamestreet" and r["metric"] == "cpu_mt")
    assert row_a_mt["measured"] == 1
    assert row_a_mt["missing"] == 1


# ---------------------------------------------------------------------------
# 4. Real catalogues: all 6 previously unbenchmarked CPUs are estimated & eligible
# ---------------------------------------------------------------------------
def test_real_catalogues_six_estimated_cpus_eligible_for_programming() -> None:
    cat_a = data_loader.load_catalogue("shop_a", "real")
    cat_b = data_loader.load_catalogue("shop_b", "real")
    prog_igpu_req = Request(uses=("programming",), resolution=None, budget_lkr=500000)
    prog_gpu_req = Request(uses=("programming",), resolution=None, budget_lkr=500000, gpu_brand="nvidia")

    expected_models = (
        "3400G",
        "5600GT",
        "8400F",
        "8500G",
        "PRO 8600G",
        "I3 14100",
    )

    est_a = [p for p in cat_a if p.slot == "cpu" and "cpu_mt" in p.metrics and p.metrics["cpu_mt"].type == "estimated"]
    est_b = [p for p in cat_b if p.slot == "cpu" and "cpu_mt" in p.metrics and p.metrics["cpu_mt"].type == "estimated"]
    assert len(est_a) == 6
    assert len(est_b) == 5  # 5600GT is Shop A only

    all_est = est_a + est_b
    for token in expected_models:
        matches = [p for p in all_est if token in p.name.upper()]
        assert len(matches) >= 1, f"Expected estimated cpu_mt for {token}"
        for p in matches:
            m = p.metrics["cpu_mt"]
            assert m.type == "estimated"
            assert m.benchmark_key.startswith("est:")
            assert m.est_low is not None and m.est_high is not None and m.est_model == "linear"
            assert 0.0 <= m.est_low <= m.score <= m.est_high
            assert m.percentile is not None and m.tier is not None
            # All 6 CPUs are eligible for a programming request with a GPU
            assert scoring.is_eligible(p, prog_gpu_req), f"{p.name} should be eligible for programming+GPU"
            # For iGPU-only programming, the 5 iGPU CPUs are eligible while non-iGPU 8400F is excluded by R8
            if p.specs.get("integrated_graphics") is True:
                assert scoring.is_eligible(p, prog_igpu_req), f"{p.name} has iGPU and should be eligible"
            else:
                assert not scoring.is_eligible(p, prog_igpu_req)

    # Published immutable snapshots (2026-11-14_1 & 2026-12-16_1) retained the original
    # Section 24.1.7 shared est: key; future refreshes use per-product est:<norm_name> keys.
    p_8500 = next(p for p in est_a if "8500G" in p.name.upper())
    p_8600 = next(p for p in est_a if "PRO 8600G" in p.name.upper())
    assert p_8500.metrics["cpu_mt"].benchmark_key.startswith("est:")
    assert p_8600.metrics["cpu_mt"].benchmark_key.startswith("est:")

    # Zero missing cpu_mt in real catalogues now!
    mcov = recommender.metric_coverage_summary({"shop_a": cat_a, "shop_b": cat_b}, data_source="real")
    for r in mcov:
        if r["metric"] == "cpu_mt":
            assert r["missing"] == 0
            assert r["estimated"] in (5, 6)

    # Gate summaries present for both cpu_mt (PASS) and gpu_compute (FAIL)
    gates = {g["metric"]: g for g in recommender.ml3_gate_summary()}
    assert gates["cpu_mt"]["gate_passed"] is True
    assert gates["gpu_compute"]["gate_passed"] is False


# ---------------------------------------------------------------------------
# 5. Explanation sentence for an estimated CPU (Section 24.1.10)
# ---------------------------------------------------------------------------
def test_explain_includes_estimated_score_sentence() -> None:
    cat_a = data_loader.load_catalogue("shop_a", "real")
    est_cpu = next(p for p in cat_a if p.slot == "cpu" and "8500G" in p.name.upper())
    mobo = next(p for p in cat_a if p.slot == "motherboard" and p.specs.get("socket") == "AM5")
    ram = next(p for p in cat_a if p.slot == "ram" and p.specs.get("ddr_generation") == "DDR5")
    cooler = next(p for p in cat_a if p.slot == "cooler")
    ssd = next(p for p in cat_a if p.slot == "ssd" and int(p.specs.get("capacity_gb") or 0) >= 250)
    psu = next(p for p in cat_a if p.slot == "psu")
    case = next(p for p in cat_a if p.slot == "case")

    build = Build(
        shop="shop_a",
        storage_mode="ssd_only",
        parts={"cpu": est_cpu, "motherboard": mobo, "ram": ram, "cooler": cooler, "ssd": ssd, "psu": psu, "case": case},
    )
    req = Request(uses=("programming",), resolution=None, budget_lkr=350000)
    rec = Recommendation(
        request=req,
        results_by_shop={"shop_a": SolveResult("optimal", build, 0.72)},
        chosen_shop="shop_a",
        choice_reason="Test build with estimated CPU.",
        price_dates={"shop_a": "2026-11-14"},
    )
    lines = explain.explain(rec)
    joined = "\n".join(lines)
    assert "has no published multi-core render score, so we estimated it at" in joined
    assert "likely range" in joined
    assert "linear model trained on 171 processors" in joined


# ---------------------------------------------------------------------------
# 5b. Post-audit M016 fix: distinct models with identical 8 features get distinct est: keys
# ---------------------------------------------------------------------------
def test_estimate_missing_scores_distinct_models_get_distinct_est_keys(tmp_path: Path) -> None:
    sel = ml3_apply.select_model("cpu_mt", "unit_test_m016", models_dir=tmp_path / "models", save_artifacts=False)
    assert sel["gate_passed"] is True

    # Two distinct models (8500G & PRO 8600G), each in Shop A & Shop B, with identical 8 ML-3 features
    m_csv = tmp_path / "05_ml3_features_manual_entry.csv"
    m_csv.write_text(
        "\n".join(
            [
                "product_id,shop,shop_product_name,metric,release_year,cores,threads,boost_clock_ghz,l3_cache_mb,has_3d_vcache,tdp_w,brand,source_url,date_verified",
                "shop_a:cpu:0011,shop_a,AMD RYZEN 5 8500G UP TO 5GHZ 6-CORES 12-THREADS) 22M CACHE,cpu_mt,2024,6,12,5.0,16.0,0,65,AMD,https://www.amd.com/8500g,2026-12-18",
                "shop_b:cpu:0010,shop_b,AMD RYZEN 5 8500G UP TO 5GHZ 6-CORES 12-THREADS) 22M CACHE,cpu_mt,2024,6,12,5.0,16.0,0,65,AMD,https://www.amd.com/8500g,2026-12-18",
                "shop_a:cpu:0013,shop_a,AMD RYZEN 5 PRO 8600G UP TO 5GHZ 6-CORES 12-THREADS) 16M CACHE,cpu_mt,2024,6,12,5.0,16.0,0,65,AMD,https://www.amd.com/8600g,2026-12-18",
                "shop_b:cpu:0012,shop_b,AMD RYZEN 5 PRO 8600G UP TO 5GHZ 6-CORES 12-THREADS) 16M CACHE,cpu_mt,2024,6,12,5.0,16.0,0,65,AMD,https://www.amd.com/8600g,2026-12-18",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    specs_common = {"cores": 6, "threads": 12, "boost_clock_ghz": 5.0, "socket": "AM5", "processor_power_w": 65}
    parts = [
        Part("shop_a:cpu:0011", "cpu", "shop_a", "AMD RYZEN 5 8500G UP TO 5GHZ 6-CORES 12-THREADS) 22M CACHE", "AMD", 52500, "2026-12-16", specs_common, {}),
        Part("shop_b:cpu:0010", "cpu", "shop_b", "AMD RYZEN 5 8500G UP TO 5GHZ 6-CORES 12-THREADS) 22M CACHE", "AMD", 52000, "2026-12-16", specs_common, {}),
        Part("shop_a:cpu:0013", "cpu", "shop_a", "AMD RYZEN 5 PRO 8600G UP TO 5GHZ 6-CORES 12-THREADS) 16M CACHE", "AMD", 77000, "2026-12-16", specs_common, {}),
        Part("shop_b:cpu:0012", "cpu", "shop_b", "AMD RYZEN 5 PRO 8600G UP TO 5GHZ 6-CORES 12-THREADS) 16M CACHE", "AMD", 78000, "2026-12-16", specs_common, {}),
    ]

    df_est = ml3_apply.estimate_missing_scores(
        parts,
        "cpu_mt",
        sel,
        manual_entry_path=m_csv,
        update_manual_template=False,
    ).set_index("part_id")

    k_8500_a = str(df_est.loc["shop_a:cpu:0011", "benchmark_key"])
    k_8500_b = str(df_est.loc["shop_b:cpu:0010", "benchmark_key"])
    k_8600_a = str(df_est.loc["shop_a:cpu:0013", "benchmark_key"])
    k_8600_b = str(df_est.loc["shop_b:cpu:0012", "benchmark_key"])

    # Identical SKUs across Shop A & Shop B share one est: key
    assert k_8500_a == k_8500_b
    assert k_8600_a == k_8600_b
    # Distinct CPU models NEVER collide on another CPU's est: key
    assert k_8500_a != k_8600_a
    assert k_8500_a.startswith("est:") and "8500g" in k_8500_a
    assert k_8600_a.startswith("est:") and "pro 8600g" in k_8600_a


# ---------------------------------------------------------------------------
# 6. AST purity check: neither app/app.py nor api/*.py imports ml3_apply or ml3_regression
# ---------------------------------------------------------------------------
def test_app_and_api_never_import_ml3_apply_or_regression() -> None:
    forbidden = {
        "ml3_apply",
        "ml3_regression",
        "price_model",
        "match_model",
        "weight_learning",
        "expert_study",
        "refresh_pipeline",
    }
    targets = [PROJECT_ROOT / "app" / "app.py", *sorted((PROJECT_ROOT / "api").glob("*.py"))]
    for path in targets:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        names: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    names.update(a.name.split("."))
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    names.update(node.module.split("."))
                for a in node.names:
                    names.add(a.name)
        overlap = names & forbidden
        assert not overlap, f"{path.name} imports forbidden offline ML modules: {sorted(overlap)}"


# ---------------------------------------------------------------------------
# Phase 3.1: out-of-sample interval coverage
# ---------------------------------------------------------------------------
def test_out_of_sample_coverage_never_uses_the_test_years() -> None:
    """Changing only 2024+ scores may change the coverage, never the model choice or interval width."""
    df = ml3_regression.build_cpu_mt_dataset()
    base = ml3_apply.out_of_sample_coverage("cpu_mt", df=df)
    assert base["calibration_years"] == [2022, 2023]
    assert base["n_fit"] + base["n_calibration"] + base["n_test"] == len(df)
    assert base["covered"] + base["actual_above_interval"] + base["actual_below_interval"] == base["n_test"]
    assert base["ci95_low"] <= base["coverage"] <= base["ci95_high"]

    moved = df.copy()
    moved.loc[moved["release_year"].astype(int) >= config.ML3_NEWGEN_YEAR, "cpu_mt"] += 1e6
    after = ml3_apply.out_of_sample_coverage("cpu_mt", df=moved)
    assert (after["chosen_model"], after["conformal_q"]) == (base["chosen_model"], base["conformal_q"])
    assert after["covered"] == 0 and after["actual_above_interval"] == after["n_test"]


def test_live_ml3_interval_width_matches_the_published_snapshot() -> None:
    sel = ml3_apply.select_model("cpu_mt", "unit_test", save_artifacts=False)
    path = config.SNAPSHOTS_DIR / "2026-12-16_1" / "models" / "ml3_cpu_mt_2026-12-16_1_metrics.json"
    published = json.loads(path.read_text(encoding="utf-8"))
    assert sel["interval"] == published["interval"]
    assert sel["chosen_model"] == published["chosen_model"]
