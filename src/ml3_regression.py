"""ML-3 Benchmark-score regression, DL-1 optional MLP comparison, and cpu_mt proxy validation
(Sections 7.2, 7.3, and 8.1).

Optional predictive ML module (nothing in the core app depends on it, Section 0 rule 6).
Uses ONLY leak-free technical specifications (no benchmark scores, ranks, or prices)
from the wider audited raw datasets to evaluate Linear Regression (baseline),
Random Forest Regressor, and optional DL-1 MLPRegressor on both a random 80/20 split
and a newest-generation held-out split.
"""
from __future__ import annotations

import re
from typing import Any

import numpy as np
import pandas as pd
from scipy import stats
from sklearn.compose import ColumnTransformer, TransformedTargetRegressor
from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error, r2_score, root_mean_squared_error
from sklearn.model_selection import train_test_split
from sklearn.neural_network import MLPRegressor
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from src import config, data_loader

CPU_NUM_FEATURES: tuple[str, ...] = (
    "release_year", "cores", "threads", "boost_clock_ghz", "l3_cache_mb", "has_3d_vcache", "tdp_w",
)
CPU_CAT_FEATURES: tuple[str, ...] = ("brand",)

GPU_NUM_FEATURES: tuple[str, ...] = ("release_year", "memory_gb", "tdp_w")
GPU_CAT_FEATURES: tuple[str, ...] = ("brand", "segment")

FEATURES: dict[str, tuple[str, ...]] = {
    "cpu_mt": CPU_NUM_FEATURES + CPU_CAT_FEATURES,
    "gpu_compute": GPU_NUM_FEATURES + GPU_CAT_FEATURES,
}

# Forbidden target-leakage columns that must NEVER appear in any feature list
FORBIDDEN_LEAKAGE_COLS: frozenset[str] = frozenset({
    "gaming_score", "bench_score", "relative_pct", "rank", "price", "price_lkr",
    "cpu_mt", "gpu_compute", "Median Score",
})


def _norm_cpu(text: str) -> str:
    s = re.sub(r"\(tm\)|\(r\)", " ", str(text).lower())
    s = re.sub(r"[^a-z0-9]+", " ", s)
    s = re.sub(r"\b(amd|intel|processor|cpu|with|radeon|graphics|12th|13th|14th|gen)\b", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _norm_gpu(text: str) -> str:
    s = str(text).lower()
    s = re.sub(r"\b(nvidia|amd|intel|geforce|radeon|arc|gpu|graphics|edition)\b", " ", s)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def build_cpu_mt_dataset() -> pd.DataFrame:
    """Join wider Blender CPU scores with leak-free technical specs from FPSHQ CPU file."""
    bl_cpu = data_loader.load_raw_csv("Blender - Open Data_cpu.csv")
    fps_cpu = data_loader.load_raw_csv("fpshq-cpu-rating-2026.10.10.csv")

    bl_entries = [
        (_norm_cpu(r["Device Name"]), str(r["Device Name"]), float(r["Median Score"]))
        for _, r in bl_cpu.iterrows()
    ]

    def _match(key: str):
        for nk, orig, sc in bl_entries:
            if nk == key:
                return orig, sc
        pat = re.compile(r"^" + re.escape(key) + r"(?:\s+\d+\s+core\b|\s+\d+\s+\d+ghz\b|\s*$)")
        for nk, orig, sc in bl_entries:
            if pat.search(nk):
                return orig, sc
        return None

    rows: list[dict[str, Any]] = []
    for _, r in fps_cpu.iterrows():
        hit = _match(_norm_cpu(r["cpu"]))
        if hit is None:
            continue
        rows.append({
            "model_name": str(r["cpu"]),
            "blender_name": hit[0],
            "brand": str(r["brand"]),
            "release_year": r["release_year"],
            "cores": r["cores"],
            "threads": r["threads"],
            "boost_clock_ghz": r["boost_clock_ghz"],
            "l3_cache_mb": r["l3_cache_mb"],
            "has_3d_vcache": int(bool(r["has_3d_vcache"])),
            "tdp_w": r["tdp_w"],
            "cpu_mt": hit[1],
        })

    df = pd.DataFrame(rows).drop_duplicates(subset=["blender_name"]).reset_index(drop=True)
    return df.dropna(subset=[*CPU_NUM_FEATURES, *CPU_CAT_FEATURES, "cpu_mt"]).reset_index(drop=True)


def build_gpu_compute_dataset(desktop_only: bool = False) -> pd.DataFrame:
    """Join wider Blender GPU scores with leak-free technical specs from FPSHQ GPU file."""
    bl_gpu = data_loader.load_raw_csv("Blender - Open Data_gpu.csv")
    fps_gpu = data_loader.load_raw_csv("fpshq-gpu-rating-2026.10.13.csv")

    bl_map = {
        _norm_gpu(r["Device Name"]): (str(r["Device Name"]), float(r["Median Score"]))
        for _, r in bl_gpu.iterrows()
    }

    rows: list[dict[str, Any]] = []
    for _, r in fps_gpu.iterrows():
        seg = str(r.get("segment", "")).lower()
        if desktop_only and seg != "desktop":
            continue
        hit = bl_map.get(_norm_gpu(r["gpu"]))
        if hit is None:
            continue
        rows.append({
            "model_name": str(r["gpu"]),
            "blender_name": hit[0],
            "brand": str(r["brand"]),
            "segment": seg,
            "release_year": r["release_year"],
            "memory_gb": r["memory_gb"],
            "tdp_w": r["tdp_w"],
            "gpu_compute": hit[1],
        })

    df = pd.DataFrame(rows).drop_duplicates(subset=["blender_name"]).reset_index(drop=True)
    return df.dropna(subset=[*GPU_NUM_FEATURES, *GPU_CAT_FEATURES, "gpu_compute"]).reset_index(drop=True)


def evaluate_cpu_mt_proxy(cpu_df: pd.DataFrame) -> dict[str, Any]:
    """Validate the Section 8.1 cpu_mt proxy (``threads * boost_clock_ghz``) against ``PROXY_MIN_SPEARMAN``."""
    proxy = cpu_df["threads"].astype(float) * cpu_df["boost_clock_ghz"].astype(float)
    rho, pval = stats.spearmanr(proxy, cpu_df["cpu_mt"].astype(float))
    return {
        "n": len(cpu_df),
        "spearman_rho": round(float(rho), 4),
        "p_value": float(pval),
        "threshold": config.PROXY_MIN_SPEARMAN,
        "accepted": bool(float(rho) >= config.PROXY_MIN_SPEARMAN),
    }


def _make_pipeline(num_cols: tuple[str, ...], cat_cols: tuple[str, ...], estimator: Any) -> Pipeline:
    pre = ColumnTransformer(
        transformers=[
            ("num", StandardScaler(), list(num_cols)),
            ("cat", OneHotEncoder(handle_unknown="ignore"), list(cat_cols)),
        ]
    )
    return Pipeline([("prep", pre), ("model", estimator)])


def _make_mlp_estimator(random_state: int) -> TransformedTargetRegressor:
    """Two-hidden-layer MLPRegressor (Section 7.3) with standardised target for stable convergence."""
    return TransformedTargetRegressor(
        regressor=MLPRegressor(
            hidden_layer_sizes=(64, 32),
            max_iter=1500,
            early_stopping=True,
            random_state=random_state,
        ),
        transformer=StandardScaler(),
    )


def evaluate_regression_models(
    df: pd.DataFrame,
    num_cols: tuple[str, ...],
    cat_cols: tuple[str, ...],
    target_col: str,
    newest_year_cutoff: int = 2024,
    include_mlp: bool = False,
) -> dict[str, Any]:
    """Evaluate Linear Regression (baseline), Random Forest, and optional DL-1 MLPRegressor
    on random 80/20 & newest-generation held-out splits.
    """
    used_cols = set(num_cols) | set(cat_cols)
    leak = used_cols & FORBIDDEN_LEAKAGE_COLS
    if leak:
        raise ValueError(f"Leakage columns detected in features: {sorted(leak)}")

    X = df[list(num_cols) + list(cat_cols)]
    y = df[target_col].astype(float).to_numpy()

    # Split 1: Random 80/20 held-out split
    X_tr_r, X_te_r, y_tr_r, y_te_r = train_test_split(
        X, y, test_size=0.20, random_state=config.RANDOM_SEED,
    )
    # Split 2: Newest-generation held-out split (release_year >= cutoff)
    new_mask = df["release_year"].astype(int) >= newest_year_cutoff
    X_tr_g, y_tr_g = X[~new_mask], y[~new_mask]
    X_te_g, y_te_g = X[new_mask], y[new_mask]

    splits = {
        "random_80_20": (X_tr_r, X_te_r, y_tr_r, y_te_r),
        f"newest_gen_ge_{newest_year_cutoff}": (X_tr_g, X_te_g, y_tr_g, y_te_g),
    }

    metrics_rows: list[dict[str, Any]] = []
    fitted: dict[tuple[str, str], Any] = {}
    predictions: dict[tuple[str, str], tuple[np.ndarray, np.ndarray]] = {}

    for split_name, (X_tr, X_te, y_tr, y_te) in splits.items():
        if len(X_te) < 3 or len(X_tr) < 10:
            continue
        models: dict[str, Any] = {
            "linear_baseline": LinearRegression(),
            "random_forest": RandomForestRegressor(
                n_estimators=200, random_state=config.RANDOM_SEED, n_jobs=1,
            ),
        }
        if include_mlp:
            models["mlp_regressor"] = _make_mlp_estimator(config.RANDOM_SEED)

        for model_name, est in models.items():
            pipe = _make_pipeline(num_cols, cat_cols, est)
            pipe.fit(X_tr, y_tr)
            y_pred = pipe.predict(X_te)
            mae = float(mean_absolute_error(y_te, y_pred))
            rmse = float(root_mean_squared_error(y_te, y_pred))
            r2 = float(r2_score(y_te, y_pred))
            metrics_rows.append({
                "target": target_col,
                "split": split_name,
                "model": model_name,
                "n_train": len(X_tr),
                "n_test": len(X_te),
                "mae": round(mae, 2),
                "rmse": round(rmse, 2),
                "r2": round(r2, 4),
            })
            fitted[(split_name, model_name)] = pipe
            predictions[(split_name, model_name)] = (y_te, y_pred)

    return {
        "metrics_df": pd.DataFrame(metrics_rows),
        "fitted": fitted,
        "predictions": predictions,
    }


def evaluate_mlp_multiseed(
    df: pd.DataFrame,
    num_cols: tuple[str, ...],
    cat_cols: tuple[str, ...],
    target_col: str,
    newest_year_cutoff: int = 2024,
    n_seeds: int = 5,
) -> pd.DataFrame:
    """Train DL-1 MLPRegressor across ``n_seeds`` seeds and report mean/std spread (Section 7.3)."""
    used_cols = set(num_cols) | set(cat_cols)
    leak = used_cols & FORBIDDEN_LEAKAGE_COLS
    if leak:
        raise ValueError(f"Leakage columns detected in features: {sorted(leak)}")

    X = df[list(num_cols) + list(cat_cols)]
    y = df[target_col].astype(float).to_numpy()

    X_tr_r, X_te_r, y_tr_r, y_te_r = train_test_split(
        X, y, test_size=0.20, random_state=config.RANDOM_SEED,
    )
    new_mask = df["release_year"].astype(int) >= newest_year_cutoff
    splits = {
        "random_80_20": (X_tr_r, X_te_r, y_tr_r, y_te_r),
        f"newest_gen_ge_{newest_year_cutoff}": (X[~new_mask], X[new_mask], y[~new_mask], y[new_mask]),
    }

    rows: list[dict[str, Any]] = []
    seeds = [config.RANDOM_SEED + i for i in range(n_seeds)]
    for split_name, (X_tr, X_te, y_tr, y_te) in splits.items():
        if len(X_te) < 3 or len(X_tr) < 10:
            continue
        maes, rmses, r2s = [], [], []
        for seed in seeds:
            pipe = _make_pipeline(num_cols, cat_cols, _make_mlp_estimator(seed))
            pipe.fit(X_tr, y_tr)
            y_pred = pipe.predict(X_te)
            maes.append(float(mean_absolute_error(y_te, y_pred)))
            rmses.append(float(root_mean_squared_error(y_te, y_pred)))
            r2s.append(float(r2_score(y_te, y_pred)))
        rows.append({
            "target": target_col,
            "split": split_name,
            "n_seeds": n_seeds,
            "mae_mean": round(float(np.mean(maes)), 2),
            "mae_std": round(float(np.std(maes)), 2),
            "rmse_mean": round(float(np.mean(rmses)), 2),
            "rmse_std": round(float(np.std(rmses)), 2),
            "r2_mean": round(float(np.mean(r2s)), 4),
            "r2_std": round(float(np.std(r2s)), 4),
        })
    return pd.DataFrame(rows)
