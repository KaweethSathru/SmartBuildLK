"""Market reference set builder (Sections 7.1, 8.1, 22.2, 22.3, 22.6).

Public API (Section 22.3):
    build_reference_set(cat_a: list[Part], cat_b: list[Part]) -> pd.DataFrame

Rules:
- Pool both shops together so percentiles and tiers share one market reference population.
- Include ONLY shop-stocked parts (``reference_only=False`` and ``shop in config.SHOP_IDS``)
  with a verified benchmark score; external / dataset-only parts are excluded so adding old
  dataset parts never shifts any shop part's percentile or tier.
- Deduplicate to exactly ONE row per ``(metric, benchmark_key)`` (several board variants
  sharing a GPU chip count once).
- For GPU ``vram_gb`` (Section 7.1): keep ``vram_gb`` only when all products sharing that
  ``benchmark_key`` have the same verified VRAM size; otherwise leave it ``None``/empty.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Optional

import pandas as pd

from src import config, data_loader
from src.models import Part

_METRIC_ORDER: dict[str, int] = {m: idx for idx, m in enumerate(config.METRICS)}


def _consistent_value(parts: list[Part], key: str, require_all_present: bool = False) -> Any:
    """Return the unique verified spec value across ``parts`` or ``None`` if missing/mixed."""
    vals = [p.specs.get(key) for p in parts]
    if require_all_present and any(v is None for v in vals):
        return None
    non_null = [v for v in vals if v is not None]
    if not non_null:
        return None
    unique = set(non_null)
    if len(unique) != 1:
        return None
    return non_null[0]


def build_reference_set(cat_a: list[Part], cat_b: list[Part]) -> pd.DataFrame:
    """Build the pooled market reference set DataFrame with exact Section 22.2 columns."""
    stocked = [
        p for p in (*cat_a, *cat_b)
        if not p.reference_only and p.shop in config.SHOP_IDS and p.slot in ("cpu", "gpu")
    ]

    grouped: dict[tuple[str, str], list[Part]] = {}
    for part in stocked:
        for metric_name, meta in config.METRICS.items():
            if meta["category"] != part.slot:
                continue
            metric = part.metrics.get(metric_name)
            if metric is None:
                continue
            if metric.score is None or not math.isfinite(float(metric.score)):
                continue
            if metric.type not in config.METRIC_TYPES:
                continue
            grouped.setdefault((metric_name, metric.benchmark_key), []).append(part)

    rows: list[dict[str, Any]] = []
    for (metric_name, bkey), group_parts in grouped.items():
        category = config.METRICS[metric_name]["category"]
        # Deterministic ordering of parts inside each group
        group_parts_sorted = sorted(group_parts, key=lambda p: p.part_id)
        first_metric = group_parts_sorted[0].metrics[metric_name]

        if category == "cpu":
            cores = _consistent_value(group_parts_sorted, "cores", require_all_present=False)
            threads = _consistent_value(group_parts_sorted, "threads", require_all_present=False)
            proc_w = _consistent_value(group_parts_sorted, "processor_power_w", require_all_present=False)
            vram_gb = None
            board_w = None
        else:
            cores = None
            threads = None
            proc_w = None
            # Section 7.1: vram_gb stays empty if products sharing this key have different VRAM sizes
            vram_gb = _consistent_value(group_parts_sorted, "vram_gb", require_all_present=True)
            board_w = _consistent_value(group_parts_sorted, "board_power_w", require_all_present=False)

        part_ids = config.LIST_SEPARATOR.join(p.part_id for p in group_parts_sorted)
        shops_sorted = sorted({p.shop for p in group_parts_sorted})
        shops_str = config.LIST_SEPARATOR.join(shops_sorted)
        shop_dates = sorted({f"{p.shop}:{p.price_date}" for p in group_parts_sorted})
        dates_str = config.LIST_SEPARATOR.join(shop_dates)

        rows.append({
            "metric": metric_name,
            "category": category,
            "benchmark_key": bkey,
            "model_name": bkey,
            "benchmark_score": float(first_metric.score),
            "benchmark_type": first_metric.type,
            "cores": cores,
            "threads": threads,
            "processor_power_w": proc_w,
            "vram_gb": vram_gb,
            "board_power_w": board_w,
            "part_ids": part_ids,
            "shops": shops_str,
            "price_snapshot_dates": dates_str,
            "reference_only": False,
        })

    if not rows:
        return pd.DataFrame(columns=list(config.MARKET_REFERENCE_SET_COLUMNS))

    df = pd.DataFrame(rows, columns=list(config.MARKET_REFERENCE_SET_COLUMNS))
    df["_m_ord"] = df["metric"].map(_METRIC_ORDER)
    df = df.sort_values(
        ["_m_ord", "benchmark_score", "benchmark_key"],
        ascending=[True, True, True],
        ignore_index=True,
    ).drop(columns=["_m_ord"])
    return df


def save_reference_set(ref_df: pd.DataFrame, path: Optional[Path] = None) -> Path:
    """Write ``market_reference_set.csv`` with clean empty cells for ``None``/NaN."""
    target = path if path is not None else config.MARKET_REFERENCE_SET_FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    out = ref_df.copy()
    for col in ("cores", "threads", "processor_power_w", "vram_gb", "board_power_w"):
        if col in out.columns:
            out[col] = out[col].apply(
                lambda v: "" if (v is None or (isinstance(v, float) and pd.isna(v))) else str(int(v))
            )
    if "reference_only" in out.columns:
        out["reference_only"] = out["reference_only"].apply(lambda v: "true" if bool(v) else "false")
    out.to_csv(target, index=False, encoding="utf-8", lineterminator="\n")
    return target


def generate_reference_sets() -> dict[str, Path]:
    """Generate ``data/processed/market_reference_set.csv`` and the real-catalogue preview.

    Reads the same ``data/processed/`` catalogues that ``tiers.run_step5_pipeline`` updates, not the
    published snapshot, so the reference set always describes the catalogues stored beside it.
    """
    active_source = config.DATA_SOURCE  # "sample" during core dev (Section 17 Step 3)
    cat_a = data_loader.load_catalogue_from_path(config.CATALOGUE_FILES[active_source]["shop_a"])
    cat_b = data_loader.load_catalogue_from_path(config.CATALOGUE_FILES[active_source]["shop_b"])
    ref_active = build_reference_set(cat_a, cat_b)
    active_path = save_reference_set(ref_active, config.MARKET_REFERENCE_SET_FILE)

    real_a = data_loader.load_catalogue_from_path(config.CATALOGUE_FILES["real"]["shop_a"])
    real_b = data_loader.load_catalogue_from_path(config.CATALOGUE_FILES["real"]["shop_b"])
    ref_real = build_reference_set(real_a, real_b)
    real_preview_path = save_reference_set(
        ref_real,
        config.INTERIM_DIR / "market_reference_set_real_preview.csv",
    )
    return {"active": active_path, "real_preview": real_preview_path}


if __name__ == "__main__":
    paths = generate_reference_sets()
    for label, p in paths.items():
        df = pd.read_csv(p)
        counts = df.groupby(["metric", "category"]).size().to_dict()
        print(f"{label} -> {p} ({len(df)} rows): {counts}")
