"""Data loading utilities for catalogues and read-only raw datasets (Sections 5.1-5.4, 22.2-22.3).

Public API (Section 22.3):
    load_catalogue(shop: ShopId, source: Literal["real", "sample"]) -> list[Part]

Missing values are parsed strictly as ``None`` — never ``0``, ``-1``, or ``""``.
Raw files in ``data/raw/`` are opened read-only and never modified.
"""
from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any, Literal, Optional

import pandas as pd

from src import config
from src.models import FairPrice, Metric, Part, ShopId, Slot

# Spec column parsers by type (Section 22.2)
_BOOL_SPEC_COLS: frozenset[str] = frozenset({
    "integrated_graphics",
    "boxed_cooler_included",
})
_FLOAT_SPEC_COLS: frozenset[str] = frozenset({
    "base_clock_ghz",
    "boost_clock_ghz",
    "cooler_height_mm",
    "length_mm",
})
_INT_SPEC_COLS: frozenset[str] = frozenset({
    "release_year",
    "cores",
    "threads",
    "cache_mb",
    "processor_power_w",
    "supported_power_w",
    "board_class",
    "capacity_gb",
    "module_count",
    "speed_mhz",
    "vram_gb",
    "board_power_w",
    "recommended_psu_w",
    "rated_wattage_w",
    "max_gpu_length_mm",
    "max_cooler_height_mm",
    "drive_bays_3_5",
    "drive_bays_2_5",
    "case_class",
})
_LIST_SPEC_COLS: frozenset[str] = frozenset({
    "supported_sockets",
    "supported_form_factors",
})

_VALID_SHOPS: frozenset[str] = frozenset(config.SHOP_IDS)
_VALID_SOURCES: frozenset[str] = frozenset(("real", "sample"))
_VALID_SLOTS: frozenset[str] = frozenset(config.CATALOGUE_SLOT_COLUMNS)
_VALID_PRICE_LABELS: frozenset[str] = frozenset(("good_deal", "fair", "overpriced"))


def _clean_cell(value: Optional[str]) -> Optional[str]:
    """Strip whitespace; return ``None`` for empty cells."""
    if value is None:
        return None
    text = value.strip()
    return text if text != "" else None


def _parse_bool(raw: Optional[str], col: str, part_id: str) -> Optional[bool]:
    text = _clean_cell(raw)
    if text is None:
        return None
    low = text.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    raise ValueError(f"{part_id}: invalid boolean in '{col}': {raw!r}")


def _parse_int(raw: Optional[str], col: str, part_id: str) -> Optional[int]:
    text = _clean_cell(raw)
    if text is None:
        return None
    try:
        return int(text)
    except ValueError:
        try:
            fval = float(text)
        except ValueError as exc:
            raise ValueError(f"{part_id}: invalid integer in '{col}': {raw!r}") from exc
        if fval.is_integer():
            return int(fval)
        raise ValueError(f"{part_id}: non-integer value in '{col}': {raw!r}")


def _parse_float(raw: Optional[str], col: str, part_id: str) -> Optional[float]:
    text = _clean_cell(raw)
    if text is None:
        return None
    try:
        return float(text)
    except ValueError as exc:
        raise ValueError(f"{part_id}: invalid float in '{col}': {raw!r}") from exc


def _parse_list(raw: Optional[str]) -> Optional[tuple[str, ...]]:
    text = _clean_cell(raw)
    if text is None:
        return None
    items = tuple(tok.strip() for tok in text.split(config.LIST_SEPARATOR) if tok.strip())
    return items if items else None


def _parse_spec_value(col: str, raw: Optional[str], part_id: str) -> Any:
    if col in _BOOL_SPEC_COLS:
        return _parse_bool(raw, col, part_id)
    if col in _FLOAT_SPEC_COLS:
        return _parse_float(raw, col, part_id)
    if col in _INT_SPEC_COLS:
        return _parse_int(raw, col, part_id)
    if col in _LIST_SPEC_COLS:
        return _parse_list(raw)
    return _clean_cell(raw)


def _parse_metrics(row: dict[str, str], slot: str, part_id: str) -> dict[str, Metric]:
    """Build ``Part.metrics`` from ``<metric>_*`` columns (CPU and GPU rows only)."""
    if slot not in ("cpu", "gpu"):
        return {}
    metrics: dict[str, Metric] = {}
    for metric_name, meta in config.METRICS.items():
        if meta["category"] != slot:
            continue
        key = _clean_cell(row.get(f"{metric_name}_key"))
        score = _parse_float(row.get(f"{metric_name}_score"), f"{metric_name}_score", part_id)
        mtype = _clean_cell(row.get(f"{metric_name}_type"))
        pct = _parse_float(row.get(f"{metric_name}_pct"), f"{metric_name}_pct", part_id)
        tier = _parse_int(row.get(f"{metric_name}_tier"), f"{metric_name}_tier", part_id)
        est_low = _parse_float(row.get(f"{metric_name}_est_low"), f"{metric_name}_est_low", part_id)
        est_high = _parse_float(row.get(f"{metric_name}_est_high"), f"{metric_name}_est_high", part_id)
        est_model = _clean_cell(row.get(f"{metric_name}_est_model"))
        if score is None:
            continue
        if key is None or mtype is None:
            raise ValueError(f"{part_id}: metric '{metric_name}' has score without key or type")
        if mtype not in config.METRIC_TYPES:
            raise ValueError(f"{part_id}: invalid metric type for '{metric_name}': {mtype!r}")
        metrics[metric_name] = Metric(
            benchmark_key=key,
            score=score,
            type=mtype,          # type: ignore[arg-type]
            percentile=pct,      # type: ignore[arg-type]  # None until reference-set step populates it
            tier=tier,           # type: ignore[arg-type]  # None until tier step populates it
            est_low=est_low,
            est_high=est_high,
            est_model=est_model,
        )
    return metrics


def _parse_fair_price(row: dict[str, str], part_id: str) -> Optional[FairPrice]:
    """Build ``Part.fair_price`` from Model A catalogue columns (empty = ``None``, never 0)."""
    fp_val = _parse_int(row.get("fair_price_lkr"), "fair_price_lkr", part_id)
    if fp_val is None:
        return None
    low_val = _parse_int(row.get("fair_price_low_lkr"), "fair_price_low_lkr", part_id)
    high_val = _parse_int(row.get("fair_price_high_lkr"), "fair_price_high_lkr", part_id)
    gap_val = _parse_float(row.get("price_gap_pct"), "price_gap_pct", part_id)
    label = _clean_cell(row.get("price_label"))
    model_id = _clean_cell(row.get("price_model_id"))
    if low_val is None or high_val is None or gap_val is None or label is None or model_id is None:
        raise ValueError(f"{part_id}: incomplete fair_price columns")
    if label not in _VALID_PRICE_LABELS:
        raise ValueError(f"{part_id}: invalid price_label {label!r}")
    return FairPrice(
        fair_price_lkr=fp_val,
        low_lkr=low_val,
        high_lkr=high_val,
        gap_pct=gap_val,
        label=label,  # type: ignore[arg-type]
        model_id=model_id,
    )


def load_catalogue_from_path(path: Path) -> list[Part]:
    """Load a catalogue CSV conforming to Section 22.2 into a list of ``Part`` objects."""
    if not path.is_file():
        raise FileNotFoundError(f"Catalogue file not found: {path}")

    with path.open("r", newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        if reader.fieldnames is None:
            raise ValueError(f"Catalogue CSV is empty: {path}")
        missing_cols = [c for c in config.CATALOGUE_COLUMNS if c not in reader.fieldnames]
        if missing_cols:
            raise ValueError(f"Catalogue CSV {path.name} missing required columns: {missing_cols}")

        parts: list[Part] = []
        for idx, row in enumerate(reader, start=2):
            part_id = _clean_cell(row.get("part_id"))
            if part_id is None:
                raise ValueError(f"{path.name} line {idx}: missing part_id")

            slot_raw = _clean_cell(row.get("slot"))
            if slot_raw not in _VALID_SLOTS:
                raise ValueError(f"{part_id}: invalid slot {slot_raw!r}")
            slot: Slot = slot_raw  # type: ignore[assignment]

            shop_raw = _clean_cell(row.get("shop"))
            if shop_raw not in _VALID_SHOPS:
                raise ValueError(f"{part_id}: invalid shop {shop_raw!r}")
            shop: ShopId = shop_raw  # type: ignore[assignment]

            name = _clean_cell(row.get("shop_product_name")) or _clean_cell(row.get("name"))
            if name is None:
                raise ValueError(f"{part_id}: missing product name")

            brand = _clean_cell(row.get("brand")) or ""
            price_lkr = _parse_int(row.get("price_lkr"), "price_lkr", part_id)
            if price_lkr is None or price_lkr <= 0:
                raise ValueError(f"{part_id}: invalid price_lkr {row.get('price_lkr')!r}")

            price_date = _clean_cell(row.get("price_date"))
            if price_date is None:
                raise ValueError(f"{part_id}: missing price_date")

            specs: dict[str, Any] = {
                col: _parse_spec_value(col, row.get(col), part_id)
                for col in config.CATALOGUE_SLOT_COLUMNS[slot]
            }
            metrics = _parse_metrics(row, slot, part_id)
            fair_price = _parse_fair_price(row, part_id)

            parts.append(
                Part(
                    part_id=part_id,
                    slot=slot,
                    shop=shop,
                    name=name,
                    brand=brand,
                    price_lkr=price_lkr,
                    price_date=price_date,
                    specs=specs,
                    metrics=metrics,
                    reference_only=False,
                    fair_price=fair_price,
                )
            )
    return parts


def load_catalogue(shop: ShopId, source: Literal["real", "sample"]) -> list[Part]:
    """Load one shop's catalogue for the requested data source (Section 22.3)."""
    if shop not in _VALID_SHOPS:
        raise ValueError(f"Unknown shop {shop!r}; expected one of {sorted(_VALID_SHOPS)}")
    if source not in _VALID_SOURCES:
        raise ValueError(f"Unknown source {source!r}; expected one of {sorted(_VALID_SOURCES)}")
    if source == "real":
        path = config.active_processed_dir() / f"catalogue_{shop}.csv"
    else:
        path = config.CATALOGUE_FILES[source][shop]
    parts = load_catalogue_from_path(path)
    for part in parts:
        if part.shop != shop:
            raise ValueError(f"{path.name}: part {part.part_id} has shop={part.shop!r}, expected {shop!r}")
    return parts


# ---------------------------------------------------------------------------
# Read-only raw file helpers (Section 5.4, 23.1)
# ---------------------------------------------------------------------------
def load_raw_shop_excel(shop: ShopId, path: Optional[Path] = None) -> pd.DataFrame:
    """Read one raw shop Excel inventory sheet without modifying ``data/raw/``."""
    if shop not in _VALID_SHOPS:
        raise ValueError(f"Unknown shop {shop!r}; expected one of {sorted(_VALID_SHOPS)}")
    excel_path = path if path is not None else config.RAW_SHOP_FILES[shop]
    if not excel_path.is_file():
        raise FileNotFoundError(f"Raw shop file not found: {excel_path}")
    return pd.read_excel(excel_path, sheet_name=config.RAW_SHOP_SHEET)


def summarize_raw_shops(
    df_a: Optional[pd.DataFrame] = None,
    df_b: Optional[pd.DataFrame] = None,
) -> pd.DataFrame:
    """Reproduce the Section 23.1 per-category count table for Shop A and Shop B."""
    if df_a is None:
        df_a = load_raw_shop_excel("shop_a")
    if df_b is None:
        df_b = load_raw_shop_excel("shop_b")

    preferred_order = [
        "Processor", "Cooler", "Motherboards", "Memory",
        "Storage", "Graphics Card", "Power Supply", "Casings",
    ]
    present = set(df_a["Category"].dropna()) | set(df_b["Category"].dropna())
    categories = [c for c in preferred_order if c in present] + sorted(present - set(preferred_order))

    rows: list[dict[str, Any]] = []
    for cat in categories:
        names_a = set(df_a.loc[df_a["Category"] == cat, "Product name"].astype(str).str.strip())
        names_b = set(df_b.loc[df_b["Category"] == cat, "Product name"].astype(str).str.strip())
        rows.append({
            "Category": cat,
            "Shop A": int((df_a["Category"] == cat).sum()),
            "Shop B": int((df_b["Category"] == cat).sum()),
            "In both (same name)": len(names_a & names_b),
            "Unique products": len(names_a | names_b),
        })

    all_a = set(df_a["Product name"].astype(str).str.strip())
    all_b = set(df_b["Product name"].astype(str).str.strip())
    rows.append({
        "Category": "Total",
        "Shop A": len(df_a),
        "Shop B": len(df_b),
        "In both (same name)": len(all_a & all_b),
        "Unique products": len(all_a | all_b),
    })
    return pd.DataFrame(rows)


def load_raw_csv(filename: str) -> pd.DataFrame:
    """Read a raw CSV dataset from ``data/raw/`` without modifying it."""
    path = config.RAW_DIR / filename
    if not path.is_file():
        raise FileNotFoundError(f"Raw CSV not found: {path}")
    return pd.read_csv(path)


def load_raw_json(filename: str) -> Any:
    """Read a raw JSON dataset from ``data/raw/`` without modifying it."""
    path = config.RAW_DIR / filename
    if not path.is_file():
        raise FileNotFoundError(f"Raw JSON not found: {path}")
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)
