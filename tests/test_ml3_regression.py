"""Tests for Steps 6 & 14: ML-3 go/no-go counts, cpu_mt proxy Spearman check, held-out splits,
optional DL-1 MLPRegressor comparison, and Section 0 rule 6 app independence.
"""
from __future__ import annotations

import ast
import json
import math

import pytest

from src import config, ml3_regression


def test_ml3_go_no_go_counts() -> None:
    cpu_df = ml3_regression.build_cpu_mt_dataset()
    gpu_all = ml3_regression.build_gpu_compute_dataset(desktop_only=False)
    gpu_desk = ml3_regression.build_gpu_compute_dataset(desktop_only=True)

    assert len(cpu_df) >= 100, f"Expected >=100 complete CPU models, got {len(cpu_df)}"
    assert len(gpu_all) == 95
    assert len(gpu_desk) == 76


def test_cpu_mt_proxy_meets_spearman_threshold() -> None:
    cpu_df = ml3_regression.build_cpu_mt_dataset()
    res = ml3_regression.evaluate_cpu_mt_proxy(cpu_df)
    assert res["n"] == len(cpu_df)
    assert res["spearman_rho"] >= config.PROXY_MIN_SPEARMAN
    assert res["accepted"] is True


def test_feature_sets_are_leak_free() -> None:
    all_feats = (
        set(ml3_regression.CPU_NUM_FEATURES)
        | set(ml3_regression.CPU_CAT_FEATURES)
        | set(ml3_regression.GPU_NUM_FEATURES)
        | set(ml3_regression.GPU_CAT_FEATURES)
    )
    assert all_feats.isdisjoint(ml3_regression.FORBIDDEN_LEAKAGE_COLS)

    # Attempting to pass a leakage column must raise ValueError
    cpu_df = ml3_regression.build_cpu_mt_dataset()
    cpu_df["gaming_score"] = 1000.0
    with pytest.raises(ValueError, match="Leakage"):
        ml3_regression.evaluate_regression_models(
            cpu_df,
            (*ml3_regression.CPU_NUM_FEATURES, "gaming_score"),
            ml3_regression.CPU_CAT_FEATURES,
            "cpu_mt",
        )


def test_ml3_held_out_evaluation_random_and_newest_gen() -> None:
    cpu_df = ml3_regression.build_cpu_mt_dataset()
    res = ml3_regression.evaluate_regression_models(
        cpu_df,
        ml3_regression.CPU_NUM_FEATURES,
        ml3_regression.CPU_CAT_FEATURES,
        "cpu_mt",
        newest_year_cutoff=2024,
    )
    mdf = res["metrics_df"]
    assert set(mdf["split"]) == {"random_80_20", "newest_gen_ge_2024"}
    assert set(mdf["model"]) == {"linear_baseline", "random_forest"}
    assert len(mdf) == 4
    for _, row in mdf.iterrows():
        assert row["mae"] >= 0 and row["rmse"] >= row["mae"]
        assert math.isfinite(row["r2"])
    # Random Forest on random split should explain substantial variance (R^2 > 0.7)
    rf_rand = mdf[(mdf["split"] == "random_80_20") & (mdf["model"] == "random_forest")].iloc[0]
    assert rf_rand["r2"] > 0.70


def test_step6_artifacts_exist() -> None:
    assert (config.PROJECT_ROOT / "notebooks" / "05_regression_and_optional_mlp.ipynb").is_file()
    assert (config.REPORTS_DIR / "fig_07_ml3_regression_evaluation.png").is_file()
    assert (config.MODELS_DIR / "ml3_cpu_mt_rf.joblib").is_file()


def test_optional_mlp_regressor_runs_on_held_out_splits() -> None:
    """Step 14 (Section 7.3): Optional DL-1 MLPRegressor runs cleanly on cpu_mt & gpu_compute splits."""
    cpu_df = ml3_regression.build_cpu_mt_dataset()
    gpu_df = ml3_regression.build_gpu_compute_dataset(desktop_only=False)

    for df, nc, cc, tgt in [
        (cpu_df, ml3_regression.CPU_NUM_FEATURES, ml3_regression.CPU_CAT_FEATURES, "cpu_mt"),
        (gpu_df, ml3_regression.GPU_NUM_FEATURES, ml3_regression.GPU_CAT_FEATURES, "gpu_compute"),
    ]:
        res = ml3_regression.evaluate_regression_models(
            df, nc, cc, tgt, newest_year_cutoff=2024, include_mlp=True,
        )
        mdf = res["metrics_df"]
        assert set(mdf["split"]) == {"random_80_20", "newest_gen_ge_2024"}
        assert set(mdf["model"]) == {"linear_baseline", "random_forest", "mlp_regressor"}
        assert len(mdf) == 6
        for _, row in mdf.iterrows():
            assert row["mae"] >= 0 and row["rmse"] >= row["mae"]
            assert math.isfinite(row["r2"])

    ms = ml3_regression.evaluate_mlp_multiseed(
        cpu_df, ml3_regression.CPU_NUM_FEATURES, ml3_regression.CPU_CAT_FEATURES,
        "cpu_mt", newest_year_cutoff=2024, n_seeds=5,
    )
    assert len(ms) == 2
    assert set(ms["split"]) == {"random_80_20", "newest_gen_ge_2024"}
    assert (ms["n_seeds"] == 5).all()
    assert all(math.isfinite(v) for v in ms["r2_mean"])

    # Notebook 05 executed cleanly with DL-1 MLP results
    nb_data = json.loads(
        (config.PROJECT_ROOT / "notebooks" / "05_regression_and_optional_mlp.ipynb").read_text(encoding="utf-8")
    )
    for cell in nb_data["cells"]:
        if cell.get("cell_type") == "code":
            for out in cell.get("outputs", []):
                assert out.get("output_type") != "error", f"Notebook 05 cell error: {out}"
    nb_text = json.dumps(nb_data)
    assert "mlp_regressor" in nb_text


def test_core_app_has_zero_dependency_on_ml3_or_mlp() -> None:
    """Section 0 rule 6 & 7.3: app/app.py and core decision modules must not import ml3_regression or MLP."""
    paths_to_check = [
        config.PROJECT_ROOT / "app" / "app.py",
        config.PROJECT_ROOT / "src" / "rules.py",
        config.PROJECT_ROOT / "src" / "power.py",
        config.PROJECT_ROOT / "src" / "scoring.py",
        config.PROJECT_ROOT / "src" / "optimizer.py",
        config.PROJECT_ROOT / "src" / "recommender.py",
    ]
    forbidden = {"ml3_regression", "sklearn.neural_network", "MLPRegressor"}
    for path in paths_to_check:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not any(f in alias.name for f in forbidden), f"{path.name} imports {alias.name}"
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                names = [a.name for a in node.names]
                assert not any(f in mod for f in forbidden), f"{path.name} imports from {mod}"
                assert not any(n in forbidden for n in names), f"{path.name} imports {names}"
