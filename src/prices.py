"""Price cleaning, raw CSV export, and shop-to-shop price comparison (Sections 5.2, 23.2, 23.4).

Rules:
- Keep ``data/raw/`` immutable; export copies to ``data/interim/shop_a_prices_raw.csv`` and
  ``data/interim/shop_b_prices_raw.csv``.
- LKR prices are whole positive integers (no floats).
- Dates are normalised to ISO ``YYYY-MM-DD``.
- Shop-to-shop matching uses the normalised product name; ``Model code`` is NEVER a key.
- Flag same-product price differences exceeding ``config.PRICE_FLAG_PCT`` (default 8%).
"""
from __future__ import annotations

import re
from datetime import date, datetime
from pathlib import Path
from typing import Any, Optional

import pandas as pd

from src import config, data_loader
from src.models import ShopId

RAW_CSV_FILES: dict[ShopId, Path] = {
    "shop_a": config.INTERIM_DIR / "shop_a_prices_raw.csv",
    "shop_b": config.INTERIM_DIR / "shop_b_prices_raw.csv",
}


def parse_price_lkr(raw: Any) -> int:
    """Convert raw price text (e.g. ``'31,000 LKR'``) or number to a whole LKR ``int``."""
    if raw is None or (isinstance(raw, float) and pd.isna(raw)):
        raise ValueError("Missing price_lkr")
    if isinstance(raw, (int,)) and not isinstance(raw, bool):
        if raw <= 0:
            raise ValueError(f"Non-positive price_lkr: {raw}")
        return int(raw)
    text = str(raw).strip()
    cleaned = re.sub(r"(?i)\s*lkr\s*$", "", text).replace(",", "").strip()
    if not re.fullmatch(r"\d+(?:\.0+)?", cleaned):
        raise ValueError(f"Cannot parse price_lkr from {raw!r}")
    val = int(float(cleaned))
    if val <= 0:
        raise ValueError(f"Non-positive price_lkr: {raw!r}")
    return val


def normalize_price_date(raw: Any) -> str:
    """Convert Excel datetime/Timestamp or text date to ISO ``YYYY-MM-DD``."""
    if raw is None or (isinstance(raw, float) and pd.isna(raw)):
        raise ValueError("Missing price_date")
    if isinstance(raw, (datetime, date, pd.Timestamp)):
        return raw.strftime("%Y-%m-%d")
    text = str(raw).strip()
    m = re.match(r"^(\d{4}-\d{2}-\d{2})", text)
    if m:
        return m.group(1)
    parsed = pd.to_datetime(text, errors="raise")
    return parsed.strftime("%Y-%m-%d")


def normalize_product_name(name: str) -> str:
    """Normalised product name used for shop-to-shop matching (Section 23.4)."""
    return re.sub(r"\s+", " ", str(name).strip()).casefold()


def export_raw_price_csvs(out_dir: Optional[Path] = None) -> dict[ShopId, Path]:
    """Convert read-only raw shop Excel files into interim raw CSV copies (Section 23)."""
    target_dir = out_dir if out_dir is not None else config.INTERIM_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    written: dict[ShopId, Path] = {}
    for shop in ("shop_a", "shop_b"):
        df = data_loader.load_raw_shop_excel(shop)
        out = pd.DataFrame({
            "shop": shop,
            "category": df["Category"].astype(str).str.strip(),
            "shop_product_name": df["Product name"].astype(str).str.strip(),
            "brand": df["Brand"].astype(str).str.strip(),
            "model_code": df["Model code"].fillna("").astype(str).str.strip(),
            "price_raw": df["Price"].astype(str).str.strip(),
            "price_lkr": [parse_price_lkr(v) for v in df["Price"]],
            "date_checked": [normalize_price_date(v) for v in df["Price date"]],
            "notes": df["Warranty"].fillna("").astype(str).str.strip(),
        })
        path = target_dir / f"{shop}_prices_raw.csv"
        out.to_csv(path, index=False, encoding="utf-8", lineterminator="\n")
        written[shop] = path  # type: ignore[index]
    return written


def compare_shop_prices(
    df_a: Optional[pd.DataFrame] = None,
    df_b: Optional[pd.DataFrame] = None,
    flag_pct: float = config.PRICE_FLAG_PCT,
) -> pd.DataFrame:
    """Match Shop A and Shop B items by normalised product name and compute price differences.

    Never uses ``Model code`` as a key (Section 23.4).
    Flags pairs where ``abs_pct_diff > flag_pct`` (Section 5.2).
    """
    if df_a is None:
        df_a = data_loader.load_raw_shop_excel("shop_a")
    if df_b is None:
        df_b = data_loader.load_raw_shop_excel("shop_b")

    a = pd.DataFrame({
        "norm_name": [normalize_product_name(n) for n in df_a["Product name"]],
        "category": df_a["Category"].astype(str).str.strip(),
        "product_name": df_a["Product name"].astype(str).str.strip(),
        "brand": df_a["Brand"].astype(str).str.strip(),
        "price_a_lkr": [parse_price_lkr(v) for v in df_a["Price"]],
    })
    b = pd.DataFrame({
        "norm_name": [normalize_product_name(n) for n in df_b["Product name"]],
        "category_b": df_b["Category"].astype(str).str.strip(),
        "product_name_b": df_b["Product name"].astype(str).str.strip(),
        "brand_b": df_b["Brand"].astype(str).str.strip(),
        "price_b_lkr": [parse_price_lkr(v) for v in df_b["Price"]],
    })

    merged = a.merge(b, on="norm_name", how="outer")
    merged["category"] = merged["category"].fillna(merged["category_b"])
    merged["product_name"] = merged["product_name"].fillna(merged["product_name_b"])
    merged["brand"] = merged["brand"].fillna(merged["brand_b"])
    merged["in_both"] = merged["price_a_lkr"].notna() & merged["price_b_lkr"].notna()

    def _diff_metrics(row: pd.Series) -> pd.Series:
        if not row["in_both"]:
            return pd.Series({"diff_lkr": pd.NA, "abs_pct_diff": pd.NA, "cheaper_shop": "single_shop", "price_flag": False})
        pa = int(row["price_a_lkr"])
        pb = int(row["price_b_lkr"])
        diff = pb - pa
        pct = abs(diff) / max(pa, pb) * 100.0
        if pa == pb:
            cheaper = "identical"
        elif pa < pb:
            cheaper = "shop_a"
        else:
            cheaper = "shop_b"
        return pd.Series({
            "diff_lkr": diff,
            "abs_pct_diff": round(pct, 2),
            "cheaper_shop": cheaper,
            "price_flag": pct > flag_pct,
        })

    metrics = merged.apply(_diff_metrics, axis=1)
    out = pd.concat(
        [merged[["category", "product_name", "brand", "price_a_lkr", "price_b_lkr", "in_both"]], metrics],
        axis=1,
    )
    return out.sort_values(["category", "product_name"], ignore_index=True)
