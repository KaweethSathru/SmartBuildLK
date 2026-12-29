"""Model A — Fair Price Model / Hedonic Pricing (v3.6 Addendum Section 24.2 & 28.4).

Offline module only: NEVER imported by ``app/app.py`` or ``api/*.py`` (Section 28.5).

For each of the 9 component slots, builds a unified-product training table (one row per
normalised product name, target ``y = ln(mean price across shops)``; shop is never a
feature and no price-derived feature is ever used), runs repeated grouped 5-fold CV
across four candidates (``median_baseline``, ``ridge``, ``random_forest``, ``hist_gb``),
applies the Section 24.2.6 acceptance gate, and publishes strictly out-of-fold (OOF)
expected LKR prices and finite-sample conformal 80% intervals into the shop catalogues.

Public API (Section 28.4):
    build_training_table(cats, slot) -> pd.DataFrame
    evaluate_candidates(table, slot) -> dict
    fit_and_predict_oof(table, slot, model_name) -> pd.DataFrame
    apply_fair_prices(snapshot_id) -> dict

CLI:
    python -m src.price_model --snapshot 2026-11-14_1
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import re
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterator, Literal, Mapping, Optional

import joblib
import numpy as np
import pandas as pd
from scipy.stats import binomtest
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingRegressor, RandomForestRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import RidgeCV
from sklearn.metrics import r2_score
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from src import config, data_loader, prices
from src.models import Part, ShopId

ALL_SLOTS: tuple[str, ...] = (
    "cpu", "cooler", "motherboard", "ram", "ssd", "hdd", "gpu", "psu", "case",
)
CANDIDATE_MODELS: tuple[str, ...] = ("median_baseline", "ridge", "random_forest", "hist_gb")
MODEL_COMPLEXITY_ORDER: tuple[str, ...] = ("ridge", "random_forest", "hist_gb")
HIST_GB_MIN_SAMPLES_LEAF: int = 5  # Small-sample leaf size (n=22..59 slots; approved in DECISIONS.md)

# Section 24.2.3 feature definitions (strictly verified specs + tested regex name tokens)
SLOT_FEATURES: dict[str, dict[str, tuple[str, ...]]] = {
    "cpu": {
        "num": (
            "cores", "threads", "boost_clock_ghz", "cache_mb",
            "processor_power_w", "cpu_gaming_score", "cpu_mt_score", "release_year",
        ),
        "cat": ("socket", "brand", "integrated_graphics"),
        "tokens": ("x3d", "unlocked"),
    },
    "gpu": {
        "num": ("gpu_gaming_score", "gpu_compute_score", "vram_gb", "board_power_w", "length_mm"),
        "cat": ("brand",),
        "tokens": ("oc", "rgb", "white"),
    },
    "motherboard": {
        "num": ("board_class",),
        "cat": ("socket", "chipset", "memory_type", "form_factor", "brand"),
        "tokens": ("wifi",),
    },
    "ram": {
        "num": ("capacity_gb", "speed_mhz", "module_count"),
        "cat": ("ddr_generation", "brand"),
        "tokens": ("rgb",),
    },
    "ssd": {
        "num": ("capacity_gb",),
        "cat": ("storage_type", "brand"),
        "tokens": (),
    },
    "hdd": {
        "num": ("capacity_gb",),
        "cat": ("brand",),
        "tokens": ("surveillance",),
    },
    "psu": {
        "num": ("rated_wattage_w",),
        "cat": ("brand",),
        "tokens": ("gold", "bronze", "platinum", "modular"),
    },
    "case": {
        "num": ("case_class", "max_gpu_length_mm", "max_cooler_height_mm"),
        "cat": ("brand",),
        "tokens": ("glass", "argb"),
    },
    "cooler": {
        "num": ("supported_power_w", "cooler_height_mm"),
        "cat": ("brand",),
        "tokens": ("dual_tower", "argb"),
    },
}

# Explicit regexes for parsed name tokens (spec_source = parsed_name; Section 24.2.3)
TOKEN_PATTERNS: dict[str, re.Pattern[str]] = {
    "x3d": re.compile(r"(?:\b\d{4}x3d\b|\bx3d\b)", re.I),
    "unlocked": re.compile(
        r"(?:\b\d{4,5}(?:x|xt|k|kf|ks)\b|\b(?:ultra\s+[579]\s+\d{3}k)\b)",
        re.I,
    ),
    "oc": re.compile(r"\boc\b|overclock", re.I),
    "rgb": re.compile(r"\b(?:a-?rgb|frgb|drgb|rgb)\b", re.I),
    "white": re.compile(r"\b(?:white|snow|ice)\b", re.I),
    "wifi": re.compile(r"\bwi-?fi\b", re.I),
    "surveillance": re.compile(r"\b(?:skyhawk|purple|surveillance)\b", re.I),
    "gold": re.compile(r"\bgold\b", re.I),
    "bronze": re.compile(r"\bbronze\b", re.I),
    "platinum": re.compile(r"\bplatinum\b", re.I),
    "modular": re.compile(r"(?<!non-)(?<!non\s)\bmodular\b", re.I),
    "glass": re.compile(r"\b(?:tempered\s*glass|glass|tg)\b", re.I),
    "argb": re.compile(r"\b(?:a-?rgb|frgb|drgb)\b", re.I),
    "dual_tower": re.compile(r"\bdual[\s-]*tower\b", re.I),
}

META_COLUMNS: frozenset[str] = frozenset({
    "norm_name", "name", "group_id", "mean_price_lkr", "y", "price_flagged", "n_shops",
})


def parse_name_tokens(name: str, token_names: tuple[str, ...] | list[str]) -> dict[str, int]:
    """Extract binary regex name-token features (0/1) for a product name."""
    return {
        f"tok_{tok}": (1 if TOKEN_PATTERNS[tok].search(name) else 0)
        for tok in token_names
    }


def _slot_group_id(part: Part, norm_name: str, slot: str) -> str:
    """Group key so identical CPU models or GPU chips never split across train/test (24.2.5)."""
    if slot == "cpu":
        m_mt = part.metrics.get("cpu_mt")
        if m_mt is not None and m_mt.benchmark_key:
            return str(m_mt.benchmark_key)
        m_g = part.metrics.get("cpu_gaming")
        if m_g is not None and m_g.benchmark_key:
            return str(m_g.benchmark_key)
        return norm_name
    if slot == "gpu":
        m_g = part.metrics.get("gpu_gaming")
        if m_g is not None and m_g.benchmark_key:
            return str(m_g.benchmark_key)
        return norm_name
    return norm_name


def build_training_table(
    cats: Mapping[ShopId, list[Part]],
    slot: str,
    *,
    flag_pct: float = config.PRICE_FLAG_PCT,
) -> pd.DataFrame:
    """Build one row per unified product for ``slot`` (Section 24.2.2 & 28.4).

    Target ``y = ln(mean price across shops that list it)``. Shop is NEVER a feature and
    no price-derived feature is ever added. Rows exceeding ``flag_pct`` between shops are
    marked ``price_flagged = True`` so they are excluded from training while still receiving
    predictions.
    """
    if slot not in SLOT_FEATURES:
        raise ValueError(f"Unknown slot {slot!r}; expected one of {ALL_SLOTS}")

    grouped: dict[str, dict[ShopId, Part]] = defaultdict(dict)
    for shop_id in ("shop_a", "shop_b"):
        s_id: ShopId = shop_id  # type: ignore[assignment]
        for part in cats.get(s_id, []):
            if part.reference_only or part.slot != slot:
                continue
            norm = prices.normalize_product_name(part.name)
            grouped[norm][s_id] = part

    spec_def = SLOT_FEATURES[slot]
    rows: list[dict[str, Any]] = []

    for norm in sorted(grouped):
        by_shop = grouped[norm]
        rep = by_shop.get("shop_a") or by_shop.get("shop_b")
        assert rep is not None
        shop_prices = [int(p.price_lkr) for p in by_shop.values()]
        mean_price = float(np.mean(shop_prices))

        price_flagged = False
        if "shop_a" in by_shop and "shop_b" in by_shop:
            pa = int(by_shop["shop_a"].price_lkr)
            pb = int(by_shop["shop_b"].price_lkr)
            pct_diff = abs(pb - pa) / max(pa, pb) * 100.0
            price_flagged = pct_diff > float(flag_pct)

        row: dict[str, Any] = {
            "norm_name": norm,
            "name": rep.name,
            "group_id": _slot_group_id(rep, norm, slot),
            "mean_price_lkr": mean_price,
            "y": math.log(mean_price),
            "price_flagged": price_flagged,
            "n_shops": len(by_shop),
        }

        for col in spec_def["num"]:
            if col.endswith("_score"):
                metric_name = col[:-6]
                m = rep.metrics.get(metric_name)
                row[col] = float(m.score) if (m is not None and m.score is not None) else np.nan
            else:
                v = rep.specs.get(col)
                row[col] = float(v) if v is not None else np.nan

        for col in spec_def["cat"]:
            if col == "brand":
                raw_b = (rep.brand or "").strip().lower()
                row[col] = raw_b if raw_b else "unknown"
            elif col == "integrated_graphics":
                v = rep.specs.get(col)
                row[col] = "unknown" if v is None else ("true" if bool(v) else "false")
            else:
                v = rep.specs.get(col)
                row[col] = str(v).strip() if (v is not None and str(v).strip()) else "unknown"

        row.update(parse_name_tokens(rep.name, spec_def["tokens"]))
        rows.append(row)

    df = pd.DataFrame(rows)
    if df.empty:
        return df

    # Group brands with < 3 training rows into "other" (Section 24.2.3)
    if "brand" in df.columns:
        train_mask = ~df["price_flagged"].astype(bool)
        counts = df.loc[train_mask, "brand"].value_counts()
        rare_brands = set(counts[counts < 3].index) | (set(df["brand"].unique()) - set(counts.index))
        df["brand"] = df["brand"].apply(lambda b: "other" if b in rare_brands else b)

    return df


def active_feature_columns(
    table: pd.DataFrame,
    slot: str,
) -> tuple[list[str], list[str], list[str], list[str]]:
    """Return ``(num_cols, cat_cols, tok_cols, dropped_tokens)`` on non-flagged rows."""
    spec_def = SLOT_FEATURES[slot]
    train_df = table.loc[~table["price_flagged"].astype(bool)] if not table.empty else table

    num_cols = [c for c in spec_def["num"] if c in train_df.columns and train_df[c].notna().any()]
    cat_cols = [c for c in spec_def["cat"] if c in train_df.columns]
    tok_cols: list[str] = []
    dropped_tokens: list[str] = []
    for tok in spec_def["tokens"]:
        col = f"tok_{tok}"
        if col in train_df.columns and int(train_df[col].sum()) > 0:
            tok_cols.append(col)
        else:
            dropped_tokens.append(tok)
    return num_cols, cat_cols, tok_cols, dropped_tokens


def _make_pipeline(
    model_name: str,
    num_cols: list[str],
    cat_cols: list[str],
    tok_cols: list[str],
    *,
    seed: int,
) -> Pipeline:
    """Build a scikit-learn Pipeline for one candidate model (Section 24.2.4)."""
    num_all = list(num_cols) + list(tok_cols)
    transformers: list[tuple[str, Any, list[str]]] = []

    if model_name == "ridge":
        if num_all:
            transformers.append((
                "num",
                Pipeline([("imp", SimpleImputer(strategy="median")), ("sc", StandardScaler())]),
                num_all,
            ))
        if cat_cols:
            transformers.append(("cat", OneHotEncoder(handle_unknown="ignore", sparse_output=False), cat_cols))
        est: Any = RidgeCV(alphas=(0.1, 1.0, 10.0, 100.0))
    elif model_name == "random_forest":
        if num_all:
            transformers.append(("num", SimpleImputer(strategy="median"), num_all))
        if cat_cols:
            transformers.append(("cat", OneHotEncoder(handle_unknown="ignore", sparse_output=False), cat_cols))
        est = RandomForestRegressor(
            n_estimators=500,
            min_samples_leaf=2,
            random_state=seed,
            n_jobs=1,
        )
    elif model_name == "hist_gb":
        if num_all:
            transformers.append(("num", "passthrough", num_all))
        if cat_cols:
            transformers.append(("cat", OneHotEncoder(handle_unknown="ignore", sparse_output=False), cat_cols))
        est = HistGradientBoostingRegressor(
            max_depth=3,
            learning_rate=0.05,
            max_iter=300,
            l2_regularization=1.0,
            min_samples_leaf=HIST_GB_MIN_SAMPLES_LEAF,
            random_state=seed,
        )
    else:
        raise ValueError(f"Unsupported candidate model: {model_name!r}")

    pre = ColumnTransformer(transformers=transformers, remainder="drop")
    return Pipeline([("pre", pre), ("est", est)])


def iter_shuffled_group_splits(
    groups: np.ndarray,
    n_splits: int,
    seed: int,
) -> Iterator[tuple[np.ndarray, np.ndarray]]:
    """Yield deterministic shuffled-order ``GroupKFold`` ``(train_idx, test_idx)`` splits.

    Guarantees no group ever appears in both train and test of any fold.
    """
    rng = np.random.default_rng(seed)
    uniq = np.array(sorted(set(groups.tolist())))
    perm = rng.permutation(uniq)
    rank_map = {g: idx for idx, g in enumerate(perm)}
    idx_order = rng.permutation(len(groups))
    mapped_groups = np.array([rank_map[g] for g in groups[idx_order]])
    gkf = GroupKFold(n_splits=n_splits)
    for tr_rel, te_rel in gkf.split(idx_order, groups=mapped_groups):
        yield idx_order[tr_rel], idx_order[te_rel]


def choose_best_candidate(candidates_metrics: Mapping[str, Mapping[str, float]]) -> str:
    """Pick lowest mean MAPE among models; ties within 1.0pp prefer simpler model (24.2.5)."""
    best_mape = min(float(candidates_metrics[m]["mape_mean"]) for m in MODEL_COMPLEXITY_ORDER)
    for model_name in MODEL_COMPLEXITY_ORDER:
        if float(candidates_metrics[model_name]["mape_mean"]) <= best_mape + 1.0:
            return model_name
    return MODEL_COMPLEXITY_ORDER[0]


def compute_oof_conformal_q(
    y_true_log: np.ndarray,
    y_oof_log: np.ndarray,
    *,
    coverage: float = config.PRICE_MODEL_INTERVAL_COVERAGE,
) -> tuple[float, float]:
    """Finite-sample conformal quantile ``q`` on ``|y - fair_log|`` and empirical coverage (%).

    The coverage is measured on the residuals that set ``q``, so it is in-sample and reaches the
    target by construction. ``nested_interval_coverage`` is the honest check.
    """
    n = len(y_true_log)
    if n == 0:
        return 0.0, 0.0
    abs_resid = np.sort(np.abs(y_true_log - y_oof_log))
    rank = min(n, int(math.ceil((n + 1) * float(coverage))))
    q = float(abs_resid[rank - 1])
    emp_cov = float(np.mean(np.abs(y_true_log - y_oof_log) <= q) * 100.0)
    return q, emp_cov


def round_fair_price_lkr(
    raw_lkr: float,
    *,
    rounding_lkr: int = config.FAIR_PRICE_ROUNDING_LKR,
) -> int:
    """Round predicted LKR price to the nearest ``rounding_lkr`` (whole LKR >= rounding_lkr)."""
    step = max(1, int(rounding_lkr))
    rounded = int(round(float(raw_lkr) / step) * step)
    return max(step, rounded)


def label_shop_price(
    price_lkr: int,
    fair_price_lkr: int,
    low_lkr: int,
    high_lkr: int,
) -> tuple[float, Literal["good_deal", "fair", "overpriced"]]:
    """Compute percentage gap and interval label for one shop row (Section 24.2.7)."""
    gap_pct = round(100.0 * (int(price_lkr) - int(fair_price_lkr)) / max(1, int(fair_price_lkr)), 1)
    if int(price_lkr) < int(low_lkr):
        label: Literal["good_deal", "fair", "overpriced"] = "good_deal"
    elif int(price_lkr) > int(high_lkr):
        label = "overpriced"
    else:
        label = "fair"
    return gap_pct, label


def evaluate_candidates(
    table: pd.DataFrame,
    slot: str,
    *,
    cv_repeats: int = config.PRICE_MODEL_CV_REPEATS,
    seed: int = config.RANDOM_SEED,
    min_rows: int = config.PRICE_MODEL_MIN_ROWS,
    max_mape: float = config.PRICE_MODEL_MAX_MAPE,
    min_gain_pct: float = config.PRICE_MODEL_MIN_GAIN_PCT,
) -> dict[str, Any]:
    """Run grouped repeated 5-fold CV for all 4 candidates and apply Section 24.2.6 gate."""
    train_df = table.loc[~table["price_flagged"].astype(bool)].reset_index(drop=True)
    n_total = len(table)
    n_train = len(train_df)
    n_flagged = int(table["price_flagged"].astype(bool).sum()) if not table.empty else 0
    n_groups = int(train_df["group_id"].nunique()) if not train_df.empty else 0

    num_cols, cat_cols, tok_cols, dropped_tokens = active_feature_columns(table, slot)
    feature_cols = num_cols + cat_cols + tok_cols
    brands = sorted(train_df["brand"].unique().tolist()) if ("brand" in train_df.columns and not train_df.empty) else []

    if n_train < min_rows:
        reason = f"n_train={n_train} < PRICE_MODEL_MIN_ROWS ({min_rows})"
        return {
            "slot": slot,
            "skipped": True,
            "skip_reason": reason,
            "n_total": n_total,
            "n_train": n_train,
            "n_flagged": n_flagged,
            "n_groups": n_groups,
            "n_splits": 0,
            "cv_repeats": cv_repeats,
            "features": {
                "numeric": num_cols,
                "categorical": cat_cols,
                "tokens": tok_cols,
                "dropped_tokens": dropped_tokens,
            },
            "brands": brands,
            "candidates": {},
            "chosen_model": None,
            "mae_gain_pct": None,
            "gate": {"passed": False, "reasons": [reason]},
        }

    n_splits = min(5, n_groups)
    X = train_df[feature_cols]
    y = train_df["y"].to_numpy(dtype=float)
    y_lkr = np.exp(y)
    groups = train_df["group_id"].to_numpy()

    cand_summary: dict[str, dict[str, float]] = {}
    for cname in CANDIDATE_MODELS:
        rep_mae: list[float] = []
        rep_mape: list[float] = []
        rep_medape: list[float] = []
        rep_r2: list[float] = []

        for r in range(cv_repeats):
            r_seed = int(seed) + r
            oof = np.zeros(n_train, dtype=float)
            for tr_idx, te_idx in iter_shuffled_group_splits(groups, n_splits, r_seed):
                if cname == "median_baseline":
                    oof[te_idx] = float(np.median(y[tr_idx]))
                else:
                    pipe = _make_pipeline(cname, num_cols, cat_cols, tok_cols, seed=r_seed)
                    pipe.fit(X.iloc[tr_idx], y[tr_idx])
                    oof[te_idx] = pipe.predict(X.iloc[te_idx])
            pred_lkr = np.exp(oof)
            abs_err = np.abs(pred_lkr - y_lkr)
            ape = abs_err / y_lkr * 100.0
            rep_mae.append(float(np.mean(abs_err)))
            rep_mape.append(float(np.mean(ape)))
            rep_medape.append(float(np.median(ape)))
            rep_r2.append(float(r2_score(y, oof)))

        ddof = 1 if cv_repeats > 1 else 0
        cand_summary[cname] = {
            "mae_mean": round(float(np.mean(rep_mae)), 2),
            "mae_sd": round(float(np.std(rep_mae, ddof=ddof)), 2),
            "mape_mean": round(float(np.mean(rep_mape)), 2),
            "mape_sd": round(float(np.std(rep_mape, ddof=ddof)), 2),
            "medape_mean": round(float(np.mean(rep_medape)), 2),
            "medape_sd": round(float(np.std(rep_medape, ddof=ddof)), 2),
            "log_r2_mean": round(float(np.mean(rep_r2)), 4),
            "log_r2_sd": round(float(np.std(rep_r2, ddof=ddof)), 4),
        }

    chosen = choose_best_candidate(cand_summary)
    base_mae = float(cand_summary["median_baseline"]["mae_mean"])
    win_mae = float(cand_summary[chosen]["mae_mean"])
    win_mape = float(cand_summary[chosen]["mape_mean"])
    mae_gain_pct = round((base_mae - win_mae) / base_mae * 100.0, 2) if base_mae > 0 else 0.0

    gate_reasons: list[str] = []
    if win_mape > float(max_mape):
        gate_reasons.append(f"CV MAPE {win_mape:.2f}% > {float(max_mape):.1f}%")
    if mae_gain_pct < float(min_gain_pct):
        gate_reasons.append(f"MAE gain {mae_gain_pct:.1f}% < {float(min_gain_pct):.1f}%")
    gate_passed = len(gate_reasons) == 0
    if gate_passed:
        gate_reasons.append(
            f"PASS: {chosen} CV MAPE {win_mape:.2f}% <= {float(max_mape):.1f}% "
            f"and MAE gain +{mae_gain_pct:.1f}% >= {float(min_gain_pct):.0f}%"
        )

    return {
        "slot": slot,
        "skipped": False,
        "skip_reason": None,
        "n_total": n_total,
        "n_train": n_train,
        "n_flagged": n_flagged,
        "n_groups": n_groups,
        "n_splits": n_splits,
        "cv_repeats": cv_repeats,
        "features": {
            "numeric": num_cols,
            "categorical": cat_cols,
            "tokens": tok_cols,
            "dropped_tokens": dropped_tokens,
        },
        "brands": brands,
        "candidates": cand_summary,
        "chosen_model": chosen,
        "mae_gain_pct": mae_gain_pct,
        "gate": {"passed": gate_passed, "reasons": gate_reasons},
    }


def fit_and_predict_oof(
    table: pd.DataFrame,
    slot: str,
    model_name: str,
    *,
    cv_repeats: int = config.PRICE_MODEL_CV_REPEATS,
    seed: int = config.RANDOM_SEED,
    coverage: float = config.PRICE_MODEL_INTERVAL_COVERAGE,
    rounding_lkr: int = config.FAIR_PRICE_ROUNDING_LKR,
) -> pd.DataFrame:
    """Compute strictly out-of-fold fair prices and conformal 80% intervals (Section 24.2.7)."""
    if table.empty:
        return pd.DataFrame(columns=[
            "norm_name", "name", "mean_price_lkr", "y", "price_flagged",
            "fair_log", "fair_price_lkr", "fair_price_low_lkr", "fair_price_high_lkr",
            "oof_log_residual", "conformal_q", "empirical_coverage_pct",
        ])

    train_df = table.loc[~table["price_flagged"].astype(bool)].reset_index(drop=True)
    flagged_df = table.loc[table["price_flagged"].astype(bool)].reset_index(drop=True)
    num_cols, cat_cols, tok_cols, _ = active_feature_columns(table, slot)
    feature_cols = num_cols + cat_cols + tok_cols

    n_train = len(train_df)
    n_groups = int(train_df["group_id"].nunique())
    n_splits = min(5, n_groups)
    X_train = train_df[feature_cols]
    y_train = train_df["y"].to_numpy(dtype=float)
    groups = train_df["group_id"].to_numpy()

    oof_mat = np.zeros((cv_repeats, n_train), dtype=float)
    for r in range(cv_repeats):
        r_seed = int(seed) + r
        oof = np.zeros(n_train, dtype=float)
        for tr_idx, te_idx in iter_shuffled_group_splits(groups, n_splits, r_seed):
            pipe = _make_pipeline(model_name, num_cols, cat_cols, tok_cols, seed=r_seed)
            pipe.fit(X_train.iloc[tr_idx], y_train[tr_idx])
            oof[te_idx] = pipe.predict(X_train.iloc[te_idx])
        oof_mat[r] = oof

    fair_log_train = oof_mat.mean(axis=0)
    q, emp_cov = compute_oof_conformal_q(y_train, fair_log_train, coverage=coverage)

    out_rows: list[dict[str, Any]] = []
    for i, row in train_df.iterrows():
        fl = float(fair_log_train[i])
        out_rows.append({
            "norm_name": row["norm_name"],
            "name": row["name"],
            "mean_price_lkr": float(row["mean_price_lkr"]),
            "y": float(row["y"]),
            "price_flagged": False,
            "fair_log": fl,
            "fair_price_lkr": round_fair_price_lkr(math.exp(fl), rounding_lkr=rounding_lkr),
            "fair_price_low_lkr": int(round(math.exp(fl - q))),
            "fair_price_high_lkr": int(round(math.exp(fl + q))),
            "oof_log_residual": float(row["y"]) - fl,
            "conformal_q": q,
            "empirical_coverage_pct": emp_cov,
        })

    # Flagged products were excluded from training, so full-train prediction is also out-of-sample
    if not flagged_df.empty:
        full_pipe = _make_pipeline(model_name, num_cols, cat_cols, tok_cols, seed=int(seed))
        full_pipe.fit(X_train, y_train)
        fl_flagged = full_pipe.predict(flagged_df[feature_cols])
        for i, row in flagged_df.iterrows():
            fl = float(fl_flagged[i])
            out_rows.append({
                "norm_name": row["norm_name"],
                "name": row["name"],
                "mean_price_lkr": float(row["mean_price_lkr"]),
                "y": float(row["y"]),
                "price_flagged": True,
                "fair_log": fl,
                "fair_price_lkr": round_fair_price_lkr(math.exp(fl), rounding_lkr=rounding_lkr),
                "fair_price_low_lkr": int(round(math.exp(fl - q))),
                "fair_price_high_lkr": int(round(math.exp(fl + q))),
                "oof_log_residual": float(row["y"]) - fl,
                "conformal_q": q,
                "empirical_coverage_pct": emp_cov,
            })

    out_df = pd.DataFrame(out_rows).sort_values("norm_name", ignore_index=True)
    return out_df


def _split_and_regroup_brands(
    train_df: pd.DataFrame, tr: np.ndarray, te: np.ndarray,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Outer train/test rows with the rare-brand rule re-applied from the outer training rows only."""
    a, b = train_df.iloc[tr].reset_index(drop=True), train_df.iloc[te].reset_index(drop=True)
    if "brand" in a.columns:
        counts = a["brand"].value_counts()
        keep = set(counts[counts >= 3].index)
        for part in (a, b):
            part["brand"] = part["brand"].where(part["brand"].isin(keep), "other")
    return a, b


def _nested_fold(
    train_df: pd.DataFrame,
    slot: str,
    tr: np.ndarray,
    te: np.ndarray,
    model_name: Optional[str],
    cv_repeats: int,
    seed: int,
    coverage: float,
) -> dict[str, Any]:
    """One outer fold: set ``q`` by grouped CV on the training rows, then test the held-out rows."""
    outer_train, outer_test = _split_and_regroup_brands(train_df, tr, te)
    chosen = model_name or str(
        evaluate_candidates(outer_train, slot, cv_repeats=cv_repeats, seed=seed, min_rows=0)["chosen_model"]
    )
    oof = fit_and_predict_oof(outer_train, slot, chosen, cv_repeats=cv_repeats, seed=seed, coverage=coverage)
    q = float(oof["conformal_q"].iloc[0])
    num_cols, cat_cols, tok_cols, _ = active_feature_columns(outer_train, slot)
    cols = num_cols + cat_cols + tok_cols
    pipe = _make_pipeline(chosen, num_cols, cat_cols, tok_cols, seed=seed)
    pipe.fit(outer_train[cols], outer_train["y"].to_numpy(dtype=float))
    return {
        "test_idx": te,
        "error": outer_test["y"].to_numpy(dtype=float) - pipe.predict(outer_test[cols]),
        "q": q,
        "model": chosen,
    }


def nested_interval_coverage(
    table: pd.DataFrame,
    slot: str,
    *,
    model_name: Optional[str] = None,
    outer_repeats: int = config.PRICE_MODEL_CV_REPEATS,
    cv_repeats: int = config.PRICE_MODEL_CV_REPEATS,
    seed: int = config.RANDOM_SEED,
    coverage: float = config.PRICE_MODEL_INTERVAL_COVERAGE,
    n_jobs: int = 1,
) -> dict[str, Any]:
    """Interval coverage on products that played no role in fitting or interval width.

    Outer 5-fold CV grouped like the live model holds out products. The inner grouped CV on the
    remaining products sets ``q`` exactly as ``fit_and_predict_oof`` does. With ``model_name=None``
    the model is also chosen inside each outer fold. Covers new products at the same date; it does
    not cover later price changes.
    """
    jobs = nested_coverage_jobs(
        table, slot, model_name=model_name, outer_repeats=outer_repeats,
        cv_repeats=cv_repeats, seed=seed, coverage=coverage,
    )
    folds = joblib.Parallel(n_jobs=n_jobs)(joblib.delayed(_nested_fold)(*job) for job in jobs)
    return summarise_nested_coverage(folds, outer_repeats=outer_repeats, model_name=model_name, coverage=coverage)


def nested_coverage_jobs(
    table: pd.DataFrame,
    slot: str,
    *,
    model_name: Optional[str] = None,
    outer_repeats: int = config.PRICE_MODEL_CV_REPEATS,
    cv_repeats: int = config.PRICE_MODEL_CV_REPEATS,
    seed: int = config.RANDOM_SEED,
    coverage: float = config.PRICE_MODEL_INTERVAL_COVERAGE,
) -> list[tuple[Any, ...]]:
    """Independent ``_nested_fold`` argument tuples, ordered by outer repeat."""
    train_df = table.loc[~table["price_flagged"].astype(bool)].reset_index(drop=True)
    groups = train_df["group_id"].to_numpy()
    n_splits = min(5, int(train_df["group_id"].nunique()))
    return [
        (train_df, slot, tr, te, model_name, int(cv_repeats), int(seed), float(coverage))
        for r in range(outer_repeats)
        for tr, te in iter_shuffled_group_splits(groups, n_splits, int(seed) + r)
    ]


def summarise_nested_coverage(
    folds: list[dict[str, Any]],
    *,
    outer_repeats: int,
    model_name: Optional[str],
    coverage: float = config.PRICE_MODEL_INTERVAL_COVERAGE,
) -> dict[str, Any]:
    """Pool ``_nested_fold`` results; every product is tested once per outer repeat."""
    n_splits = len(folds) // outer_repeats
    n = sum(len(f["test_idx"]) for f in folds[:n_splits])
    covered = np.zeros((outer_repeats, n), dtype=bool)
    above = below = 0
    for i, f in enumerate(folds):
        r = i // n_splits
        covered[r, f["test_idx"]] = np.abs(f["error"]) <= f["q"]
        above += int(np.sum(f["error"] > f["q"]))
        below += int(np.sum(f["error"] < -f["q"]))
    per_repeat = covered.sum(axis=1)
    mean_cov = float(covered.mean())
    ci = binomtest(int(round(mean_cov * n)), n).proportion_ci(method="wilson")
    qs = [f["q"] for f in folds]
    picks = [f["model"] for f in folds]
    return {
        "method": "nested CV grouped by product",
        "target_coverage": float(coverage),
        "model_choice": "inside each outer fold" if model_name is None else f"fixed: {model_name}",
        "models_used": {m: picks.count(m) for m in sorted(set(picks))},
        "n_products": n,
        "outer_folds": n_splits,
        "outer_repeats": int(outer_repeats),
        "covered_per_repeat": [int(v) for v in per_repeat],
        "coverage_pct": round(mean_cov * 100.0, 2),
        "ci95_low_pct": round(float(ci.low) * 100.0, 2),
        "ci95_high_pct": round(float(ci.high) * 100.0, 2),
        "price_above_interval_pct": round(above / (n * outer_repeats) * 100.0, 2),
        "price_below_interval_pct": round(below / (n * outer_repeats) * 100.0, 2),
        "conformal_q_mean": round(float(np.mean(qs)), 5),
    }


def _ensure_catalogue_columns_on_disk(path: Path) -> None:
    """Upgrade a 92-column CSV to the current ``config.CATALOGUE_COLUMNS`` header in place if needed."""
    with path.open("r", newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        existing_cols = list(reader.fieldnames or [])
        rows = list(reader)
    if tuple(existing_cols) == config.CATALOGUE_COLUMNS:
        return
    upgraded = [{col: row.get(col, "") for col in config.CATALOGUE_COLUMNS} for row in rows]
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(config.CATALOGUE_COLUMNS), lineterminator="\n")
        writer.writeheader()
        writer.writerows(upgraded)


def apply_fair_prices(
    snapshot_id: str = config.DEFAULT_SNAPSHOT_ID,
    *,
    catalogue_paths: Optional[Mapping[ShopId, Path]] = None,
    models_dir: Optional[Path] = None,
    data_source: Literal["real", "sample"] = "real",
    cv_repeats: int = config.PRICE_MODEL_CV_REPEATS,
    seed: int = config.RANDOM_SEED,
    min_rows: int = config.PRICE_MODEL_MIN_ROWS,
    max_mape: float = config.PRICE_MODEL_MAX_MAPE,
    min_gain_pct: float = config.PRICE_MODEL_MIN_GAIN_PCT,
    coverage: float = config.PRICE_MODEL_INTERVAL_COVERAGE,
    rounding_lkr: int = config.FAIR_PRICE_ROUNDING_LKR,
) -> dict[str, Any]:
    """Train, gate, and write strictly OOF fair prices into both shop catalogues (Section 24.2)."""
    paths: dict[ShopId, Path] = (
        dict(catalogue_paths)
        if catalogue_paths is not None
        else {
            "shop_a": config.CATALOGUE_FILES[data_source]["shop_a"],
            "shop_b": config.CATALOGUE_FILES[data_source]["shop_b"],
        }
    )
    out_models_dir = models_dir if models_dir is not None else config.MODELS_DIR
    out_models_dir.mkdir(parents=True, exist_ok=True)

    # Ensure target CSVs carry all 98 columns before loading via data_loader
    for shop_path in paths.values():
        _ensure_catalogue_columns_on_disk(shop_path)

    cats: dict[ShopId, list[Part]] = {
        "shop_a": data_loader.load_catalogue_from_path(paths["shop_a"]),
        "shop_b": data_loader.load_catalogue_from_path(paths["shop_b"]),
    }

    slot_summaries: dict[str, dict[str, Any]] = {}
    fitted_artifacts: dict[str, Any] = {}
    # (slot, norm_name) -> {fair_price_lkr, low_lkr, high_lkr, model_id}
    pred_lookup: dict[tuple[str, str], dict[str, Any]] = {}

    for slot in ALL_SLOTS:
        table = build_training_table(cats, slot)
        eval_res = evaluate_candidates(
            table,
            slot,
            cv_repeats=cv_repeats,
            seed=seed,
            min_rows=min_rows,
            max_mape=max_mape,
            min_gain_pct=min_gain_pct,
        )

        if not eval_res["skipped"] and eval_res["gate"]["passed"]:
            chosen = str(eval_res["chosen_model"])
            oof_df = fit_and_predict_oof(
                table,
                slot,
                chosen,
                cv_repeats=cv_repeats,
                seed=seed,
                coverage=coverage,
                rounding_lkr=rounding_lkr,
            )
            q_val = float(oof_df["conformal_q"].iloc[0])
            emp_cov = float(oof_df["empirical_coverage_pct"].iloc[0])
            model_id = f"{slot}:{chosen}:{snapshot_id}"

            # Fit final deployment pipeline on non-flagged rows for artifact persistence
            train_df = table.loc[~table["price_flagged"].astype(bool)].reset_index(drop=True)
            num_cols, cat_cols, tok_cols, _ = active_feature_columns(table, slot)
            full_pipe = _make_pipeline(chosen, num_cols, cat_cols, tok_cols, seed=seed)
            full_pipe.fit(train_df[num_cols + cat_cols + tok_cols], train_df["y"].to_numpy(dtype=float))
            fitted_artifacts[slot] = {
                "model_id": model_id,
                "chosen_model": chosen,
                "pipeline": full_pipe,
                "features": eval_res["features"],
                "brands": eval_res["brands"],
                "conformal_q": q_val,
            }

            for _, r in oof_df.iterrows():
                pred_lookup[(slot, str(r["norm_name"]))] = {
                    "fair_price_lkr": int(r["fair_price_lkr"]),
                    "fair_price_low_lkr": int(r["fair_price_low_lkr"]),
                    "fair_price_high_lkr": int(r["fair_price_high_lkr"]),
                    "price_model_id": model_id,
                }

            eval_res["interval"] = {
                "target_coverage": float(coverage),
                "conformal_q": round(q_val, 5),
                "approx_half_width_pct": round((math.exp(q_val) - 1.0) * 100.0, 1),
                "empirical_coverage_pct": round(emp_cov, 2),
            }
            eval_res["model_id"] = model_id
        else:
            eval_res["interval"] = None
            eval_res["model_id"] = None

        eval_res["label_counts"] = {"good_deal": 0, "fair": 0, "overpriced": 0}
        eval_res["published_shop_rows"] = 0
        slot_summaries[slot] = eval_res

    # Write updated fair-price columns into both shop CSVs (clearing any non-passing slot)
    for shop_id in ("shop_a", "shop_b"):
        s_id: ShopId = shop_id  # type: ignore[assignment]
        csv_path = paths[s_id]
        with csv_path.open("r", newline="", encoding="utf-8") as fh:
            reader = csv.DictReader(fh)
            rows = list(reader)

        updated_rows: list[dict[str, str]] = []
        for row in rows:
            out_row = {col: row.get(col, "") for col in config.CATALOGUE_COLUMNS}
            slot = (out_row.get("slot") or "").strip()
            pname = (out_row.get("shop_product_name") or out_row.get("name") or "").strip()
            norm = prices.normalize_product_name(pname)
            hit = pred_lookup.get((slot, norm))
            if hit is not None:
                price_lkr = int(float(out_row["price_lkr"]))
                gap_pct, label = label_shop_price(
                    price_lkr,
                    hit["fair_price_lkr"],
                    hit["fair_price_low_lkr"],
                    hit["fair_price_high_lkr"],
                )
                out_row["fair_price_lkr"] = str(hit["fair_price_lkr"])
                out_row["fair_price_low_lkr"] = str(hit["fair_price_low_lkr"])
                out_row["fair_price_high_lkr"] = str(hit["fair_price_high_lkr"])
                out_row["price_gap_pct"] = f"{gap_pct:.1f}"
                out_row["price_label"] = label
                out_row["price_model_id"] = str(hit["price_model_id"])
                slot_summaries[slot]["label_counts"][label] += 1
                slot_summaries[slot]["published_shop_rows"] += 1
            else:
                for fp_col in config.CATALOGUE_FAIR_PRICE_COLUMNS:
                    out_row[fp_col] = ""
            updated_rows.append(out_row)

        with csv_path.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(config.CATALOGUE_COLUMNS), lineterminator="\n")
            writer.writeheader()
            writer.writerows(updated_rows)

    passing_slots = [s for s in ALL_SLOTS if slot_summaries[s]["gate"]["passed"]]
    failing_slots = [s for s in ALL_SLOTS if not slot_summaries[s]["skipped"] and not slot_summaries[s]["gate"]["passed"]]
    skipped_slots = [s for s in ALL_SLOTS if slot_summaries[s]["skipped"]]

    joblib_path = out_models_dir / f"price_model_{snapshot_id}.joblib"
    metrics_path = out_models_dir / f"price_model_{snapshot_id}_metrics.json"

    joblib.dump(
        {
            "snapshot_id": snapshot_id,
            "data_source": data_source,
            "passing_slots": passing_slots,
            "models": fitted_artifacts,
        },
        joblib_path,
    )

    summary_payload: dict[str, Any] = {
        "snapshot_id": snapshot_id,
        "data_source": data_source,
        "config": {
            "PRICE_MODEL_MIN_ROWS": min_rows,
            "PRICE_MODEL_CV_REPEATS": cv_repeats,
            "PRICE_MODEL_MAX_MAPE": max_mape,
            "PRICE_MODEL_MIN_GAIN_PCT": min_gain_pct,
            "PRICE_MODEL_INTERVAL_COVERAGE": coverage,
            "FAIR_PRICE_ROUNDING_LKR": rounding_lkr,
            "HIST_GB_MIN_SAMPLES_LEAF": HIST_GB_MIN_SAMPLES_LEAF,
            "RANDOM_SEED": seed,
        },
        "passing_slots": passing_slots,
        "failing_slots": failing_slots,
        "skipped_slots": skipped_slots,
        "slots": slot_summaries,
        "artifacts": {
            "joblib": joblib_path.name,
            "metrics_json": metrics_path.name,
        },
    }
    metrics_path.write_text(json.dumps(summary_payload, indent=2) + "\n", encoding="utf-8")
    return summary_payload


def main(argv: Optional[list[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="SmartBuildLK Model A — Fair Price Model (Section 24.2)")
    parser.add_argument(
        "--snapshot",
        default=config.DEFAULT_SNAPSHOT_ID,
        help=f"Snapshot identifier (default: {config.DEFAULT_SNAPSHOT_ID})",
    )
    parser.add_argument(
        "--source",
        choices=("real", "sample"),
        default="real",
        help="Catalogue source to evaluate and populate (default: real)",
    )
    args = parser.parse_args(argv)
    res = apply_fair_prices(snapshot_id=args.snapshot, data_source=args.source)
    print(f"Model A (Fair Price) snapshot={res['snapshot_id']} source={res['data_source']}")
    print(f"  Passing slots ({len(res['passing_slots'])}): {res['passing_slots']}")
    print(f"  Failing slots ({len(res['failing_slots'])}): {res['failing_slots']}")
    print(f"  Skipped slots ({len(res['skipped_slots'])}): {res['skipped_slots']}")
    for slot in ALL_SLOTS:
        info = res["slots"][slot]
        if info["skipped"]:
            print(f"  - {slot:11s}: SKIPPED ({info['skip_reason']})")
            continue
        w = info["chosen_model"]
        wm = info["candidates"][w]
        status = "PASS" if info["gate"]["passed"] else "FAIL"
        iv = info["interval"]
        iv_txt = f" | q={iv['conformal_q']:.4f} cov={iv['empirical_coverage_pct']:.1f}% | rows={info['published_shop_rows']} {info['label_counts']}" if iv else ""
        print(
            f"  - {slot:11s}: {status:4s} | {w:13s} | MAPE={wm['mape_mean']:5.2f}% ± {wm['mape_sd']:4.2f}% "
            f"| MAE={wm['mae_mean']:8,.0f} (+{info['mae_gain_pct']:.1f}%) | LogR2={wm['log_r2_mean']:+.4f}{iv_txt}"
        )


if __name__ == "__main__":
    main()
