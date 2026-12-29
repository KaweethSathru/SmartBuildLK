"""Offline ML-3 live integration: model selection, split-conformal intervals, and catalogue application
(v3.6 Addendum Sections 24.1 & 28.4).

Offline module ONLY — NEVER imported by ``app/app.py`` or ``api/`` (Section 24 rule 2 & 28.5).
CLI:
    python -m src.ml3_apply --metric cpu_mt --snapshot 2026-11-14_1
"""
from __future__ import annotations

import argparse
import csv
import json
import math
from pathlib import Path
from typing import Any, Mapping, Optional

import joblib
import numpy as np
import pandas as pd
from scipy.stats import binomtest
from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error, r2_score
from sklearn.model_selection import train_test_split

from src import config, data_loader, ml3_regression, prices, reference_set, tiers
from src.models import Part, ShopId

SUPPORTED_ML3_METRICS: tuple[str, ...] = ("cpu_mt", "gpu_compute")
SIMPLICITY_ORDER: tuple[str, ...] = ("linear", "ensemble_mean", "random_forest")
TIE_TOLERANCE_PP: float = 1.0


def _metric_feature_spec(metric: str) -> tuple[tuple[str, ...], tuple[str, ...], str]:
    if metric == "cpu_mt":
        return ml3_regression.CPU_NUM_FEATURES, ml3_regression.CPU_CAT_FEATURES, "cpu_mt"
    if metric == "gpu_compute":
        return ml3_regression.GPU_NUM_FEATURES, ml3_regression.GPU_CAT_FEATURES, "gpu_compute"
    raise ValueError(f"Unsupported ML-3 metric {metric!r}; expected one of {SUPPORTED_ML3_METRICS}")


def _build_training_df(metric: str) -> pd.DataFrame:
    if metric == "cpu_mt":
        return ml3_regression.build_cpu_mt_dataset()
    if metric == "gpu_compute":
        return ml3_regression.build_gpu_compute_dataset()
    raise ValueError(f"Unsupported ML-3 metric {metric!r}; expected one of {SUPPORTED_ML3_METRICS}")


def _mape_pct(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    y_t = np.asarray(y_true, dtype=float)
    y_p = np.asarray(y_pred, dtype=float)
    denom = np.where(np.abs(y_t) < 1e-9, 1e-9, np.abs(y_t))
    return float(np.mean(np.abs(y_t - y_p) / denom) * 100.0)


def _fit_candidate_bundle(
    candidate: str,
    X_tr: pd.DataFrame,
    y_tr: np.ndarray,
    num_cols: tuple[str, ...],
    cat_cols: tuple[str, ...],
) -> dict[str, Any]:
    """Fit one candidate model family cleanly for deterministic prediction and joblib persistence."""
    if candidate == "linear":
        pipe = ml3_regression._make_pipeline(num_cols, cat_cols, LinearRegression())
        pipe.fit(X_tr, y_tr)
        return {"candidate": "linear", "linear": pipe}
    if candidate == "random_forest":
        rf = RandomForestRegressor(n_estimators=200, random_state=config.RANDOM_SEED, n_jobs=1)
        pipe = ml3_regression._make_pipeline(num_cols, cat_cols, rf)
        pipe.fit(X_tr, y_tr)
        return {"candidate": "random_forest", "random_forest": pipe}
    if candidate == "ensemble_mean":
        lin_pipe = ml3_regression._make_pipeline(num_cols, cat_cols, LinearRegression())
        lin_pipe.fit(X_tr, y_tr)
        rf = RandomForestRegressor(n_estimators=200, random_state=config.RANDOM_SEED, n_jobs=1)
        rf_pipe = ml3_regression._make_pipeline(num_cols, cat_cols, rf)
        rf_pipe.fit(X_tr, y_tr)
        return {"candidate": "ensemble_mean", "linear": lin_pipe, "random_forest": rf_pipe}
    raise ValueError(f"Unknown ML-3 candidate {candidate!r}")


def _predict_bundle(bundle: Mapping[str, Any], X: pd.DataFrame) -> np.ndarray:
    cand = bundle["candidate"]
    if cand == "linear":
        return np.asarray(bundle["linear"].predict(X), dtype=float)
    if cand == "random_forest":
        return np.asarray(bundle["random_forest"].predict(X), dtype=float)
    if cand == "ensemble_mean":
        p_lin = np.asarray(bundle["linear"].predict(X), dtype=float)
        p_rf = np.asarray(bundle["random_forest"].predict(X), dtype=float)
        return 0.5 * (p_lin + p_rf)
    raise ValueError(f"Unknown candidate in bundle: {cand!r}")


def choose_best_candidate(
    newest_gen_metrics: Mapping[str, Mapping[str, float]],
    tie_tolerance_pp: float = TIE_TOLERANCE_PP,
) -> str:
    """Section 24.1.4: lowest newest-gen MAPE; ties within 1 pp prefer linear < ensemble_mean < random_forest."""
    available = [c for c in SIMPLICITY_ORDER if c in newest_gen_metrics]
    if not available:
        raise ValueError("No candidate metrics provided for model selection.")
    best_mape = min(float(newest_gen_metrics[c]["mape"]) for c in available)
    for cand in SIMPLICITY_ORDER:
        if cand in newest_gen_metrics and float(newest_gen_metrics[cand]["mape"]) <= best_mape + tie_tolerance_pp:
            return cand
    return available[0]


def compute_conformal_interval(
    abs_residuals: np.ndarray,
    coverage: float = config.ML3_INTERVAL_COVERAGE,
    bootstrap_n: int = 1000,
) -> dict[str, Any]:
    """Section 24.1.6: finite-sample split-conformal half-width ``q`` and bootstrap coverage.

    ``in_cal_coverage`` and the bootstrap figures reuse the residuals that set ``q``, so they are
    in-sample and reach the target by construction. ``out_of_sample_coverage`` is the honest check.
    """
    res = np.asarray(abs_residuals, dtype=float)
    n_cal = len(res)
    if n_cal == 0:
        raise ValueError("Calibration residual array is empty.")
    rank = min(n_cal, max(1, math.ceil((n_cal + 1) * float(coverage))))
    q = float(np.sort(res)[rank - 1])
    in_cal_cov = float(np.mean(res <= q))

    rng = np.random.default_rng(config.RANDOM_SEED)
    boot_covs = np.empty(bootstrap_n, dtype=float)
    for i in range(bootstrap_n):
        idx = rng.integers(0, n_cal, size=n_cal)
        boot_covs[i] = float(np.mean(res[idx] <= q))

    return {
        "target_coverage": float(coverage),
        "calibration_n": n_cal,
        "conformal_rank": rank,
        "conformal_q": round(q, 2),
        "in_cal_coverage": round(in_cal_cov, 4),
        "bootstrap_n": bootstrap_n,
        "bootstrap_coverage_mean": round(float(np.mean(boot_covs)), 4),
        "bootstrap_ci_low": round(float(np.percentile(boot_covs, 2.5)), 4),
        "bootstrap_ci_high": round(float(np.percentile(boot_covs, 97.5)), 4),
    }


def out_of_sample_coverage(
    metric: str,
    *,
    df: Optional[pd.DataFrame] = None,
    test_from_year: int = config.ML3_NEWGEN_YEAR,
    calibration_years: int = config.ML3_COVERAGE_CALIBRATION_YEARS,
    coverage: float = config.ML3_INTERVAL_COVERAGE,
) -> dict[str, Any]:
    """Interval coverage on parts that played no role in fitting, model choice or interval width.

    Repeats the live procedure one step back in time: fit on the oldest parts, choose the model and
    set ``q`` on the ``calibration_years`` before ``test_from_year``, refit on everything before
    ``test_from_year``, then count how many parts from ``test_from_year`` on fall inside
    ``prediction +/- q``. ``without_refit`` gives the same count for the model that set ``q``.
    """
    num_cols, cat_cols, target_col = _metric_feature_spec(metric)
    data = _build_training_df(metric) if df is None else df
    X = data[list(num_cols) + list(cat_cols)]
    y = data[target_col].astype(float).to_numpy()
    year = data["release_year"].astype(int).to_numpy()
    cal_from = int(test_from_year) - int(calibration_years)
    fit_m, cal_m, test_m = year < cal_from, (year >= cal_from) & (year < test_from_year), year >= test_from_year
    counts = {"n_fit": int(fit_m.sum()), "n_calibration": int(cal_m.sum()), "n_test": int(test_m.sum())}
    if counts["n_fit"] < 10 or counts["n_calibration"] < 3 or counts["n_test"] < 3:
        raise ValueError(f"Too few rows for the {metric} coverage check: {counts}")

    bundles = {c: _fit_candidate_bundle(c, X[fit_m], y[fit_m], num_cols, cat_cols) for c in SIMPLICITY_ORDER}
    cal_preds = {c: _predict_bundle(b, X[cal_m]) for c, b in bundles.items()}
    chosen = choose_best_candidate({c: {"mape": _mape_pct(y[cal_m], p)} for c, p in cal_preds.items()})
    q = float(compute_conformal_interval(np.abs(y[cal_m] - cal_preds[chosen]), coverage, bootstrap_n=1)["conformal_q"])

    def _count(bundle: Mapping[str, Any]) -> dict[str, Any]:
        # Live estimates are clipped at 0 before the interval is added.
        err = y[test_m] - np.maximum(0.0, _predict_bundle(bundle, X[test_m]))
        k = int(np.sum(np.abs(err) <= q))
        ci = binomtest(k, len(err)).proportion_ci(method="wilson")
        return {
            "covered": k,
            "coverage": round(k / len(err), 4),
            "ci95_low": round(float(ci.low), 4),
            "ci95_high": round(float(ci.high), 4),
            "actual_above_interval": int(np.sum(err > q)),
            "actual_below_interval": int(np.sum(err < -q)),
        }

    refit = _fit_candidate_bundle(chosen, X[~test_m], y[~test_m], num_cols, cat_cols)
    return {
        "method": "earlier years set the interval, later years test it",
        "target_coverage": float(coverage),
        "calibration_years": [cal_from, int(test_from_year) - 1],
        "test_from_year": int(test_from_year),
        **counts,
        "chosen_model": chosen,
        "conformal_q": q,
        **_count(refit),
        "without_refit": _count(bundles[chosen]),
    }


def select_model(
    metric: str,
    snapshot_id: str = config.DEFAULT_SNAPSHOT_ID,
    *,
    df: Optional[pd.DataFrame] = None,
    models_dir: Optional[Path] = None,
    save_artifacts: bool = True,
) -> dict[str, Any]:
    """Evaluate candidates on newest-gen & random splits, apply Section 24.1.5 gate, refit & save."""
    num_cols, cat_cols, target_col = _metric_feature_spec(metric)
    used_cols = set(num_cols) | set(cat_cols)
    leak = used_cols & ml3_regression.FORBIDDEN_LEAKAGE_COLS
    if leak:
        raise ValueError(f"Leakage columns detected: {sorted(leak)}")

    data = _build_training_df(metric) if df is None else df.copy()
    feat_cols = list(num_cols) + list(cat_cols)
    X = data[feat_cols]
    y = data[target_col].astype(float).to_numpy()

    X_tr_r, X_te_r, y_tr_r, y_te_r = train_test_split(
        X, y, test_size=0.20, random_state=config.RANDOM_SEED,
    )
    new_mask = data["release_year"].astype(int) >= config.ML3_NEWGEN_YEAR
    X_tr_g, y_tr_g = X[~new_mask], y[~new_mask]
    X_te_g, y_te_g = X[new_mask], y[new_mask]
    if len(X_te_g) < 3 or len(X_tr_g) < 10:
        raise ValueError(
            f"Insufficient newest-generation rows (release_year >= {config.ML3_NEWGEN_YEAR}) "
            f"for {metric}: train={len(X_tr_g)}, test={len(X_te_g)}"
        )

    med_g = float(np.median(y_tr_g))
    med_mae_g = float(mean_absolute_error(y_te_g, np.full_like(y_te_g, med_g)))
    med_r = float(np.median(y_tr_r))
    med_mae_r = float(mean_absolute_error(y_te_r, np.full_like(y_te_r, med_r)))

    random_metrics: dict[str, dict[str, float]] = {}
    newgen_metrics: dict[str, dict[str, float]] = {}
    newgen_preds: dict[str, np.ndarray] = {}

    for cand in SIMPLICITY_ORDER:
        b_r = _fit_candidate_bundle(cand, X_tr_r, y_tr_r, num_cols, cat_cols)
        p_r = _predict_bundle(b_r, X_te_r)
        random_metrics[cand] = {
            "r2": round(float(r2_score(y_te_r, p_r)), 4),
            "mae": round(float(mean_absolute_error(y_te_r, p_r)), 2),
            "mape": round(_mape_pct(y_te_r, p_r), 2),
        }

        b_g = _fit_candidate_bundle(cand, X_tr_g, y_tr_g, num_cols, cat_cols)
        p_g = _predict_bundle(b_g, X_te_g)
        newgen_preds[cand] = p_g
        newgen_metrics[cand] = {
            "r2": round(float(r2_score(y_te_g, p_g)), 4),
            "mae": round(float(mean_absolute_error(y_te_g, p_g)), 2),
            "mape": round(_mape_pct(y_te_g, p_g), 2),
        }

    chosen = choose_best_candidate(newgen_metrics)
    wm = newgen_metrics[chosen]

    gate_reasons: list[str] = []
    if wm["r2"] < config.ML3_MIN_NEWGEN_R2:
        gate_reasons.append(
            f"newest-gen R2 {wm['r2']:.4f} < ML3_MIN_NEWGEN_R2 ({config.ML3_MIN_NEWGEN_R2:.2f})"
        )
    if wm["mape"] > config.ML3_MAX_NEWGEN_MAPE:
        gate_reasons.append(
            f"newest-gen MAPE {wm['mape']:.2f}% > ML3_MAX_NEWGEN_MAPE ({config.ML3_MAX_NEWGEN_MAPE:.1f}%)"
        )
    if wm["mae"] >= med_mae_g:
        gate_reasons.append(
            f"newest-gen MAE {wm['mae']:.2f} did not beat median baseline MAE ({med_mae_g:.2f})"
        )
    gate_passed = len(gate_reasons) == 0

    abs_res = np.abs(y_te_g - newgen_preds[chosen])
    interval = compute_conformal_interval(abs_res, coverage=config.ML3_INTERVAL_COVERAGE)

    # Refit chosen model on ALL wider-dataset rows (Section 24.1.4 step 4)
    final_bundle = _fit_candidate_bundle(chosen, X, y, num_cols, cat_cols)

    out_dir = models_dir if models_dir is not None else config.MODELS_DIR
    model_path = out_dir / f"ml3_{metric}_{snapshot_id}.joblib"
    metrics_path = out_dir / f"ml3_{metric}_{snapshot_id}_metrics.json"

    selection_json: dict[str, Any] = {
        "metric": metric,
        "snapshot_id": snapshot_id,
        "features": list(feat_cols),
        "num_features": list(num_cols),
        "cat_features": list(cat_cols),
        "n_train_all": int(len(data)),
        "splits": {
            "random_80_20": {"n_train": int(len(X_tr_r)), "n_test": int(len(X_te_r))},
            f"newest_gen_ge_{config.ML3_NEWGEN_YEAR}": {
                "n_train": int(len(X_tr_g)),
                "n_test": int(len(X_te_g)),
            },
        },
        "median_baseline": {
            "random_mae": round(med_mae_r, 2),
            "newgen_mae": round(med_mae_g, 2),
            "newgen_train_median": round(med_g, 2),
        },
        "candidates": {
            cand: {"random": random_metrics[cand], "newgen": newgen_metrics[cand]}
            for cand in SIMPLICITY_ORDER
        },
        "chosen_model": chosen,
        "gate": {
            "passed": gate_passed,
            "min_newgen_r2": config.ML3_MIN_NEWGEN_R2,
            "max_newgen_mape": config.ML3_MAX_NEWGEN_MAPE,
            "reasons": gate_reasons,
        },
        "interval": interval,
        "model_path": str(model_path.name),
    }

    if save_artifacts:
        out_dir.mkdir(parents=True, exist_ok=True)
        joblib.dump(final_bundle, model_path)
        metrics_path.write_text(json.dumps(selection_json, indent=2) + "\n", encoding="utf-8")

    return {
        **selection_json,
        "gate_passed": gate_passed,
        "model_bundle": final_bundle,
        "model_file": str(model_path),
        "metrics_file": str(metrics_path),
    }


def _clean_feature_val(col: str, raw: Any) -> Any:
    if raw is None or (isinstance(raw, float) and pd.isna(raw)):
        return None
    s = str(raw).strip()
    if s == "" or s.lower() in ("none", "nan", "na"):
        return None
    if col == "has_3d_vcache":
        sl = s.lower()
        if sl in ("1", "true", "yes"):
            return 1
        if sl in ("0", "false", "no"):
            return 0
        return None
    if col in ("release_year", "cores", "threads", "tdp_w", "memory_gb"):
        return int(round(float(s)))
    if col in ("boost_clock_ghz", "l3_cache_mb"):
        return float(s)
    return s


def _load_manual_ml3_features(path: Path, metric: str) -> tuple[dict[str, dict[str, Any]], list[dict[str, str]]]:
    """Load verified feature rows from ``05_ml3_features_manual_entry.csv`` without modifying them."""
    if not path.is_file():
        return {}, []
    with path.open("r", newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    lookup: dict[str, dict[str, Any]] = {}
    for row in rows:
        if str(row.get("metric", "")).strip() != metric:
            continue
        pid = str(row.get("product_id", "")).strip()
        norm_name = prices.normalize_product_name(str(row.get("shop_product_name", "")))
        if pid:
            lookup[f"id:{pid}"] = row
        if norm_name:
            lookup[f"name:{norm_name}"] = row
    return lookup, rows


def _write_manual_ml3_template(
    path: Path,
    metric: str,
    feat_cols: list[str],
    missing_rows: list[dict[str, Any]],
) -> None:
    """Append missing-feature parts to ``05_ml3_features_manual_entry.csv`` preserving existing rows."""
    header = ["product_id", "shop", "shop_product_name", "metric", *feat_cols, "source_url", "date_verified"]
    existing_rows: list[dict[str, str]] = []
    seen_keys: set[tuple[str, str]] = set()

    if path.is_file():
        with path.open("r", newline="", encoding="utf-8") as fh:
            reader = csv.DictReader(fh)
            for row in reader:
                existing_rows.append(dict(row))
                k = (str(row.get("product_id", "")).strip(), str(row.get("metric", "")).strip())
                seen_keys.add(k)

    added = False
    for mrow in missing_rows:
        k = (str(mrow["product_id"]), metric)
        if k in seen_keys:
            continue
        out_row = {col: "" for col in header}
        out_row["product_id"] = str(mrow["product_id"])
        out_row["shop"] = str(mrow["shop"])
        out_row["shop_product_name"] = str(mrow["shop_product_name"])
        out_row["metric"] = metric
        for col in feat_cols:
            v = mrow.get(col)
            out_row[col] = "" if v is None else str(v)
        existing_rows.append(out_row)
        seen_keys.add(k)
        added = True

    if not path.is_file() or added:
        path.parent.mkdir(parents=True, exist_ok=True)
        # Preserve any union of columns if file already had columns for another metric
        all_cols = list(header)
        for r in existing_rows:
            for c in r.keys():
                if c not in all_cols:
                    all_cols.append(c)
        with path.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=all_cols, lineterminator="\n")
            writer.writeheader()
            for r in existing_rows:
                writer.writerow({c: r.get(c, "") for c in all_cols})


def _load_fpshq_lookup(metric: str, fpshq_df: Optional[pd.DataFrame]) -> dict[str, dict[str, Any]]:
    if metric == "cpu_mt":
        df = fpshq_df if fpshq_df is not None else data_loader.load_raw_csv("fpshq-cpu-rating-2026.10.10.csv")
        return {ml3_regression._norm_cpu(r["cpu"]): dict(r) for _, r in df.iterrows()}
    if metric == "gpu_compute":
        df = fpshq_df if fpshq_df is not None else data_loader.load_raw_csv("fpshq-gpu-rating-2026.10.13.csv")
        return {ml3_regression._norm_gpu(r["gpu"]): dict(r) for _, r in df.iterrows()}
    return {}


def estimate_missing_scores(
    parts: list[Part],
    metric: str,
    selection: dict[str, Any],
    *,
    manual_entry_path: Optional[Path] = None,
    fpshq_df: Optional[pd.DataFrame] = None,
    update_manual_template: bool = True,
) -> pd.DataFrame:
    """Predict missing ``metric`` scores for stocked parts with complete verified features (Section 24.1)."""
    out_cols = [
        "part_id", "shop", "shop_product_name", "metric",
        "benchmark_key", "score", "type", "est_low", "est_high",
        "est_model", "est_snapshot", "status", "missing_features",
    ]
    if not selection.get("gate_passed", selection.get("gate", {}).get("passed", False)):
        return pd.DataFrame(columns=out_cols)

    target_slot = str(config.METRICS[metric]["category"])
    feat_cols: list[str] = list(selection["features"])
    q = float(selection["interval"]["conformal_q"])
    model_name = str(selection["chosen_model"])
    snapshot_id = str(selection["snapshot_id"])

    bundle = selection.get("model_bundle")
    if bundle is None:
        model_file = Path(selection["model_file"])
        bundle = joblib.load(model_file)

    m_path = manual_entry_path if manual_entry_path is not None else config.ML3_FEATURES_MANUAL_ENTRY_FILE
    manual_lookup, _ = _load_manual_ml3_features(m_path, metric)
    fpshq_lookup = _load_fpshq_lookup(metric, fpshq_df)

    records: list[dict[str, Any]] = []
    missing_for_template: list[dict[str, Any]] = []

    for part in sorted(parts, key=lambda p: p.part_id):
        if part.reference_only or part.slot != target_slot:
            continue
        # Section 24.1.2: NEVER overwrite measured, modelled, or proxy scores
        existing_m = part.metrics.get(metric)
        if existing_m is not None and existing_m.type in ("measured", "modelled", "proxy"):
            continue

        norm_name = prices.normalize_product_name(part.name)
        m_row = manual_lookup.get(f"id:{part.part_id}") or manual_lookup.get(f"name:{norm_name}")

        # FPSHQ raw lookup by verified gaming benchmark_key first, then normalised shop name
        fps_row: Optional[dict[str, Any]] = None
        if metric == "cpu_mt":
            g_metric = part.metrics.get("cpu_gaming")
            if g_metric is not None and g_metric.benchmark_key:
                fps_row = fpshq_lookup.get(ml3_regression._norm_cpu(g_metric.benchmark_key))
            if fps_row is None:
                fps_row = fpshq_lookup.get(ml3_regression._norm_cpu(part.name))
        elif metric == "gpu_compute":
            g_metric = part.metrics.get("gpu_gaming")
            if g_metric is not None and g_metric.benchmark_key:
                fps_row = fpshq_lookup.get(ml3_regression._norm_gpu(g_metric.benchmark_key))
            if fps_row is None:
                fps_row = fpshq_lookup.get(ml3_regression._norm_gpu(part.name))

        resolved: dict[str, Any] = {}
        for col in feat_cols:
            val = None
            # Priority 1: verified manual entry
            if m_row is not None and col in m_row:
                val = _clean_feature_val(col, m_row.get(col))
            # Priority 2: audited FPSHQ raw record (exact source ML-3 trains on, e.g. nominal tdp_w)
            if val is None and fps_row is not None and col in fps_row:
                val = _clean_feature_val(col, fps_row.get(col))
            # Priority 3: verified catalogue spec column (never map MTP processor_power_w to nominal tdp_w!)
            if val is None:
                if col == "brand":
                    val = _clean_feature_val(col, part.brand)
                elif col in part.specs:
                    val = _clean_feature_val(col, part.specs.get(col))
                elif col == "memory_gb" and "vram_gb" in part.specs:
                    val = _clean_feature_val(col, part.specs.get("vram_gb"))
            resolved[col] = val

        missing = [c for c in feat_cols if resolved[c] is None]
        if missing:
            missing_for_template.append({
                "product_id": part.part_id,
                "shop": part.shop,
                "shop_product_name": part.name,
                **resolved,
            })
            records.append({
                "part_id": part.part_id,
                "shop": part.shop,
                "shop_product_name": part.name,
                "metric": metric,
                "benchmark_key": "",
                "score": np.nan,
                "type": "",
                "est_low": np.nan,
                "est_high": np.nan,
                "est_model": "",
                "est_snapshot": "",
                "status": "missing_features",
                "missing_features": ";".join(missing),
            })
            continue

        X_row = pd.DataFrame([{c: resolved[c] for c in feat_cols}])
        raw_pred = float(_predict_bundle(bundle, X_row)[0])
        score_est = round(max(0.0, raw_pred), 1)
        est_low = round(max(0.0, score_est - q), 1)
        est_high = round(score_est + q, 1)

        # Assign each distinct normalised product its own est:<norm_name> key so identical
        # SKUs across Shop A & Shop B share one key while distinct models with identical
        # 8-feature vectors (e.g., Ryzen 5 8500G vs PRO 8600G) never collide on another
        # CPU's name or Model A GroupKFold group (post-audit fix for Section A.4 M016).
        bkey = f"est:{norm_name}"

        records.append({
            "part_id": part.part_id,
            "shop": part.shop,
            "shop_product_name": part.name,
            "metric": metric,
            "benchmark_key": bkey,
            "score": score_est,
            "type": "estimated",
            "est_low": est_low,
            "est_high": est_high,
            "est_model": model_name,
            "est_snapshot": snapshot_id,
            "status": "estimated",
            "missing_features": "",
        })

    if update_manual_template and missing_for_template:
        _write_manual_ml3_template(m_path, metric, feat_cols, missing_for_template)

    return pd.DataFrame(records, columns=out_cols)


def _resolve_processed_dir(snapshot_id: str, processed_dir: Optional[Path]) -> Path:
    if processed_dir is not None:
        return processed_dir
    snap_proc = config.DATA_DIR / "snapshots" / snapshot_id / "processed"
    if snap_proc.is_dir():
        return snap_proc
    return config.PROCESSED_DIR


def _ensure_catalogue_schema(path: Path, snapshot_id: str) -> None:
    """Upgrade a processed catalogue CSV in place to ``config.CATALOGUE_COLUMNS`` preserving all cells."""
    with path.open("r", newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        rows = list(reader)
        existing_cols = list(reader.fieldnames or [])
    if tuple(existing_cols) == config.CATALOGUE_COLUMNS and all(r.get("snapshot_id") for r in rows):
        return
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(config.CATALOGUE_COLUMNS), lineterminator="\n")
        writer.writeheader()
        for r in rows:
            out = {col: r.get(col, "") for col in config.CATALOGUE_COLUMNS}
            if not out["snapshot_id"]:
                out["snapshot_id"] = snapshot_id
            writer.writerow(out)


def apply_estimates(
    snapshot_id: str = config.DEFAULT_SNAPSHOT_ID,
    metric: str = "cpu_mt",
    *,
    processed_dir: Optional[Path] = None,
    models_dir: Optional[Path] = None,
    manual_entry_path: Optional[Path] = None,
    rebuild_reference_and_tiers: bool = True,
    selection_override: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Run ML-3 selection, apply validated estimates to both shop catalogues, and refresh tiers."""
    selection = (
        selection_override
        if selection_override is not None
        else select_model(metric, snapshot_id, models_dir=models_dir, save_artifacts=True)
    )
    proc_dir = _resolve_processed_dir(snapshot_id, processed_dir)
    cat_paths: dict[ShopId, Path] = {
        "shop_a": proc_dir / "catalogue_shop_a.csv",
        "shop_b": proc_dir / "catalogue_shop_b.csv",
    }

    if not selection.get("gate_passed", selection.get("gate", {}).get("passed", False)):
        return {
            "metric": metric,
            "snapshot_id": snapshot_id,
            "chosen_model": selection["chosen_model"],
            "gate_passed": False,
            "gate_reasons": selection["gate"]["reasons"],
            "estimated_rows": 0,
            "missing_feature_rows": 0,
            "measured_tier_changes": 0,
            "changed_parts": [],
        }

    # Ensure catalogue schema includes Step 15 columns before reading/updating
    for p in cat_paths.values():
        _ensure_catalogue_schema(p, snapshot_id)

    cats_before: dict[ShopId, list[Part]] = {
        shop: data_loader.load_catalogue_from_path(p)
        for shop, p in cat_paths.items()
    }
    pre_measured_tiers: dict[str, Optional[int]] = {}
    for shop_parts in cats_before.values():
        for part in shop_parts:
            m = part.metrics.get(metric)
            if m is not None and m.type in ("measured", "modelled"):
                pre_measured_tiers[part.part_id] = m.tier

    all_parts = cats_before["shop_a"] + cats_before["shop_b"]
    est_df = estimate_missing_scores(
        all_parts,
        metric,
        selection,
        manual_entry_path=manual_entry_path,
        update_manual_template=True,
    )
    est_by_id = {
        str(r["part_id"]): r
        for _, r in est_df[est_df["status"] == "estimated"].iterrows()
    }
    missing_rows = est_df[est_df["status"] == "missing_features"]

    written_count = 0
    for shop, path in cat_paths.items():
        with path.open("r", newline="", encoding="utf-8") as fh:
            reader = csv.DictReader(fh)
            rows = list(reader)

        for row in rows:
            pid = row.get("part_id", "").strip()
            existing_type = row.get(f"{metric}_type", "").strip()
            if existing_type in ("measured", "modelled", "proxy"):
                continue
            if pid in est_by_id:
                er = est_by_id[pid]
                row[f"{metric}_key"] = str(er["benchmark_key"])
                row[f"{metric}_score"] = f"{float(er['score']):.1f}"
                row[f"{metric}_type"] = "estimated"
                row[f"{metric}_est_low"] = f"{float(er['est_low']):.1f}"
                row[f"{metric}_est_high"] = f"{float(er['est_high']):.1f}"
                row[f"{metric}_est_model"] = str(er["est_model"])
                row[f"{metric}_est_snapshot"] = str(er["est_snapshot"])
                row["snapshot_id"] = snapshot_id
                written_count += 1

        with path.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(config.CATALOGUE_COLUMNS), lineterminator="\n")
            writer.writeheader()
            for r in rows:
                writer.writerow({c: r.get(c, "") for c in config.CATALOGUE_COLUMNS})

    # Recompute market reference set & tiers when ML3_ESTIMATES_IN_REFERENCE_SET is True (Section 24.1.8)
    changed_parts: list[dict[str, Any]] = []
    if rebuild_reference_and_tiers and config.ML3_ESTIMATES_IN_REFERENCE_SET:
        cats_mid = {
            shop: data_loader.load_catalogue_from_path(p)
            for shop, p in cat_paths.items()
        }
        ref_df = reference_set.build_reference_set(cats_mid["shop_a"], cats_mid["shop_b"])
        ref_path = proc_dir / "market_reference_set.csv"
        reference_set.save_reference_set(ref_df, ref_path)
        if proc_dir.resolve() == config.PROCESSED_DIR.resolve():
            reference_set.save_reference_set(
                ref_df,
                config.INTERIM_DIR / "market_reference_set_real_preview.csv",
            )

        for shop, p in cat_paths.items():
            tiers.populate_catalogue_tiers(p, ref_df)

        cats_after = {
            shop: data_loader.load_catalogue_from_path(p)
            for shop, p in cat_paths.items()
        }
        for shop_parts in cats_after.values():
            for part in shop_parts:
                if part.part_id in pre_measured_tiers:
                    old_t = pre_measured_tiers[part.part_id]
                    new_m = part.metrics.get(metric)
                    new_t = new_m.tier if new_m is not None else None
                    if old_t != new_t:
                        changed_parts.append({
                            "part_id": part.part_id,
                            "name": part.name,
                            "old_tier": old_t,
                            "new_tier": new_t,
                        })

    # Update metrics JSON with application counts if saved on disk
    metrics_file = Path(selection.get("metrics_file", ""))
    if metrics_file.is_file():
        meta = json.loads(metrics_file.read_text(encoding="utf-8"))
        meta["application"] = {
            "estimated_rows": written_count,
            "unique_estimated_keys": int(est_df[est_df["status"] == "estimated"]["benchmark_key"].nunique()),
            "missing_feature_rows": int(len(missing_rows)),
            "measured_tier_changes": len(changed_parts),
        }
        metrics_file.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")

    return {
        "metric": metric,
        "snapshot_id": snapshot_id,
        "chosen_model": selection["chosen_model"],
        "gate_passed": True,
        "gate_reasons": [],
        "estimated_rows": written_count,
        "unique_estimated_keys": int(est_df[est_df["status"] == "estimated"]["benchmark_key"].nunique()),
        "missing_feature_rows": int(len(missing_rows)),
        "measured_tier_changes": len(changed_parts),
        "changed_parts": changed_parts,
        "estimates": est_df.to_dict(orient="records"),
    }


def main(argv: Optional[list[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="Apply validated ML-3 benchmark estimates (v3.6 Step 15).")
    parser.add_argument(
        "--metric",
        default="cpu_mt",
        choices=[*SUPPORTED_ML3_METRICS, "all"],
        help="Target metric to evaluate and apply (or 'all').",
    )
    parser.add_argument(
        "--snapshot",
        default=config.DEFAULT_SNAPSHOT_ID,
        help=f"Snapshot ID (default: {config.DEFAULT_SNAPSHOT_ID}).",
    )
    args = parser.parse_args(argv)
    metrics_to_run = list(SUPPORTED_ML3_METRICS) if args.metric == "all" else [args.metric]
    for m in metrics_to_run:
        res = apply_estimates(snapshot_id=args.snapshot, metric=m)
        print(
            f"[ml3_apply] metric={m} snapshot={args.snapshot} model={res['chosen_model']} "
            f"gate_passed={res['gate_passed']} estimated_rows={res['estimated_rows']} "
            f"missing_features={res['missing_feature_rows']} measured_tier_changes={res['measured_tier_changes']}"
        )
        if res["gate_reasons"]:
            print(f"  gate_reasons: {res['gate_reasons']}")


if __name__ == "__main__":
    main()
