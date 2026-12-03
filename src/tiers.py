"""CPU and GPU performance tiers: percentile bands (primary) and K-Means comparison
(Sections 7.1, 8.1, 22.3, 22.6).

Public API (Section 22.3):
    percentile_rank(score: float, reference_scores: list[float]) -> float
    assign_band_tiers(ref: pd.DataFrame, metric: str) -> pd.DataFrame
    fit_kmeans_comparison(ref: pd.DataFrame, metric: str) -> Optional[dict]

Primary method is ``percentile_bands`` (``config.TIER_METHOD``). K-Means is an evaluated
comparison component only; its labels are never used by the optimiser or displayed tier
unless ``config.TIER_METHOD`` is explicitly changed.
"""
from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any, Optional

import joblib
import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.metrics import silhouette_score
from sklearn.preprocessing import StandardScaler

from src import config, data_loader, reference_set

# Technical features per category for K-Means comparison (Section 7.1; price strictly excluded)
_KMEANS_TECH_FEATURES: dict[str, tuple[str, ...]] = {
    "cpu": ("cores", "threads", "processor_power_w"),
    "gpu": ("vram_gb", "board_power_w"),
}

# Prefer smaller k when silhouette scores are within this tolerance (Section 7.1)
_SILHOUETTE_TIE_TOLERANCE: float = 0.02


def percentile_rank(score: float, reference_scores: list[float]) -> float:
    """Rank-based percentile (0-100) within a metric's market reference set (Section 22.6).

    Formula: ``100 * (count(ref < score) + 0.5 * count(ref == score)) / len(ref)``.
    Returns ``50.0`` when ``len(reference_scores) == 1``.
    """
    if not reference_scores:
        raise ValueError("reference_scores must not be empty")
    n = len(reference_scores)
    if n == 1:
        return 50.0
    below = sum(float(s) < float(score) for s in reference_scores)
    equal = sum(float(s) == float(score) for s in reference_scores)
    return 100.0 * (below + 0.5 * equal) / n


def assign_band_tiers(ref: pd.DataFrame, metric: str) -> pd.DataFrame:
    """Assign percentile-band tiers (0, 1, 2) for one metric on its market reference set.

    Implements Section 22.6:
    - ``tier = 0`` if ``percentile < TIER_BAND_EDGES[0]`` (33),
      ``1`` if ``percentile < TIER_BAND_EDGES[1]`` (67), else ``2``.
    - Non-chaining boundary tie rule: any part initially in the upper tier whose score is
      within ``TIER_TIE_TOLERANCE_PCT`` (1%) relative to the highest-scoring part initially
      in the lower tier moves down into that lower tier.
    - Sets ``tier_method = "percentile_bands"`` on every row.
    """
    if metric not in config.METRICS:
        raise ValueError(f"Unknown metric {metric!r}; expected one of {list(config.METRICS)}")

    sub = ref[ref["metric"] == metric].copy()
    if sub.empty:
        sub["percentile"] = pd.Series(dtype=float)
        sub["tier"] = pd.Series(dtype=int)
        sub["tier_method"] = pd.Series(dtype=str)
        return sub

    sub = sub.sort_values(["benchmark_score", "benchmark_key"], ascending=[True, True]).reset_index(drop=True)
    scores = [float(s) for s in sub["benchmark_score"].tolist()]
    pcts = [percentile_rank(s, scores) for s in scores]

    edge_low, edge_high = config.TIER_BAND_EDGES
    initial_tiers = [0 if p < edge_low else (1 if p < edge_high else 2) for p in pcts]
    final_tiers = list(initial_tiers)

    tol_pct = float(config.TIER_TIE_TOLERANCE_PCT)
    # Apply non-chaining tie rule independently at each boundary (0|1 and 1|2)
    for lower_tier, upper_tier in ((0, 1), (1, 2)):
        lower_scores = [s for s, t in zip(scores, initial_tiers) if t == lower_tier]
        if not lower_scores:
            continue
        anchor = max(lower_scores)
        for idx, (s, t) in enumerate(zip(scores, initial_tiers)):
            if t != upper_tier:
                continue
            if anchor > 0:
                rel_diff_pct = (s - anchor) / anchor * 100.0
            else:
                rel_diff_pct = 0.0 if s == anchor else float("inf")
            if 0.0 <= rel_diff_pct <= tol_pct:
                final_tiers[idx] = lower_tier

    sub["percentile"] = [round(p, 2) for p in pcts]
    sub["tier"] = [int(t) for t in final_tiers]
    sub["tier_method"] = config.TIER_METHOD
    return sub


def fit_kmeans_comparison(ref: pd.DataFrame, metric: str) -> Optional[dict[str, Any]]:
    """Fit K-Means comparison model for one metric (Section 7.1).

    Returns ``None`` if the metric has fewer than ``MIN_PARTS_FOR_KMEANS`` (15) distinct
    ``benchmark_key`` rows initially or after dropping rows missing selected features.
    Price is never used. Clusters are ordered by mean ``benchmark_score`` ascending.
    """
    if metric not in config.METRICS:
        raise ValueError(f"Unknown metric {metric!r}; expected one of {list(config.METRICS)}")

    category = config.METRICS[metric]["category"]
    sub = ref[ref["metric"] == metric].drop_duplicates(subset=["benchmark_key"]).copy()
    n_total = len(sub)
    if n_total < config.MIN_PARTS_FOR_KMEANS:
        return None

    # Feature selection by coverage (>= KMEANS_MIN_FEATURE_COVERAGE = 0.90)
    selected_features: list[str] = ["benchmark_score"]
    dropped_features: dict[str, float] = {}
    for feat in _KMEANS_TECH_FEATURES[category]:
        if feat in sub.columns:
            cov = float(sub[feat].notna().mean())
            if cov >= config.KMEANS_MIN_FEATURE_COVERAGE:
                selected_features.append(feat)
            else:
                dropped_features[feat] = round(cov, 4)
        else:
            dropped_features[feat] = 0.0

    # Drop rows still missing any selected feature (never zero-fill)
    valid_mask = sub[selected_features].notna().all(axis=1)
    dropped_rows = int((~valid_mask).sum())
    work = sub[valid_mask].copy().reset_index(drop=True)
    n_used = len(work)
    if n_used < config.MIN_PARTS_FOR_KMEANS:
        return None

    X_raw = work[selected_features].astype(float).to_numpy()
    scaler = StandardScaler()
    X_scaled = scaler.fit_transform(X_raw)

    k_min, k_max = (
        config.KMEANS_K_RANGE_SMALL
        if n_used < config.KMEANS_LARGE_N_THRESHOLD
        else config.KMEANS_K_RANGE_LARGE
    )
    n_unique = len(np.unique(np.round(X_scaled, 8), axis=0))
    silhouettes: dict[int, float] = {}
    fitted_models: dict[int, KMeans] = {}
    for k in range(k_min, k_max + 1):
        if k >= n_unique:
            continue
        km = KMeans(n_clusters=k, random_state=config.RANDOM_SEED, n_init=20)
        raw_labels = km.fit_predict(X_scaled)
        if len(set(raw_labels)) < 2:
            continue
        silhouettes[k] = float(silhouette_score(X_scaled, raw_labels))
        fitted_models[k] = km

    if not silhouettes:
        return None

    # Prefer smaller k when silhouette scores are close (within _SILHOUETTE_TIE_TOLERANCE)
    max_sil = max(silhouettes.values())
    best_k = min(k for k, s in silhouettes.items() if s >= max_sil - _SILHOUETTE_TIE_TOLERANCE)
    best_model = fitted_models[best_k]
    raw_labels = best_model.predict(X_scaled)

    # Order clusters by mean benchmark_score ascending (0 = lowest)
    mean_scores = {
        c: float(work.loc[raw_labels == c, "benchmark_score"].mean())
        for c in range(best_k)
    }
    ordered_clusters = sorted(mean_scores, key=lambda c: mean_scores[c])
    remap = {old_c: new_c for new_c, old_c in enumerate(ordered_clusters)}
    ordered_labels = [int(remap[c]) for c in raw_labels]

    work["kmeans_tier"] = ordered_labels
    snapshot_dates = sorted({d for cell in work["price_snapshot_dates"].dropna() for d in str(cell).split(";") if d})

    return {
        "metric": metric,
        "category": category,
        "n_total": n_total,
        "n_used": n_used,
        "dropped_rows": dropped_rows,
        "selected_features": selected_features,
        "dropped_features": dropped_features,
        "is_1d": len(selected_features) == 1,
        "k_range": (k_min, k_max),
        "silhouettes_by_k": {k: round(v, 4) for k, v in silhouettes.items()},
        "best_k": best_k,
        "best_silhouette": round(silhouettes[best_k], 4),
        "scaler": scaler,
        "model": best_model,
        "cluster_remap": remap,
        "labels_by_key": dict(zip(work["benchmark_key"].tolist(), ordered_labels)),
        "price_snapshot_dates": snapshot_dates,
        "result_df": work,
    }


def save_kmeans_artifact(
    km_result: dict[str, Any],
    tag: str = "sample",
    out_dir: Optional[Path] = None,
) -> Path:
    """Persist fitted scaler, K-Means model, remap, and snapshot dates with joblib."""
    target_dir = out_dir if out_dir is not None else config.MODELS_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    path = target_dir / f"kmeans_{km_result['metric']}_{tag}.joblib"
    payload = {
        "metric": km_result["metric"],
        "category": km_result["category"],
        "selected_features": km_result["selected_features"],
        "best_k": km_result["best_k"],
        "best_silhouette": km_result["best_silhouette"],
        "scaler": km_result["scaler"],
        "model": km_result["model"],
        "cluster_remap": km_result["cluster_remap"],
        "price_snapshot_dates": km_result["price_snapshot_dates"],
    }
    joblib.dump(payload, path)
    return path


def populate_catalogue_tiers(
    catalogue_path: Path,
    ref: pd.DataFrame,
    out_path: Optional[Path] = None,
) -> Path:
    """Fill ``<metric>_pct``, ``<metric>_tier``, and ``tier_method`` in a catalogue CSV."""
    lookup: dict[str, dict[str, tuple[float, int]]] = {}
    for metric in config.METRICS:
        tiered = assign_band_tiers(ref, metric)
        lookup[metric] = {
            str(r["benchmark_key"]): (float(r["percentile"]), int(r["tier"]))
            for _, r in tiered.iterrows()
        }

    with catalogue_path.open("r", newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        fieldnames = list(reader.fieldnames or config.CATALOGUE_COLUMNS)
        rows = list(reader)

    for row in rows:
        slot = row.get("slot", "")
        if slot not in ("cpu", "gpu"):
            continue
        any_metric = False
        for metric, meta in config.METRICS.items():
            if meta["category"] != slot:
                continue
            key = row.get(f"{metric}_key", "").strip()
            if key and key in lookup[metric]:
                pct, tier = lookup[metric][key]
                row[f"{metric}_pct"] = f"{pct:.2f}"
                row[f"{metric}_tier"] = str(tier)
                any_metric = True
            else:
                row[f"{metric}_pct"] = ""
                row[f"{metric}_tier"] = ""
        row["tier_method"] = config.TIER_METHOD if any_metric else ""

    target = out_path if out_path is not None else catalogue_path
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    return target


def run_step5_pipeline() -> dict[str, Any]:
    """Populate percentile-band tiers in the active catalogues and save K-Means comparison models."""
    active_source = config.DATA_SOURCE
    ref_active = pd.read_csv(config.MARKET_REFERENCE_SET_FILE)
    for shop in config.SHOP_IDS:
        populate_catalogue_tiers(config.CATALOGUE_FILES[active_source][shop], ref_active)

    saved_models: list[str] = []
    band_meta: dict[str, Any] = {
        "tier_method": config.TIER_METHOD,
        "tier_band_edges": list(config.TIER_BAND_EDGES),
        "tier_tie_tolerance_pct": config.TIER_TIE_TOLERANCE_PCT,
        "data_source": active_source,
        "metrics": {},
    }
    for metric in config.METRICS:
        tiered = assign_band_tiers(ref_active, metric)
        band_meta["metrics"][metric] = {
            "n_models": len(tiered),
            "tier_counts": tiered["tier"].value_counts().sort_index().to_dict(),
            "price_snapshot_dates": sorted({d for c in tiered["price_snapshot_dates"].dropna() for d in str(c).split(";") if d}),
        }
        km = fit_kmeans_comparison(ref_active, metric)
        if km is not None:
            p = save_kmeans_artifact(km, tag=active_source)
            saved_models.append(p.name)

    meta_path = config.MODELS_DIR / "tier_band_edges.json"
    meta_path.parent.mkdir(parents=True, exist_ok=True)
    meta_path.write_text(json.dumps(band_meta, indent=2) + "\n", encoding="utf-8")

    # Keep real-catalogue preview & sample comparison artifacts synchronized
    real_ref_path = config.INTERIM_DIR / "market_reference_set_real_preview.csv"
    if real_ref_path.is_file():
        real_ref = pd.read_csv(real_ref_path)
        for shop in config.SHOP_IDS:
            populate_catalogue_tiers(
                config.CATALOGUE_FILES["real"][shop],
                real_ref,
                out_path=config.INTERIM_DIR / f"catalogue_{shop}_tiers_preview.csv",
            )
        for metric in config.METRICS:
            km_r = fit_kmeans_comparison(real_ref, metric)
            if km_r is not None:
                p = save_kmeans_artifact(km_r, tag="real_preview")
                saved_models.append(p.name)

    return {"data_source": active_source, "band_meta": str(meta_path), "saved_models": saved_models}


if __name__ == "__main__":
    print(run_step5_pipeline())
