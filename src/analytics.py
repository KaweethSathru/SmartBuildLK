"""Pure Data Science & Analytics backend (Sections 6, 14, 22.3).

Pure functions only — no UI, no I/O, no ML-3 training dependency.
Provides:
    - Pareto Efficiency Frontier & Log-Linear Value-for-Money Anomaly Detection
      (strictly separate per CPU / GPU metric; never mixes scales; never plots
      missing prices as zero).
    - Live Budget Sensitivity & Diminishing Returns ("Sweet Spot") Curve using
      fast deterministic single-shop CP-SAT solves and Kneedle elbow detection.

Public API (Section 22.3):
    compute_value_frontier(parts, metric, *, z_threshold=None) -> pd.DataFrame
    compute_budget_sensitivity_curve(req, cats, *, max_points=9, max_deterministic_time=5.0) -> pd.DataFrame
    detect_budget_sweet_spot(curve_df) -> Optional[dict[str, Any]]
"""
from __future__ import annotations

from typing import Any, Mapping, Optional

import numpy as np
import pandas as pd

from src import config, prices, recommender
from src.models import Part, Request, ShopId

TIER_LABELS: dict[int, str] = {0: "Entry", 1: "Mid", 2: "High"}

FRONTIER_COLUMNS: tuple[str, ...] = (
    "name",
    "brand",
    "shop",
    "shop_display",
    "price_lkr",
    "score",
    "percentile",
    "tier",
    "tier_label",
    "is_pareto",
    "trend_score",
    "residual",
    "z_score",
    "value_label",
)

SENSITIVITY_COLUMNS: tuple[str, ...] = (
    "budget_lkr",
    "total_price_lkr",
    "suitability",
    "suitability_pct",
    "chosen_shop",
    "chosen_shop_display",
    "marginal_gain_per_100k",
    "cpu_name",
    "gpu_name",
    "ram_gb",
    "ssd_gb",
    "key_upgrade",
)


def compute_value_frontier(
    parts: list[Part],
    metric: str,
    *,
    z_threshold: Optional[float] = None,
    data_source: Optional[str] = None,
) -> pd.DataFrame:
    """Compute Pareto-optimal frontier and log-linear value anomaly labels for one metric.

    Rules (Section 6):
    - Filters strictly to ``config.METRICS[metric]["category"]`` (``cpu`` or ``gpu``);
      never mixes CPU and GPU scores on one scale.
    - Excludes ``reference_only`` parts, missing/non-positive prices, and parts missing
      ``metric``.
    - Deduplicates identical products across shops by normalized product name, keeping
      the lowest-price shop listing (breaking ties by higher score then shop_a) so
      shared SKUs are never double-counted in the regression trend.
    - Pareto optimality: a part is non-dominated (``is_pareto = True``) iff no stocked
      part is cheaper-or-equal in LKR price with an equal-or-higher score (strictly
      increasing running maximum score along ascending price).
    - Log-linear trend ``score ~ a + b * ln(price_lkr)`` + standardized residual ``z``:
      ``z >= +threshold`` -> ``"Undervalued Gem"``,
      ``z <= -threshold`` -> ``"Overpriced Outlier"``,
      otherwise ``"Fair Value"``.
    """
    if metric not in config.METRICS:
        raise ValueError(f"Unknown metric {metric!r}; expected one of {list(config.METRICS)}")

    target_slot = str(config.METRICS[metric]["category"])
    thresh = config.VALUE_OUTLIER_Z_THRESHOLD if z_threshold is None else float(z_threshold)

    # Deduplicate by normalized product name, keeping lowest LKR price listing
    best_by_norm: dict[str, Part] = {}
    for p in parts:
        if p.reference_only or p.slot != target_slot:
            continue
        if p.price_lkr is None or int(p.price_lkr) <= 0:
            continue
        m_obj = p.metrics.get(metric)
        if m_obj is None or m_obj.score is None:
            continue
        norm = prices.normalize_product_name(p.name)
        prev = best_by_norm.get(norm)
        if prev is None:
            best_by_norm[norm] = p
        else:
            prev_key = (int(prev.price_lkr), -float(prev.metrics[metric].score), 0 if prev.shop == "shop_a" else 1)
            cur_key = (int(p.price_lkr), -float(m_obj.score), 0 if p.shop == "shop_a" else 1)
            if cur_key < prev_key:
                best_by_norm[norm] = p

    if not best_by_norm:
        return pd.DataFrame(columns=list(FRONTIER_COLUMNS))

    ordered = sorted(
        best_by_norm.values(),
        key=lambda p: (int(p.price_lkr), -float(p.metrics[metric].score), p.name.lower()),
    )

    prices_arr = np.array([float(p.price_lkr) for p in ordered], dtype=float)
    scores_arr = np.array([float(p.metrics[metric].score) for p in ordered], dtype=float)

    # Exact Pareto frontier (non-dominated ascending price -> strictly increasing score)
    is_pareto_list: list[bool] = []
    running_max = -np.inf
    for sc in scores_arr:
        if sc > running_max:
            is_pareto_list.append(True)
            running_max = float(sc)
        else:
            is_pareto_list.append(False)

    # Log-linear regression: score ~ a + b * ln(price_lkr)
    if len(ordered) >= 3 and np.ptp(prices_arr) > 0:
        log_p = np.log(prices_arr)
        slope, intercept = np.polyfit(log_p, scores_arr, 1)
        trend_arr = intercept + slope * log_p
        resid_arr = scores_arr - trend_arr
        std_r = float(np.std(resid_arr, ddof=1))
        z_arr = (resid_arr / std_r) if std_r > 1e-9 else np.zeros_like(resid_arr)
    else:
        trend_arr = scores_arr.copy()
        resid_arr = np.zeros_like(scores_arr)
        z_arr = np.zeros_like(scores_arr)

    rows: list[dict[str, Any]] = []
    for idx, p in enumerate(ordered):
        m_obj = p.metrics[metric]
        z_val = float(z_arr[idx])
        if z_val >= thresh:
            v_lbl = "Undervalued Gem"
        elif z_val <= -thresh:
            v_lbl = "Overpriced Outlier"
        else:
            v_lbl = "Fair Value"
        t_val = m_obj.tier
        rows.append({
            "name": p.name,
            "brand": p.brand,
            "shop": p.shop,
            "shop_display": config.shop_display_name(p.shop, data_source),
            "price_lkr": int(p.price_lkr),
            "score": round(float(m_obj.score), 2),
            "percentile": round(float(m_obj.percentile), 1) if m_obj.percentile is not None else None,
            "tier": int(t_val) if t_val is not None else None,
            "tier_label": TIER_LABELS.get(t_val, "n/a") if t_val is not None else "n/a",
            "is_pareto": bool(is_pareto_list[idx]),
            "trend_score": round(float(trend_arr[idx]), 2),
            "residual": round(float(resid_arr[idx]), 2),
            "z_score": round(z_val, 3),
            "value_label": v_lbl,
        })

    return pd.DataFrame(rows, columns=list(FRONTIER_COLUMNS))


def _select_sample_budgets(budgets: list[int], current_budget: int, max_points: int) -> list[int]:
    """Select up to ``max_points`` representative budget levels spanning min to a useful ceiling."""
    if not budgets:
        return []
    n_pts = max(3, int(max_points))
    # Cap upper range so curves zoom into the informative diminishing-returns window
    # while still extending at least 50% above the user's budget (and >= 1.5M when available).
    upper_cap = min(max(int(current_budget * 1.5), 1_500_000), budgets[-1])
    window = [b for b in budgets if b <= upper_cap]
    if len(window) < 3:
        window = list(budgets)

    if len(window) <= n_pts:
        chosen = list(window)
    else:
        idxs = sorted({int(round(i * (len(window) - 1) / (n_pts - 1))) for i in range(n_pts)})
        chosen = [window[i] for i in idxs]

    # Always include the user's current budget if it is >= lowest feasible budget
    if current_budget >= window[0] and current_budget <= budgets[-1] and current_budget not in chosen:
        chosen.append(int(current_budget))
        chosen.sort()
    return chosen


def _describe_upgrade(prev_row: Optional[dict[str, Any]], cur_row: dict[str, Any]) -> str:
    if prev_row is None:
        return "Baseline feasible build"
    diffs: list[str] = []
    if cur_row["gpu_name"] != prev_row["gpu_name"] and cur_row["gpu_name"] != "—":
        diffs.append(f"GPU -> {cur_row['gpu_name']}")
    if cur_row["cpu_name"] != prev_row["cpu_name"]:
        diffs.append(f"CPU -> {cur_row['cpu_name']}")
    if cur_row["ram_gb"] != prev_row["ram_gb"]:
        diffs.append(f"RAM -> {cur_row['ram_gb']} GB")
    if cur_row["ssd_gb"] != prev_row["ssd_gb"]:
        diffs.append(f"SSD -> {cur_row['ssd_gb']} GB")
    return "; ".join(diffs) if diffs else "Refined platform / cooling / chassis"


def compute_budget_sensitivity_curve(
    req: Request,
    cats: Mapping[ShopId, list[Part]],
    *,
    max_points: int = config.SENSITIVITY_CURVE_DEFAULT_POINTS,
    max_deterministic_time: float = config.TEST_SOLVE_MAX_DETERMINISTIC_TIME,
    data_source: Optional[str] = None,
) -> pd.DataFrame:
    """Solve the active request across representative budget steps to expose diminishing returns."""
    cats_dict: dict[ShopId, list[Part]] = dict(cats)
    budgets = recommender.budget_list(req, cats_dict)
    sample_budgets = _select_sample_budgets(budgets, req.budget_lkr, max_points=max_points)
    if not sample_budgets:
        return pd.DataFrame(columns=list(SENSITIVITY_COLUMNS))

    rows: list[dict[str, Any]] = []
    prev_row: Optional[dict[str, Any]] = None

    for b in sample_budgets:
        r_b = Request(
            uses=req.uses,
            resolution=req.resolution,
            budget_lkr=int(b),
            cpu_brand=req.cpu_brand,
            gpu_brand=req.gpu_brand,
            storage_mode=req.storage_mode,
            ssd_size_gb=req.ssd_size_gb,
            hdd_size_gb=req.hdd_size_gb,
            style=req.style,
        )
        rec_b = recommender.recommend(r_b, cats_dict, max_deterministic_time=max_deterministic_time)
        chosen = rec_b.chosen_shop
        if chosen is None:
            continue
        sr = rec_b.results_by_shop.get(chosen)
        if sr is None or sr.build is None or sr.suitability is None:
            continue

        build = sr.build
        suit = float(sr.suitability)
        suit_pct = round(100.0 * suit, 2)
        cpu_name = build.parts["cpu"].name if "cpu" in build.parts else "—"
        gpu_name = build.parts["gpu"].name if "gpu" in build.parts else "—"
        ram_gb = int(build.parts["ram"].specs["capacity_gb"]) if "ram" in build.parts and build.parts["ram"].specs.get("capacity_gb") is not None else 0
        ssd_gb = int(build.parts["ssd"].specs["capacity_gb"]) if "ssd" in build.parts and build.parts["ssd"].specs.get("capacity_gb") is not None else 0

        marg: Optional[float] = None
        if prev_row is not None:
            delta_b_100k = (int(b) - int(prev_row["budget_lkr"])) / 100_000.0
            if delta_b_100k > 0:
                marg = round((suit_pct - float(prev_row["suitability_pct"])) / delta_b_100k, 2)

        cur_row: dict[str, Any] = {
            "budget_lkr": int(b),
            "total_price_lkr": int(build.total_price()),
            "suitability": round(suit, 4),
            "suitability_pct": suit_pct,
            "chosen_shop": chosen,
            "chosen_shop_display": config.shop_display_name(chosen, data_source),
            "marginal_gain_per_100k": marg,
            "cpu_name": cpu_name,
            "gpu_name": gpu_name,
            "ram_gb": ram_gb,
            "ssd_gb": ssd_gb,
            "key_upgrade": "",
        }
        cur_row["key_upgrade"] = _describe_upgrade(prev_row, cur_row)
        rows.append(cur_row)
        prev_row = cur_row

    return pd.DataFrame(rows, columns=list(SENSITIVITY_COLUMNS))


def detect_budget_sweet_spot(curve_df: pd.DataFrame) -> Optional[dict[str, Any]]:
    """Detect the diminishing-returns elbow ("Sweet Spot") via Kneedle max perpendicular distance.

    Normalises ``budget_lkr`` and ``suitability`` to ``[0, 1]`` and selects the interior point
    maximising vertical distance ``suit_norm - budget_norm`` above the secant line connecting
    the first and last points (returns ``None`` if fewer than 3 points or flat/convex).
    """
    if curve_df is None or len(curve_df) < 3:
        return None

    df = curve_df.sort_values("budget_lkr").reset_index(drop=True)
    x = df["budget_lkr"].astype(float).to_numpy()
    y = df["suitability"].astype(float).to_numpy()

    x_span = float(x[-1] - x[0])
    y_span = float(y[-1] - y[0])
    if x_span <= 0 or y_span <= 1e-6:
        return None

    x_norm = (x - x[0]) / x_span
    y_norm = (y - y[0]) / y_span
    # Distance above secant y = x on normalised [0,1]^2 (proportional to perpendicular distance by 1/sqrt(2))
    diff = y_norm - x_norm
    interior_diff = diff[1:-1]
    best_rel = int(np.argmax(interior_diff))
    best_idx = best_rel + 1
    knee_score = float(diff[best_idx])

    if knee_score <= 0.01:
        return None

    row = df.iloc[best_idx]
    b_lkr = int(row["budget_lkr"])
    tot_lkr = int(row["total_price_lkr"])
    suit = float(row["suitability"])
    suit_pct = float(row["suitability_pct"])
    shop_disp = str(row["chosen_shop_display"])
    return {
        "budget_lkr": b_lkr,
        "total_price_lkr": tot_lkr,
        "suitability": round(suit, 4),
        "suitability_pct": round(suit_pct, 2),
        "chosen_shop_display": shop_disp,
        "knee_score": round(knee_score, 4),
        "summary": (
            f"Sweet Spot at LKR {b_lkr:,} ({shop_disp}, total LKR {tot_lkr:,}): "
            f"reaches {suit_pct:.1f}% suitability before diminishing returns flatten out."
        ),
    }
