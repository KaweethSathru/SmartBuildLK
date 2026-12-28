"""Offline 13-stage idempotent Admin Data Refresh pipeline (v3.6 Addendum Section 25).

Strictly offline — NEVER imported by ``app/app.py``, ``api/``, or ``src/refresh_jobs.py``
(enforced by AST purity tests).
CLI:
    python -m src.refresh_pipeline --migrate-initial
    python -m src.refresh_pipeline --snapshot <id> --stage <stage>
    python -m src.refresh_pipeline --snapshot <id> --stages s1,s2,...
    python -m src.refresh_pipeline --snapshot <id> --all
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

import numpy as np
import openpyxl
import pandas as pd

from src import (
    config,
    data_loader,
    evaluation,
    match_model,
    matching,
    ml3_apply,
    price_model,
    prices,
    recommender,
    reference_set,
    refresh_jobs,
    rules,
    scoring,
    tiers,
)
from src.models import Part, Request, ShopId

REQUIRED_RAW_COLUMNS: tuple[str, ...] = (
    "Category",
    "Product name",
    "Brand",
    "Model code",
    "Price",
    "supported_sockets",
    "cooler_height_mm",
    "supported_power_W",
    "supported_motherboard_form_factors",
    "max_GPU_length_mm",
    "max_cooler_height_mm",
    "Warranty",
    "Price date",
)
KNOWN_CATEGORIES: frozenset[str] = frozenset({
    "Processor",
    "Cooler",
    "Motherboards",
    "Memory",
    "Storage",
    "Graphics Card",
    "Power Supply",
    "Casings",
})
_CATEGORY_TO_SLOT_SIMPLE: dict[str, str] = {
    "Processor": "cpu",
    "Cooler": "cooler",
    "Motherboards": "motherboard",
    "Memory": "ram",
    "Graphics Card": "gpu",
    "Power Supply": "psu",
    "Casings": "case",
}


class StageBlockedError(RuntimeError):
    """Raised when a blocking validation check halts the pipeline cleanly."""


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _update_status(
    sdir: Path,
    *,
    stage: Optional[str] = None,
    stage_state: Optional[str] = None,
    stage_message: Optional[str] = None,
    overall_state: Optional[str] = None,
    error: Optional[str] = None,
    extra_stage_data: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    spath = sdir / "status.json"
    status = refresh_jobs._read_json(spath, default={"snapshot_id": sdir.name, "stages": {}, "errors": []}) or {}
    now = _utc_now()
    status["updated_at"] = now
    if overall_state is not None:
        status["state"] = overall_state
    if stage is not None:
        status["current_stage"] = stage
        st_entry = dict(status.setdefault("stages", {}).get(stage, {}))
        if stage_state == "running":
            st_entry["started_at"] = now
        if stage_state in ("done", "failed", "blocked", "waiting_review"):
            st_entry["finished_at"] = now
        if stage_state is not None:
            st_entry["state"] = stage_state
        if stage_message is not None:
            st_entry["message"] = stage_message
        if extra_stage_data:
            st_entry.update(extra_stage_data)
        st_entry["updated_at"] = now
        status["stages"][stage] = st_entry
    if error is not None:
        status.setdefault("errors", []).append({"timestamp": now, "stage": stage, "message": error})
    refresh_jobs._atomic_write_json(spath, status)
    return status


# ---------------------------------------------------------------------------
# Initial migration of current real snapshot (2026-11-14_1)
# ---------------------------------------------------------------------------
def migrate_initial_snapshot(snapshot_id: str = config.DEFAULT_SNAPSHOT_ID) -> dict[str, Any]:
    """Migrate current ``data/processed/`` and ``models/*_<id>*`` into ``data/snapshots/<id>/`` (25.3).

    Idempotent: preserves original ``data/processed/`` and ``models/`` copies so Step 3–17 tests remain green.
    Runs the real publish gate and raises ``StageBlockedError`` before going live if it does not pass.
    """
    sid = refresh_jobs.validate_snapshot_id(snapshot_id)
    sdir = refresh_jobs.snapshot_dir(sid)
    for sub in ("raw", "interim", "processed", "models", "reports"):
        (sdir / sub).mkdir(parents=True, exist_ok=True)

    copied_processed: list[str] = []
    for fname in ("catalogue_shop_a.csv", "catalogue_shop_b.csv", "market_reference_set.csv"):
        src_p = config.PROCESSED_DIR / fname
        if src_p.is_file():
            shutil.copy2(src_p, sdir / "processed" / fname)
            copied_processed.append(fname)

    copied_models: list[str] = []
    if config.MODELS_DIR.is_dir():
        for mp in sorted(config.MODELS_DIR.glob(f"*{sid}*")):
            if mp.is_file():
                shutil.copy2(mp, sdir / "models" / mp.name)
                copied_models.append(mp.name)

    copied_interim: list[str] = []
    for fname in ("shop_a_prices_raw.csv", "shop_b_prices_raw.csv", "price_comparison.csv", "match_training_pairs.csv"):
        src_i = config.INTERIM_DIR / fname
        if src_i.is_file():
            shutil.copy2(src_i, sdir / "interim" / fname)
            copied_interim.append(fname)

    if not refresh_jobs.gate_is_current(sdir):
        gate = _stage_harness(sid, sdir)
        if not gate["passed"]:
            raise StageBlockedError(
                f"Publish gate failed for {sid!r} with {gate['violations_count']} violation(s); snapshot not published."
            )

    now = _utc_now()
    status = {
        "snapshot_id": sid,
        "created_at": now,
        "updated_at": now,
        "note": "Initial migration from data/processed and models/ (Step 18).",
        "state": "published",
        "current_stage": "diff",
        "job_id": None,
        "published": True,
        "published_at": now,
        "stages": {st: {"state": "done", "updated_at": now} for st in refresh_jobs.PIPELINE_STAGES},
        "errors": [],
    }
    refresh_jobs._atomic_write_json(sdir / "status.json", status)

    already_active = (
        config.ACTIVE_SNAPSHOT_FILE.is_file()
        and (refresh_jobs._read_json(config.ACTIVE_SNAPSHOT_FILE) or {}).get("snapshot_id") == sid
    )
    if not already_active:
        refresh_jobs._atomic_write_json(
            config.ACTIVE_SNAPSHOT_FILE,
            {"snapshot_id": sid, "published_at": now, "previous": None},
        )
        refresh_jobs._append_history("migrate_initial", sid, None, note="Initial v3.6 snapshot migration")

    return {
        "snapshot_id": sid,
        "snapshot_dir": str(sdir),
        "copied_processed": copied_processed,
        "copied_models": copied_models,
        "copied_interim": copied_interim,
        "active_file": str(config.ACTIVE_SNAPSHOT_FILE),
    }


# ---------------------------------------------------------------------------
# Stage 1: upload
# ---------------------------------------------------------------------------
def _stage_upload(
    snapshot_id: str,
    sdir: Path,
    *,
    shop_a_source: Optional[Path] = None,
    shop_b_source: Optional[Path] = None,
) -> dict[str, Any]:
    raw_dir = sdir / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    raw_a = raw_dir / "shop_a.xlsx"
    raw_b = raw_dir / "shop_b.xlsx"
    if shop_a_source is not None:
        shutil.copy2(shop_a_source, raw_a)
    if shop_b_source is not None:
        shutil.copy2(shop_b_source, raw_b)
    if not raw_a.is_file() or not raw_b.is_file():
        raise FileNotFoundError(f"Missing raw shop Excel files in {raw_dir}")

    info = {
        "shop_a_sha256": refresh_jobs.sha256_bytes(raw_a.read_bytes()),
        "shop_b_sha256": refresh_jobs.sha256_bytes(raw_b.read_bytes()),
        "shop_a_bytes": raw_a.stat().st_size,
        "shop_b_bytes": raw_b.stat().st_size,
    }
    return info


# ---------------------------------------------------------------------------
# Stage 2: validate (Section 25.5)
# ---------------------------------------------------------------------------
def _load_previous_snapshot_catalogues(snapshot_id: str) -> dict[ShopId, pd.DataFrame]:
    active_id = config.active_snapshot_id()
    if active_id == snapshot_id:
        ptr = refresh_jobs.read_active_pointer()
        prev_id = ptr.get("previous") or active_id
    else:
        prev_id = active_id
    proc_dir = config.active_processed_dir(prev_id)
    out: dict[ShopId, pd.DataFrame] = {}
    for shop in config.SHOP_IDS:
        sid: ShopId = shop  # type: ignore[assignment]
        p = proc_dir / f"catalogue_{sid}.csv"
        if p.is_file():
            out[sid] = pd.read_csv(p, dtype=str).fillna("")
    return out


def _stage_validate(snapshot_id: str, sdir: Path) -> dict[str, Any]:
    blocking_errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    parsed_shops: dict[ShopId, pd.DataFrame] = {}
    shop_dates: dict[ShopId, Optional[str]] = {"shop_a": None, "shop_b": None}
    shop_row_counts: dict[ShopId, int] = {"shop_a": 0, "shop_b": 0}

    for shop in ("shop_a", "shop_b"):
        sid: ShopId = shop  # type: ignore[assignment]
        xlsx_path = sdir / "raw" / f"{sid}.xlsx"
        if not xlsx_path.is_file():
            blocking_errors.append({"shop": sid, "check": "file_exists", "row": None, "message": f"{sid}.xlsx is missing."})
            continue

        # 1. Sheet check
        try:
            wb = openpyxl.load_workbook(xlsx_path, read_only=True, data_only=True)
            sheet_names = list(wb.sheetnames)
            wb.close()
        except Exception as exc:
            blocking_errors.append({
                "shop": sid,
                "check": "excel_readable",
                "row": None,
                "message": f"Cannot open {sid}.xlsx as a valid Excel workbook: {exc}",
            })
            continue

        if config.RAW_SHOP_SHEET not in sheet_names:
            blocking_errors.append({
                "shop": sid,
                "check": "sheet_exists",
                "row": None,
                "message": f"Required sheet '{config.RAW_SHOP_SHEET}' missing in {sid}.xlsx (found: {sheet_names}).",
            })
            continue

        df = pd.read_excel(xlsx_path, sheet_name=config.RAW_SHOP_SHEET)
        shop_row_counts[sid] = len(df)

        # 2. Exact 13 required columns check
        actual_cols = [str(c).strip() for c in df.columns]
        missing_cols = [c for c in REQUIRED_RAW_COLUMNS if c not in actual_cols]
        if missing_cols:
            blocking_errors.append({
                "shop": sid,
                "check": "required_columns",
                "row": None,
                "message": f"Missing required column(s) in {sid}.xlsx: {missing_cols}.",
            })
            continue

        # 3. Row-level checks: Category, Price, Price date
        seen_dates: set[str] = set()
        norm_prices: dict[str, list[int]] = {}
        clean_rows: list[dict[str, Any]] = []
        for idx, r in df.iterrows():
            excel_row = int(idx) + 2
            cat = "" if pd.isna(r["Category"]) else str(r["Category"]).strip()
            pname = "" if pd.isna(r["Product name"]) else str(r["Product name"]).strip()
            if cat not in KNOWN_CATEGORIES:
                blocking_errors.append({
                    "shop": sid,
                    "check": "known_category",
                    "row": excel_row,
                    "message": f"Row {excel_row}: unknown Category {cat!r} for '{pname}'.",
                })

            p_val: Optional[int] = None
            try:
                p_val = prices.parse_price_lkr(r["Price"])
            except Exception as exc:
                blocking_errors.append({
                    "shop": sid,
                    "check": "positive_int_price",
                    "row": excel_row,
                    "message": f"Row {excel_row}: invalid price {r['Price']!r} ({exc}).",
                })

            d_val: Optional[str] = None
            try:
                d_val = prices.normalize_price_date(r["Price date"])
                seen_dates.add(d_val)
            except Exception as exc:
                blocking_errors.append({
                    "shop": sid,
                    "check": "valid_price_date",
                    "row": excel_row,
                    "message": f"Row {excel_row}: invalid Price date {r['Price date']!r} ({exc}).",
                })

            if pname:
                nn = prices.normalize_product_name(pname)
                norm_prices.setdefault(nn, []).append(excel_row)
                if p_val is not None and d_val is not None:
                    clean_rows.append({"category": cat, "name": pname, "norm_name": nn, "price_lkr": p_val, "price_date": d_val})

        if len(seen_dates) > 1:
            blocking_errors.append({
                "shop": sid,
                "check": "single_price_date",
                "row": None,
                "message": f"{sid}.xlsx has multiple price dates ({sorted(seen_dates)}); expected exactly one.",
            })
        elif len(seen_dates) == 1:
            shop_dates[sid] = next(iter(seen_dates))

        # Warning 1: duplicate normalised product names inside one shop
        for nn, row_nums in sorted(norm_prices.items()):
            if len(row_nums) > 1:
                warnings.append({
                    "shop": sid,
                    "check": "duplicate_product_name",
                    "row": row_nums[0],
                    "message": f"Duplicate product name '{nn}' in {sid}.xlsx at rows {row_nums}.",
                })

        parsed_shops[sid] = pd.DataFrame(clean_rows)

    # Warnings vs previous snapshot & cross-shop (computed whenever parsed rows exist)
    prev_cats = _load_previous_snapshot_catalogues(snapshot_id)
    for shop in ("shop_a", "shop_b"):
        sid = shop  # type: ignore[assignment]
        cur_df = parsed_shops.get(sid)
        prev_df = prev_cats.get(sid)
        if cur_df is None or cur_df.empty or prev_df is None or prev_df.empty:
            continue

        # Warning 5: older price date than previous snapshot
        prev_dates = sorted({str(d).strip() for d in prev_df["price_date"] if str(d).strip()})
        cur_date = shop_dates.get(sid)
        if prev_dates and cur_date and cur_date < prev_dates[-1]:
            warnings.append({
                "shop": sid,
                "check": "older_price_date",
                "row": None,
                "message": f"{sid} price date ({cur_date}) is older than previous snapshot date ({prev_dates[-1]}).",
            })

        # Warning 2: price jump > REFRESH_PRICE_JUMP_FLAG_PCT vs previous snapshot
        prev_price_map: dict[str, int] = {}
        for _, pr in prev_df.iterrows():
            nm = prices.normalize_product_name(pr["shop_product_name"])
            try:
                prev_price_map[nm] = int(float(pr["price_lkr"]))
            except (TypeError, ValueError):
                continue
        for _, cr in cur_df.iterrows():
            old_p = prev_price_map.get(cr["norm_name"])
            if old_p and old_p > 0:
                pct_jump = abs(cr["price_lkr"] - old_p) / old_p * 100.0
                if pct_jump > float(config.REFRESH_PRICE_JUMP_FLAG_PCT):
                    warnings.append({
                        "shop": sid,
                        "check": "price_jump",
                        "row": None,
                        "message": (
                            f"{cr['name']} changed by {pct_jump:.1f}% "
                            f"(LKR {old_p:,} -> LKR {cr['price_lkr']:,}, threshold {config.REFRESH_PRICE_JUMP_FLAG_PCT}%)."
                        ),
                    })

        # Warning 4: category row count change > 20% vs previous snapshot
        slot_to_cat = {
            "cpu": "Processor", "cooler": "Cooler", "motherboard": "Motherboards",
            "ram": "Memory", "ssd": "Storage", "hdd": "Storage",
            "gpu": "Graphics Card", "psu": "Power Supply", "case": "Casings",
        }
        prev_cat_counts: dict[str, int] = {}
        for sl in prev_df["slot"]:
            cname = slot_to_cat.get(str(sl), str(sl))
            prev_cat_counts[cname] = prev_cat_counts.get(cname, 0) + 1
        cur_cat_counts = cur_df["category"].value_counts().to_dict()
        for cname in sorted(set(prev_cat_counts) | set(cur_cat_counts)):
            old_n = prev_cat_counts.get(cname, 0)
            new_n = int(cur_cat_counts.get(cname, 0))
            if old_n > 0:
                delta_pct = abs(new_n - old_n) / old_n * 100.0
                if delta_pct > 20.0:
                    warnings.append({
                        "shop": sid,
                        "check": "category_count_change",
                        "row": None,
                        "message": f"{sid} category '{cname}' row count changed {old_n} -> {new_n} ({delta_pct:.1f}% > 20%).",
                    })

    # Warning 3: cross-shop price difference > PRICE_FLAG_PCT (8%)
    df_a = parsed_shops.get("shop_a")
    df_b = parsed_shops.get("shop_b")
    if df_a is not None and not df_a.empty and df_b is not None and not df_b.empty:
        map_a = {r["norm_name"]: (r["name"], int(r["price_lkr"])) for _, r in df_a.iterrows()}
        map_b = {r["norm_name"]: (r["name"], int(r["price_lkr"])) for _, r in df_b.iterrows()}
        for nn in sorted(set(map_a) & set(map_b)):
            name_a, pa = map_a[nn]
            _name_b, pb = map_b[nn]
            lo, hi = min(pa, pb), max(pa, pb)
            if lo > 0:
                diff_pct = (hi - lo) / lo * 100.0
                if diff_pct > float(config.PRICE_FLAG_PCT):
                    warnings.append({
                        "shop": "both",
                        "check": "cross_shop_price_diff",
                        "row": None,
                        "message": (
                            f"{name_a}: cross-shop difference {diff_pct:.1f}% "
                            f"(LKR {pa:,} vs LKR {pb:,}, threshold {config.PRICE_FLAG_PCT}%)."
                        ),
                    })

    report = {
        "snapshot_id": snapshot_id,
        "valid": len(blocking_errors) == 0,
        "blocking_error_count": len(blocking_errors),
        "warning_count": len(warnings),
        "shop_dates": shop_dates,
        "shop_row_counts": shop_row_counts,
        "blocking_errors": blocking_errors,
        "warnings": warnings,
    }
    refresh_jobs._atomic_write_json(sdir / "reports" / "validation_report.json", report)
    if not report["valid"]:
        raise StageBlockedError(
            f"Validation failed with {len(blocking_errors)} blocking error(s): {blocking_errors[0]['message']}"
        )
    return report


# ---------------------------------------------------------------------------
# Stage 3: clean
# ---------------------------------------------------------------------------
def _infer_slot_from_raw(category: str, product_name: str) -> str:
    if category == "Storage":
        return str(matching.parse_storage(product_name)["slot"])
    return _CATEGORY_TO_SLOT_SIMPLE[category]


def _stage_clean(snapshot_id: str, sdir: Path) -> dict[str, Any]:
    interim_dir = sdir / "interim"
    interim_dir.mkdir(parents=True, exist_ok=True)
    cleaned_dfs: dict[ShopId, pd.DataFrame] = {}

    for shop in ("shop_a", "shop_b"):
        sid: ShopId = shop  # type: ignore[assignment]
        raw_df = pd.read_excel(sdir / "raw" / f"{sid}.xlsx", sheet_name=config.RAW_SHOP_SHEET)
        rows: list[dict[str, Any]] = []
        for idx, r in raw_df.iterrows():
            cat = str(r["Category"]).strip()
            pname = str(r["Product name"]).strip()
            brand = "" if pd.isna(r["Brand"]) else str(r["Brand"]).strip()
            model_code = "" if pd.isna(r["Model code"]) else str(r["Model code"]).strip()
            warranty = "" if pd.isna(r["Warranty"]) else str(r["Warranty"]).strip()
            p_lkr = prices.parse_price_lkr(r["Price"])
            p_date = prices.normalize_price_date(r["Price date"])
            slot = _infer_slot_from_raw(cat, pname)
            rows.append({
                "row_id": f"{sid}:{idx + 1:04d}",
                "shop": sid,
                "category": cat,
                "slot": slot,
                "shop_product_name": pname,
                "norm_name": prices.normalize_product_name(pname),
                "brand": brand,
                "model_code": model_code,
                "warranty": warranty,
                "price_lkr": p_lkr,
                "price_date": p_date,
            })
        cdf = pd.DataFrame(rows)
        cdf.to_csv(interim_dir / f"{sid}_prices_clean.csv", index=False, encoding="utf-8", lineterminator="\n")
        cleaned_dfs[sid] = cdf

    # Cross-shop price comparison
    a_map = {r["norm_name"]: r for _, r in cleaned_dfs["shop_a"].iterrows()}
    b_map = {r["norm_name"]: r for _, r in cleaned_dfs["shop_b"].iterrows()}
    cmp_rows: list[dict[str, Any]] = []
    for nn in sorted(set(a_map) & set(b_map)):
        ra, rb = a_map[nn], b_map[nn]
        pa, pb = int(ra["price_lkr"]), int(rb["price_lkr"])
        diff_pct = round(abs(pa - pb) / min(pa, pb) * 100.0, 2) if min(pa, pb) > 0 else 0.0
        cmp_rows.append({
            "slot": ra["slot"],
            "product_name": ra["shop_product_name"],
            "price_shop_a_lkr": pa,
            "price_shop_b_lkr": pb,
            "abs_diff_lkr": abs(pa - pb),
            "pct_diff": diff_pct,
            "flagged": diff_pct > float(config.PRICE_FLAG_PCT),
        })
    pd.DataFrame(cmp_rows).to_csv(interim_dir / "price_comparison.csv", index=False, encoding="utf-8", lineterminator="\n")
    return {"shop_a_rows": len(cleaned_dfs["shop_a"]), "shop_b_rows": len(cleaned_dfs["shop_b"]), "shared_pairs": len(cmp_rows)}


# ---------------------------------------------------------------------------
# Stage 4: link (exact carry-over + Model B) & Stage 5: review queue
# ---------------------------------------------------------------------------
def _find_active_match_model_path() -> Optional[Path]:
    active_id = config.active_snapshot_id()
    for cand in (
        config.active_models_dir(active_id) / f"match_model_{active_id}.joblib",
        config.MODELS_DIR / f"match_model_{active_id}.joblib",
        config.MODELS_DIR / f"match_model_{config.DEFAULT_SNAPSHOT_ID}.joblib",
    ):
        if cand.is_file():
            return cand
    return None


def _build_known_pool(prev_cats: Mapping[ShopId, pd.DataFrame]) -> pd.DataFrame:
    frames = [df for df in prev_cats.values() if df is not None and not df.empty]
    if not frames:
        return pd.DataFrame(columns=list(config.CATALOGUE_COLUMNS) + ["norm_name"])
    combined = pd.concat(frames, ignore_index=True)
    combined["norm_name"] = combined["shop_product_name"].map(prices.normalize_product_name)
    # Prefer manufacturer_manual rows first when deduplicating across Shop A / Shop B
    combined["_src_rank"] = combined["spec_source"].map(lambda s: 0 if str(s) == "manufacturer_manual" else 1)
    combined = (
        combined.sort_values(["slot", "norm_name", "_src_rank", "part_id"])
        .drop_duplicates(subset=["slot", "norm_name"], keep="first")
        .drop(columns=["_src_rank"])
        .reset_index(drop=True)
    )
    return combined


def _missing_critical_fields_for_row(slot: str, raw_row: Mapping[str, Any], known_row: Optional[Mapping[str, Any]], manual_override: Optional[Mapping[str, Any]]) -> list[str]:
    """Return list of missing critical rule fields for a product after parsing + carry-over + manual entry."""
    if slot in ("cooler", "ram", "ssd", "hdd", "psu"):
        return []
    merged: dict[str, Any] = {}
    if known_row is not None:
        for k, v in known_row.items():
            if v is not None and str(v).strip() != "":
                merged[k] = v
    if manual_override is not None:
        for k, v in manual_override.items():
            if v is not None and str(v).strip() != "":
                merged[k] = v

    pname = str(raw_row.get("shop_product_name") or raw_row.get("Product name") or "")
    if slot == "cpu":
        cp = matching.parse_cpu(pname)
        for k, v in cp.items():
            if k not in merged and v is not None:
                merged[k] = v
        needed = ("socket", "processor_power_w", "integrated_graphics")
    elif slot == "motherboard":
        mb = matching.parse_motherboard(pname)
        for k, v in mb.items():
            if k not in merged and v is not None:
                merged[k] = v
        needed = ("socket", "board_class", "memory_type", "form_factor")
    elif slot == "gpu":
        gp = matching.parse_gpu(pname)
        for k, v in gp.items():
            if k not in merged and v is not None:
                merged[k] = v
        needed = ("gpu_model", "length_mm", "board_power_w")
    elif slot == "case":
        needed = ("drive_bays_3_5", "drive_bays_2_5")
    else:
        return []

    return [f for f in needed if merged.get(f) is None or str(merged.get(f)).strip() == ""]


def _rebuild_manual_entry_queue(snapshot_id: str, sdir: Path, manual_dir: Optional[Path] = None) -> list[dict[str, Any]]:
    """Build ``interim/manual_entry_queue.json`` from ``link_decisions.csv`` + ``review_decisions.csv``."""
    prev_cats = _load_previous_snapshot_catalogues(snapshot_id)
    known_pool = _build_known_pool(prev_cats)
    known_by_id = {str(r["part_id"]): r.to_dict() for _, r in known_pool.iterrows()}
    manual_overrides = matching.load_manual_entry_overrides(manual_dir=manual_dir)
    review_map = refresh_jobs._load_review_decisions_map(sdir)

    lpath = sdir / "interim" / "link_decisions.csv"
    if not lpath.is_file():
        return []
    ldf = pd.read_csv(lpath, dtype=str).fillna("")

    seen_queue: dict[tuple[str, str], dict[str, Any]] = {}
    for _, r in ldf.iterrows():
        row_id = str(r["row_id"])
        slot = str(r["slot"])
        shop = str(r["shop"])
        pname = str(r["new_product_name"])
        nn = prices.normalize_product_name(pname)
        sugg = str(r["suggested_decision"])

        rev = review_map.get(row_id)
        if rev:
            eff_dec = rev.get("decision", "")
            eff_cid = rev.get("candidate_id", "")
        else:
            eff_dec = "accept" if sugg in ("exact_carry_over", "auto_accept") else "new_product"
            eff_cid = str(r.get("cand1_id", "")) if eff_dec == "accept" else ""

        if eff_dec == "skip":
            continue

        known_row = known_by_id.get(eff_cid) if eff_dec == "accept" else None
        manual_ov = manual_overrides.get((slot, nn))
        missing_fields = _missing_critical_fields_for_row(slot, {"shop_product_name": pname}, known_row, manual_ov)
        if not missing_fields:
            continue

        key = (slot, nn)
        if key in seen_queue:
            existing_shops = set(seen_queue[key]["shops"].split(";")) if seen_queue[key]["shops"] else set()
            existing_shops.add(shop)
            seen_queue[key]["shops"] = ";".join(sorted(existing_shops))
        else:
            seen_queue[key] = {
                "slot": slot,
                "product_name": pname,
                "brand": str(r.get("brand", "")),
                "shops": shop,
                "row_id": row_id,
                "missing_fields": missing_fields,
                "required_meta": ["source_url", "date_verified"],
            }

    queue_list = [seen_queue[k] for k in sorted(seen_queue)]
    refresh_jobs._atomic_write_json(sdir / "interim" / "manual_entry_queue.json", queue_list)
    return queue_list


def _stage_link(snapshot_id: str, sdir: Path, *, manual_dir: Optional[Path] = None) -> dict[str, Any]:
    interim_dir = sdir / "interim"
    prev_cats = _load_previous_snapshot_catalogues(snapshot_id)
    known_pool = _build_known_pool(prev_cats)
    known_exact: dict[tuple[str, str], dict[str, Any]] = {
        (str(r["slot"]), str(r["norm_name"])): r.to_dict()
        for _, r in known_pool.iterrows()
    }
    records_df = pd.DataFrame([
        {
            "candidate_id": str(r["part_id"]),
            "candidate_name": str(r["shop_product_name"]),
            "slot": str(r["slot"]),
            "brand": str(r["brand"]),
        }
        for _, r in known_pool.iterrows()
    ])

    all_clean: list[pd.DataFrame] = []
    for shop in ("shop_a", "shop_b"):
        p = interim_dir / f"{shop}_prices_clean.csv"
        if p.is_file():
            all_clean.append(pd.read_csv(p, dtype=str).fillna(""))
    clean_df = pd.concat(all_clean, ignore_index=True) if all_clean else pd.DataFrame()

    non_exact_queries: list[dict[str, Any]] = []
    exact_rows: dict[str, dict[str, Any]] = {}

    for _, r in clean_df.iterrows():
        row_id = str(r["row_id"])
        slot = str(r["slot"])
        nn = str(r["norm_name"])
        matched = known_exact.get((slot, nn))
        if matched is not None:
            exact_rows[row_id] = {
                "row_id": row_id,
                "task": "B1",
                "shop": str(r["shop"]),
                "slot": slot,
                "new_product_name": str(r["shop_product_name"]),
                "brand": str(r["brand"]),
                "suggested_decision": "exact_carry_over",
                "veto_reason": "",
                "cand1_id": str(matched["part_id"]),
                "cand1_name": str(matched["shop_product_name"]),
                "cand1_p": "1.0",
                "cand1_sim": "100.0",
                "cand1_veto": "",
                "cand2_id": "", "cand2_name": "", "cand2_p": "", "cand2_sim": "", "cand2_veto": "",
                "cand3_id": "", "cand3_name": "", "cand3_p": "", "cand3_sim": "", "cand3_veto": "",
            }
        else:
            non_exact_queries.append({
                "query_id": row_id,
                "query_name": str(r["shop_product_name"]),
                "shop": str(r["shop"]),
                "slot": slot,
                "brand": str(r["brand"]),
            })

    # Score non-exact queries with Model B (or fallback blocking if no model artifact exists)
    scored_by_qid: dict[str, list[dict[str, Any]]] = {}
    decision_by_qid: dict[str, str] = {}
    model_path = _find_active_match_model_path()

    if non_exact_queries and not records_df.empty:
        q_df = pd.DataFrame(non_exact_queries)
        cand_pairs = match_model.generate_candidate_pairs(q_df, records_df, task="B1")
        if not cand_pairs.empty:
            feat_df = match_model.pair_features(cand_pairs)
            cand_pairs = cand_pairs.copy()
            cand_pairs["sim"] = feat_df["token_set_ratio"].to_numpy(dtype=float)
            if model_path is not None:
                pred_df = match_model.predict_decisions(cand_pairs, str(model_path))
                for qid, grp in pred_df.groupby("query_id", sort=False):
                    g_sorted = grp.sort_values(["p", "sim", "candidate_id"], ascending=[False, False, True])
                    decision_by_qid[str(qid)] = str(g_sorted["decision"].iloc[0])
                    scored_by_qid[str(qid)] = g_sorted.head(3).to_dict("records")
            else:
                for qid, grp in cand_pairs.groupby("query_id", sort=False):
                    g_sorted = grp.sort_values(["sim", "candidate_id"], ascending=[False, True])
                    top_sim = float(g_sorted["sim"].iloc[0])
                    decision_by_qid[str(qid)] = "review" if top_sim >= 60.0 else "reject"
                    scored_by_qid[str(qid)] = [
                        {
                            "candidate_id": row["candidate_id"],
                            "candidate_name": row["candidate_name"],
                            "p": round(float(row["sim"]) / 100.0, 4),
                            "sim": row["sim"],
                            "veto_reason": match_model.hard_veto(str(row["query_name"]), str(row["candidate_name"])) or "",
                        }
                        for _, row in g_sorted.head(3).iterrows()
                    ]

    link_rows: list[dict[str, Any]] = []
    for _, r in clean_df.iterrows():
        row_id = str(r["row_id"])
        if row_id in exact_rows:
            link_rows.append(exact_rows[row_id])
            continue
        cands = scored_by_qid.get(row_id, [])
        dec = decision_by_qid.get(row_id, "reject")
        top_veto = str(cands[0].get("veto_reason") or "") if cands else ""
        rec: dict[str, Any] = {
            "row_id": row_id,
            "task": "B1",
            "shop": str(r["shop"]),
            "slot": str(r["slot"]),
            "new_product_name": str(r["shop_product_name"]),
            "brand": str(r["brand"]),
            "suggested_decision": dec,
            "veto_reason": top_veto,
        }
        for rank in (1, 2, 3):
            if rank <= len(cands):
                c = cands[rank - 1]
                rec[f"cand{rank}_id"] = str(c.get("candidate_id", ""))
                rec[f"cand{rank}_name"] = str(c.get("candidate_name", ""))
                rec[f"cand{rank}_p"] = f"{float(c['p']):.4f}" if c.get("p") is not None else ""
                rec[f"cand{rank}_sim"] = f"{float(c['sim']):.1f}" if c.get("sim") is not None else ""
                rec[f"cand{rank}_veto"] = str(c.get("veto_reason") or "")
            else:
                rec[f"cand{rank}_id"] = ""
                rec[f"cand{rank}_name"] = ""
                rec[f"cand{rank}_p"] = ""
                rec[f"cand{rank}_sim"] = ""
                rec[f"cand{rank}_veto"] = ""
        link_rows.append(rec)

    fieldnames = [
        "row_id", "task", "shop", "slot", "new_product_name", "brand", "suggested_decision", "veto_reason",
        "cand1_id", "cand1_name", "cand1_p", "cand1_sim", "cand1_veto",
        "cand2_id", "cand2_name", "cand2_p", "cand2_sim", "cand2_veto",
        "cand3_id", "cand3_name", "cand3_p", "cand3_sim", "cand3_veto",
    ]
    lpath = interim_dir / "link_decisions.csv"
    with lpath.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(link_rows)

    queue = _rebuild_manual_entry_queue(snapshot_id, sdir, manual_dir=manual_dir)
    counts: dict[str, int] = {}
    for lr in link_rows:
        counts[lr["suggested_decision"]] = counts.get(lr["suggested_decision"], 0) + 1
    return {"total_linked_rows": len(link_rows), "by_decision": counts, "manual_entry_queue_count": len(queue)}


def _stage_review(snapshot_id: str, sdir: Path, *, manual_dir: Optional[Path] = None) -> dict[str, Any]:
    queue = _rebuild_manual_entry_queue(snapshot_id, sdir, manual_dir=manual_dir)
    review_map = refresh_jobs._load_review_decisions_map(sdir)
    return {"decided_review_rows": len(review_map), "manual_entry_queue_remaining": len(queue)}


# ---------------------------------------------------------------------------
# Stage 6: build_catalogues
# ---------------------------------------------------------------------------
def _stage_build_catalogues(snapshot_id: str, sdir: Path, *, manual_dir: Optional[Path] = None) -> dict[str, Any]:
    prev_cats = _load_previous_snapshot_catalogues(snapshot_id)
    known_pool = _build_known_pool(prev_cats)
    known_by_id = {str(r["part_id"]): r.to_dict() for _, r in known_pool.iterrows()}

    lpath = sdir / "interim" / "link_decisions.csv"
    link_map: dict[tuple[str, str], dict[str, str]] = {}
    if lpath.is_file():
        with lpath.open("r", newline="", encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                link_map[(str(r["shop"]), prices.normalize_product_name(r["new_product_name"]))] = dict(r)

    review_map = refresh_jobs._load_review_decisions_map(sdir)
    manual_overrides = matching.load_manual_entry_overrides(manual_dir=manual_dir)
    bench = matching._load_benchmark_tables()

    proc_dir = sdir / "processed"
    proc_dir.mkdir(parents=True, exist_ok=True)
    counts: dict[str, int] = {}

    for shop in ("shop_a", "shop_b"):
        sid: ShopId = shop  # type: ignore[assignment]
        raw_df = pd.read_excel(sdir / "raw" / f"{sid}.xlsx", sheet_name=config.RAW_SHOP_SHEET)

        # Filter out rows skipped by admin review
        kept_indices: list[int] = []
        row_carry_map: dict[str, tuple[dict[str, Any], str, int]] = {}
        for idx, r in raw_df.iterrows():
            pname = str(r["Product name"]).strip()
            nn = prices.normalize_product_name(pname)
            lrow = link_map.get((sid, nn))
            if lrow:
                row_id = lrow["row_id"]
                rev = review_map.get(row_id)
                if rev:
                    dec = rev.get("decision", "")
                    cid = rev.get("candidate_id", "")
                    conf = 100
                    method = "admin_review"
                else:
                    sugg = lrow["suggested_decision"]
                    if sugg == "exact_carry_over":
                        dec, cid, conf, method = "accept", lrow["cand1_id"], 100, "exact_carry_over"
                    elif sugg == "auto_accept":
                        p_val = float(lrow["cand1_p"]) if lrow["cand1_p"] else 1.0
                        dec, cid, conf, method = "accept", lrow["cand1_id"], int(round(100 * p_val)), "ml_classifier"
                    else:
                        dec, cid, conf, method = "new_product", "", 0, ""

                if dec == "skip":
                    continue
                if dec == "accept" and cid in known_by_id:
                    row_carry_map[nn] = (known_by_id[cid], method, conf)
            kept_indices.append(idx)

        filtered_raw = raw_df.iloc[kept_indices].reset_index(drop=True)
        out_path = proc_dir / f"catalogue_{sid}.csv"
        cat_df = matching.build_shop_catalogue(
            sid,
            raw_df=filtered_raw,
            bench=bench,
            out_path=out_path,
            manual_overrides=manual_overrides,
            snapshot_id=snapshot_id,
        )

        # Apply verified carry-over from previous snapshot where not already covered by fresh manual_entry
        if row_carry_map and not cat_df.empty:
            updated_rows: list[dict[str, Any]] = []
            for _, crow in cat_df.iterrows():
                row_dict = crow.to_dict()
                nn = prices.normalize_product_name(row_dict["shop_product_name"])
                carry_info = row_carry_map.get(nn)
                if carry_info is not None:
                    known_row, method, conf = carry_info
                    # Preserve fresh price_lkr, price_date, shop, part_id, snapshot_id; carry over verified specs/benchmarks
                    slot = str(row_dict["slot"])
                    slot_spec_cols = set(config.CATALOGUE_SLOT_COLUMNS.get(slot, ()))
                    metric_cols = {
                        f"{m}_{s}"
                        for m in config.METRICS
                        for s in ("key", "score", "type")
                        if config.METRICS[m]["category"] == slot
                    }
                    # Only copy measured/modelled/proxy benchmarks (never copy stale ML-3 estimates; Stage 7 recomputes!)
                    known_m_types = {
                        m: str(known_row.get(f"{m}_type", "")).strip()
                        for m in config.METRICS
                        if config.METRICS[m]["category"] == slot
                    }
                    carry_cols = set(slot_spec_cols)
                    for m, mt in known_m_types.items():
                        if mt in ("measured", "modelled", "proxy"):
                            carry_cols.update({f"{m}_key", f"{m}_score", f"{m}_type"})

                    for col in carry_cols:
                        cur_val = str(row_dict.get(col, "")).strip()
                        k_val = str(known_row.get(col, "")).strip()
                        if k_val != "" and (cur_val == "" or str(known_row.get("spec_source", "")) == "manufacturer_manual"):
                            row_dict[col] = k_val

                    if str(row_dict.get("spec_source", "")) != "manufacturer_manual":
                        k_src = str(known_row.get("spec_source", "")).strip()
                        if k_src:
                            row_dict["spec_source"] = k_src
                        k_url = str(known_row.get("source_url", "")).strip()
                        if k_url and not str(row_dict.get("source_url", "")).strip():
                            row_dict["source_url"] = k_url
                        k_dv = str(known_row.get("date_verified", "")).strip()
                        if k_dv:
                            row_dict["date_verified"] = k_dv
                    if method == "ml_classifier":
                        row_dict["match_method"] = "ml_classifier"
                        row_dict["match_confidence"] = str(conf)
                    if str(row_dict.get("spec_source", "")) == "manufacturer_manual":
                        row_dict["match_status"] = "verified"

                # Re-ensure snapshot_id & clear any stale tier/fair-price columns before Stages 7-10
                row_dict["snapshot_id"] = snapshot_id
                for fp_col in config.CATALOGUE_FAIR_PRICE_COLUMNS:
                    row_dict[fp_col] = ""
                updated_rows.append(row_dict)

            with out_path.open("w", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=list(config.CATALOGUE_COLUMNS), lineterminator="\n")
                writer.writeheader()
                for ur in updated_rows:
                    writer.writerow({c: ur.get(c, "") for c in config.CATALOGUE_COLUMNS})

        counts[sid] = len(filtered_raw)

    return {"catalogue_rows": counts}


# ---------------------------------------------------------------------------
# Stages 7–11: ML-3, reference_set, tiers, price_model, match_model_retrain
# ---------------------------------------------------------------------------
def _stage_ml3_apply(snapshot_id: str, sdir: Path) -> dict[str, Any]:
    proc_dir = sdir / "processed"
    models_dir = sdir / "models"
    models_dir.mkdir(parents=True, exist_ok=True)
    results: dict[str, Any] = {}
    for metric in ("cpu_mt", "gpu_compute"):
        try:
            results[metric] = ml3_apply.apply_estimates(
                snapshot_id=snapshot_id,
                metric=metric,
                processed_dir=proc_dir,
                models_dir=models_dir,
                rebuild_reference_and_tiers=False,
            )
        except FileNotFoundError as exc:
            results[metric] = {"metric": metric, "gate_passed": False, "gate_reasons": [str(exc)], "estimated_rows": 0}
    return results


def _stage_reference_set(snapshot_id: str, sdir: Path) -> dict[str, Any]:
    proc_dir = sdir / "processed"
    cat_a = data_loader.load_catalogue_from_path(proc_dir / "catalogue_shop_a.csv")
    cat_b = data_loader.load_catalogue_from_path(proc_dir / "catalogue_shop_b.csv")
    ref_df = reference_set.build_reference_set(cat_a, cat_b)
    ref_path = reference_set.save_reference_set(ref_df, proc_dir / "market_reference_set.csv")
    return {"reference_set_path": str(ref_path), "rows": len(ref_df)}


def _stage_tiers(snapshot_id: str, sdir: Path) -> dict[str, Any]:
    proc_dir = sdir / "processed"
    ref_df = pd.read_csv(proc_dir / "market_reference_set.csv")
    updated = {}
    for shop in ("shop_a", "shop_b"):
        p = proc_dir / f"catalogue_{shop}.csv"
        tiers.populate_catalogue_tiers(p, ref_df)
        updated[shop] = str(p)
    return {"updated": updated}


def _stage_price_model(snapshot_id: str, sdir: Path) -> dict[str, Any]:
    proc_dir = sdir / "processed"
    models_dir = sdir / "models"
    models_dir.mkdir(parents=True, exist_ok=True)
    return price_model.apply_fair_prices(
        snapshot_id=snapshot_id,
        catalogue_paths={
            "shop_a": proc_dir / "catalogue_shop_a.csv",
            "shop_b": proc_dir / "catalogue_shop_b.csv",
        },
        models_dir=models_dir,
    )


def _stage_match_model_retrain(snapshot_id: str, sdir: Path, *, retrain: bool = False) -> dict[str, Any]:
    models_dir = sdir / "models"
    models_dir.mkdir(parents=True, exist_ok=True)
    if retrain:
        proc_dir = sdir / "processed"
        cats = {
            "shop_a": data_loader.load_catalogue_from_path(proc_dir / "catalogue_shop_a.csv"),
            "shop_b": data_loader.load_catalogue_from_path(proc_dir / "catalogue_shop_b.csv"),
        }
        res = match_model.train(
            snapshot_id=snapshot_id,
            cats=cats,
            pairs_out_path=sdir / "interim" / "match_training_pairs.csv",
            models_dir=models_dir,
        )
        return {"retrained": True, "chosen_model": res.get("chosen_model"), "auto_accept_threshold": res.get("auto_accept_threshold")}

    # Default (confirmed): copy active snapshot's Model B artifact + metrics into this snapshot's models/
    active_model = _find_active_match_model_path()
    copied = False
    if active_model is not None:
        dst_joblib = models_dir / f"match_model_{snapshot_id}.joblib"
        shutil.copy2(active_model, dst_joblib)
        src_metrics = active_model.with_name(active_model.stem + "_metrics.json")
        if src_metrics.is_file():
            mdata = refresh_jobs._read_json(src_metrics, default={}) or {}
            mdata["copied_from_snapshot"] = mdata.get("snapshot_id")
            mdata["snapshot_id"] = snapshot_id
            refresh_jobs._atomic_write_json(models_dir / f"match_model_{snapshot_id}_metrics.json", mdata)
        copied = True
    return {"retrained": False, "copied_from_active": copied}


# ---------------------------------------------------------------------------
# Stage 12: harness (24-request zero-violation publish gate, Section 25.9)
# ---------------------------------------------------------------------------
def _stage_harness(snapshot_id: str, sdir: Path) -> dict[str, Any]:
    proc_dir = sdir / "processed"
    violations: list[dict[str, Any]] = []
    checked_files = refresh_jobs.gate_checksums(sdir)

    try:
        cats: dict[ShopId, list[Part]] = {
            "shop_a": data_loader.load_catalogue_from_path(proc_dir / "catalogue_shop_a.csv"),
            "shop_b": data_loader.load_catalogue_from_path(proc_dir / "catalogue_shop_b.csv"),
        }
    except Exception as exc:
        report = {
            "snapshot_id": snapshot_id,
            "passed": False,
            "checked_at": _utc_now(),
            "total_requests": 0,
            "total_solves": 0,
            "violations_count": 1,
            "violations": [{"check": "load_catalogue", "message": str(exc)}],
        }
        refresh_jobs._atomic_write_json(sdir / "reports" / "harness_report.json", report)
        return report

    try:
        entries = evaluation.resolve_benchmark_requests(
            cats,
            styles=("best_performance", "best_value"),
            snap_to_budget_list=True,
            max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME,
        )
    except Exception as exc:
        report = {
            "snapshot_id": snapshot_id,
            "passed": False,
            "checked_at": _utc_now(),
            "total_requests": 0,
            "total_solves": 0,
            "violations_count": 1,
            "violations": [{"check": "resolve_benchmark_requests", "message": str(exc)}],
        }
        refresh_jobs._atomic_write_json(sdir / "reports" / "harness_report.json", report)
        return report

    total_solves = 0
    for entry in entries:
        req: Request = entry["request"]
        rec = recommender.recommend(req, cats, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
        if rec.chosen_shop is None:
            violations.append({"request_id": entry["id"], "shop": "both", "check": "feasible", "message": rec.choice_reason})
            continue
        for shop in ("shop_a", "shop_b"):
            sid: ShopId = shop  # type: ignore[assignment]
            res = rec.results_by_shop[sid]
            total_solves += 1
            if res.build is None or res.status not in ("optimal", "feasible"):
                violations.append({
                    "request_id": entry["id"],
                    "shop": sid,
                    "check": "solver_status",
                    "message": f"status={res.status}, blocking={res.blocking}",
                })
                continue
            build = res.build
            # 1. Single-shop isolation
            bad_shops = {p.shop for p in build.parts.values() if p.shop != sid}
            if bad_shops:
                violations.append({"request_id": entry["id"], "shop": sid, "check": "single_shop", "message": f"mixed shops: {bad_shops}"})
            # 2. Budget
            if build.total_price() > req.budget_lkr:
                violations.append({
                    "request_id": entry["id"],
                    "shop": sid,
                    "check": "budget",
                    "message": f"total {build.total_price()} > budget {req.budget_lkr}",
                })
            # 3. Storage mode
            has_hdd = "hdd" in build.parts
            if (req.storage_mode == "ssd_only" and has_hdd) or (req.storage_mode == "ssd_hdd" and not has_hdd):
                violations.append({
                    "request_id": entry["id"],
                    "shop": sid,
                    "check": "storage_mode",
                    "message": f"storage_mode={req.storage_mode} vs has_hdd={has_hdd}",
                })
            # 4. Zero rule fail/unverified
            rule_results = rules.check_build(build, catalogue=cats[sid])
            bad_rules = [r for r in rule_results if r.status in ("fail", "unverified")]
            if bad_rules:
                violations.append({
                    "request_id": entry["id"],
                    "shop": sid,
                    "check": "rules",
                    "message": "; ".join(f"{r.rule_id}({r.status}): {r.reason}" for r in bad_rules),
                })

    report = {
        "snapshot_id": snapshot_id,
        "passed": len(violations) == 0,
        "checked_at": _utc_now(),
        "checked_files": checked_files,
        "total_requests": len(entries),
        "total_solves": total_solves,
        "violations_count": len(violations),
        "violations": violations[:50],
    }
    refresh_jobs._atomic_write_json(sdir / "reports" / "harness_report.json", report)
    return report


# ---------------------------------------------------------------------------
# Stage 13: diff (Section 25.8)
# ---------------------------------------------------------------------------
def _stage_diff(snapshot_id: str, sdir: Path) -> dict[str, Any]:
    active_id = config.active_snapshot_id()
    if active_id == snapshot_id:
        ptr = refresh_jobs.read_active_pointer()
        base_id = ptr.get("previous") or active_id
    else:
        base_id = active_id

    old_proc = config.active_processed_dir(base_id)
    new_proc = sdir / "processed"
    old_cats: dict[ShopId, list[Part]] = {
        "shop_a": data_loader.load_catalogue_from_path(old_proc / "catalogue_shop_a.csv"),
        "shop_b": data_loader.load_catalogue_from_path(old_proc / "catalogue_shop_b.csv"),
    }
    new_cats: dict[ShopId, list[Part]] = {
        "shop_a": data_loader.load_catalogue_from_path(new_proc / "catalogue_shop_a.csv"),
        "shop_b": data_loader.load_catalogue_from_path(new_proc / "catalogue_shop_b.csv"),
    }

    # 1. Added, removed, and price-changed per shop & slot
    sku_changes: dict[str, Any] = {}
    for shop in ("shop_a", "shop_b"):
        sid: ShopId = shop  # type: ignore[assignment]
        old_map = {(p.slot, prices.normalize_product_name(p.name)): p for p in old_cats[sid]}
        new_map = {(p.slot, prices.normalize_product_name(p.name)): p for p in new_cats[sid]}
        added_keys = sorted(set(new_map) - set(old_map))
        removed_keys = sorted(set(old_map) - set(new_map))
        common_keys = sorted(set(old_map) & set(new_map))

        pct_changes: list[float] = []
        changed_count = 0
        per_slot: dict[str, dict[str, Any]] = {}
        for slot in config.CATALOGUE_SLOT_COLUMNS:
            s_add = sum(1 for k in added_keys if k[0] == slot)
            s_rem = sum(1 for k in removed_keys if k[0] == slot)
            s_comm = [k for k in common_keys if k[0] == slot]
            s_pcts: list[float] = []
            s_chg = 0
            for k in s_comm:
                op, np_lkr = old_map[k].price_lkr, new_map[k].price_lkr
                if op != np_lkr and op > 0:
                    s_chg += 1
                    changed_count += 1
                    dp = (np_lkr - op) / op * 100.0
                    s_pcts.append(dp)
                    pct_changes.append(dp)
            per_slot[slot] = {
                "added": s_add,
                "removed": s_rem,
                "price_changed": s_chg,
                "median_pct_change": round(float(np.median(s_pcts)), 2) if s_pcts else 0.0,
                "max_abs_pct_change": round(float(max(abs(x) for x in s_pcts)), 2) if s_pcts else 0.0,
            }

        sku_changes[sid] = {
            "old_total": len(old_map),
            "new_total": len(new_map),
            "added": len(added_keys),
            "removed": len(removed_keys),
            "price_changed": changed_count,
            "median_pct_change": round(float(np.median(pct_changes)), 2) if pct_changes else 0.0,
            "max_abs_pct_change": round(float(max(abs(x) for x in pct_changes)), 2) if pct_changes else 0.0,
            "by_slot": per_slot,
        }

    # 2. Eligibility changes per slot
    probe_req = Request(uses=("gaming",), resolution="1080p", budget_lkr=config.BUDGET_MAX_LKR, storage_mode="ssd_hdd")
    elig_changes: dict[str, dict[str, Any]] = {}
    for slot in config.CATALOGUE_SLOT_COLUMNS:
        old_elig = sum(1 for s in ("shop_a", "shop_b") for p in old_cats[s] if p.slot == slot and scoring.is_eligible(p, probe_req))  # type: ignore[index]
        new_elig = sum(1 for s in ("shop_a", "shop_b") for p in new_cats[s] if p.slot == slot and scoring.is_eligible(p, probe_req))  # type: ignore[index]
        elig_changes[slot] = {"old_eligible": old_elig, "new_eligible": new_elig, "delta": new_elig - old_elig}

    # 3. CPU/GPU percentile & tier shifts
    tier_shifts: dict[str, dict[str, Any]] = {}
    for m in config.METRICS:
        cat = config.METRICS[m]["category"]
        old_m: dict[str, tuple[float, int]] = {}
        new_m: dict[str, tuple[float, int]] = {}
        for s in ("shop_a", "shop_b"):
            for p in old_cats[s]:  # type: ignore[index]
                if p.slot == cat and m in p.metrics and p.metrics[m].percentile is not None and p.metrics[m].tier is not None:
                    old_m[prices.normalize_product_name(p.name)] = (float(p.metrics[m].percentile), int(p.metrics[m].tier))
            for p in new_cats[s]:  # type: ignore[index]
                if p.slot == cat and m in p.metrics and p.metrics[m].percentile is not None and p.metrics[m].tier is not None:
                    new_m[prices.normalize_product_name(p.name)] = (float(p.metrics[m].percentile), int(p.metrics[m].tier))
        shared = sorted(set(old_m) & set(new_m))
        pct_deltas = [abs(new_m[k][0] - old_m[k][0]) for k in shared]
        t_changed = sum(1 for k in shared if new_m[k][1] != old_m[k][1])
        tier_shifts[m] = {
            "shared_products": len(shared),
            "tier_changed_count": t_changed,
            "median_abs_pct_change": round(float(np.median(pct_deltas)), 2) if pct_deltas else 0.0,
            "max_abs_pct_change": round(float(max(pct_deltas)), 2) if pct_deltas else 0.0,
        }

    # 4. Model A gate & MAPE old vs new
    old_ma = {r["slot"]: r for r in recommender.fair_price_gate_summary(base_id)}
    new_ma_raw = refresh_jobs._read_json(sdir / "models" / f"price_model_{snapshot_id}_metrics.json", default={}) or {}
    new_ma_slots = new_ma_raw.get("slots", {})
    model_a_diff: dict[str, Any] = {}
    for slot in config.CATALOGUE_SLOT_COLUMNS:
        o = old_ma.get(slot, {})
        n_info = new_ma_slots.get(slot, {}) if isinstance(new_ma_slots, dict) else {}
        n_chosen = n_info.get("chosen_model")
        n_cand = n_info.get("candidates", {}).get(n_chosen, {}) if n_chosen else {}
        model_a_diff[slot] = {
            "old_gate_passed": bool(o.get("gate_passed", False)),
            "old_mape": o.get("mape_mean"),
            "new_gate_passed": bool(n_info.get("gate", {}).get("passed", False)) if isinstance(n_info, dict) else False,
            "new_mape": n_cand.get("mape_mean"),
        }

    # 5. Build changes for the 12 REFRESH_BENCHMARK_REQUESTS (budgets fixed at old snapshot's 1.5x & 3x min)
    bench_entries = evaluation.resolve_benchmark_requests(
        old_cats,
        styles=("best_performance",),
        snap_to_budget_list=True,
        max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME,
    )
    build_diffs: list[dict[str, Any]] = []
    for entry in bench_entries:
        req: Request = entry["request"]
        old_rec = recommender.recommend(req, old_cats, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
        new_rec = recommender.recommend(req, new_cats, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
        old_b = old_rec.results_by_shop[old_rec.chosen_shop].build if old_rec.chosen_shop else None
        new_b = new_rec.results_by_shop[new_rec.chosen_shop].build if new_rec.chosen_shop else None
        old_s = old_rec.results_by_shop[old_rec.chosen_shop].suitability if old_rec.chosen_shop else None
        new_s = new_rec.results_by_shop[new_rec.chosen_shop].suitability if new_rec.chosen_shop else None

        changed_parts: list[dict[str, Any]] = []
        if old_b is not None and new_b is not None:
            for sl in sorted(set(old_b.parts) | set(new_b.parts)):
                op = old_b.parts.get(sl)
                np_part = new_b.parts.get(sl)
                oname = op.name if op else None
                nname = np_part.name if np_part else None
                if oname != nname:
                    changed_parts.append({"slot": sl, "old_part": oname, "new_part": nname})

        build_diffs.append({
            "scenario_id": entry["scenario_id"],
            "use": entry["use"],
            "resolution": entry["resolution"],
            "budget_lkr": entry["budget_lkr"],
            "old_shop": old_rec.chosen_shop,
            "new_shop": new_rec.chosen_shop,
            "old_total_lkr": old_b.total_price() if old_b else None,
            "new_total_lkr": new_b.total_price() if new_b else None,
            "total_delta_lkr": (new_b.total_price() - old_b.total_price()) if (old_b and new_b) else None,
            "old_suitability": old_s,
            "new_suitability": new_s,
            "suitability_delta": round(new_s - old_s, 6) if (old_s is not None and new_s is not None) else None,
            "changed_parts": changed_parts,
            "changed_count": len(changed_parts),
        })

    diff_report = {
        "snapshot_id": snapshot_id,
        "compared_against": base_id,
        "generated_at": _utc_now(),
        "sku_changes": sku_changes,
        "eligibility_changes": elig_changes,
        "tier_shifts": tier_shifts,
        "model_a_diff": model_a_diff,
        "benchmark_build_diffs": build_diffs,
    }
    refresh_jobs._atomic_write_json(sdir / "reports" / "diff_report.json", diff_report)
    return diff_report


# ---------------------------------------------------------------------------
# Public runner: run_stage & run_stages (idempotent, Section 25.4 & 28.4)
# ---------------------------------------------------------------------------
def run_stage(
    snapshot_id: str,
    stage: str,
    *,
    shop_a_source: Optional[Path] = None,
    shop_b_source: Optional[Path] = None,
    manual_dir: Optional[Path] = None,
    retrain_match_model: bool = False,
) -> dict[str, Any]:
    """Execute a single idempotent pipeline stage and record its result in ``status.json``."""
    sid = refresh_jobs.validate_snapshot_id(snapshot_id)
    if stage not in refresh_jobs.PIPELINE_STAGES:
        raise ValueError(f"Unknown pipeline stage {stage!r}; expected one of {refresh_jobs.PIPELINE_STAGES}")
    sdir = refresh_jobs.snapshot_dir(sid)
    for sub in ("raw", "interim", "processed", "models", "reports"):
        (sdir / sub).mkdir(parents=True, exist_ok=True)

    _update_status(sdir, stage=stage, stage_state="running", overall_state="running")
    try:
        if stage == "upload":
            res = _stage_upload(sid, sdir, shop_a_source=shop_a_source, shop_b_source=shop_b_source)
        elif stage == "validate":
            res = _stage_validate(sid, sdir)
        elif stage == "clean":
            res = _stage_clean(sid, sdir)
        elif stage == "link":
            res = _stage_link(sid, sdir, manual_dir=manual_dir)
        elif stage == "review":
            res = _stage_review(sid, sdir, manual_dir=manual_dir)
        elif stage == "build_catalogues":
            res = _stage_build_catalogues(sid, sdir, manual_dir=manual_dir)
        elif stage == "ml3_apply":
            res = _stage_ml3_apply(sid, sdir)
        elif stage == "reference_set":
            res = _stage_reference_set(sid, sdir)
        elif stage == "tiers":
            res = _stage_tiers(sid, sdir)
        elif stage == "price_model":
            res = _stage_price_model(sid, sdir)
        elif stage == "match_model_retrain":
            res = _stage_match_model_retrain(sid, sdir, retrain=retrain_match_model)
        elif stage == "harness":
            res = _stage_harness(sid, sdir)
        elif stage == "diff":
            res = _stage_diff(sid, sdir)
        else:
            raise ValueError(f"Unhandled stage {stage!r}")
    except StageBlockedError as exc:
        _update_status(sdir, stage=stage, stage_state="blocked", stage_message=str(exc), overall_state="validation_failed", error=str(exc))
        raise
    except Exception as exc:
        _update_status(sdir, stage=stage, stage_state="failed", stage_message=str(exc), overall_state="failed", error=f"{exc}\n{traceback.format_exc()}")
        raise

    if stage == "link":
        next_overall = "waiting_review"
    elif stage == "diff" and refresh_jobs.gate_is_current(sdir):
        next_overall = "ready_to_publish"
    else:
        next_overall = "staged"
    _update_status(sdir, stage=stage, stage_state="done", stage_message="Completed.", overall_state=next_overall)
    return res


def run_stages(
    snapshot_id: str,
    stages: Sequence[str],
    *,
    shop_a_source: Optional[Path] = None,
    shop_b_source: Optional[Path] = None,
    manual_dir: Optional[Path] = None,
    retrain_match_model: bool = False,
    job_id: Optional[str] = None,
) -> dict[str, Any]:
    """Run an ordered sequence of stages, stopping on error and always releasing the job lock."""
    results: dict[str, Any] = {}
    try:
        for st in stages:
            results[st] = run_stage(
                snapshot_id,
                st,
                shop_a_source=shop_a_source if st == "upload" else None,
                shop_b_source=shop_b_source if st == "upload" else None,
                manual_dir=manual_dir,
                retrain_match_model=retrain_match_model,
            )
    finally:
        if job_id is not None:
            refresh_jobs.release_job_lock(job_id)
    return results


def _main() -> None:
    parser = argparse.ArgumentParser(description="SmartBuildLK Admin Data Refresh pipeline (Section 25).")
    parser.add_argument("--migrate-initial", action="store_true", help="Migrate current data/processed into data/snapshots/2026-11-14_1/.")
    parser.add_argument("--snapshot", default=config.DEFAULT_SNAPSHOT_ID, help="Snapshot ID.")
    parser.add_argument("--stage", default=None, help="Run a single stage.")
    parser.add_argument("--stages", default=None, help="Comma-separated list of stages to run.")
    parser.add_argument("--all", action="store_true", help="Run all 13 pipeline stages.")
    parser.add_argument("--shop-a", default=None, help="Optional source path for Shop A .xlsx (upload stage).")
    parser.add_argument("--shop-b", default=None, help="Optional source path for Shop B .xlsx (upload stage).")
    parser.add_argument("--retrain-match-model", action="store_true", help="Retrain Model B in Stage 11.")
    parser.add_argument("--job-id", default=None, help="Job ID holding .refresh.lock (internal).")
    args = parser.parse_args()

    if args.migrate_initial:
        summary = migrate_initial_snapshot(args.snapshot)
        print(json.dumps(summary, indent=2))
        return

    if args.all:
        stage_list = list(refresh_jobs.PIPELINE_STAGES)
    elif args.stages:
        stage_list = [s.strip() for s in args.stages.split(",") if s.strip()]
    elif args.stage:
        stage_list = [args.stage.strip()]
    else:
        parser.print_help()
        return

    res = run_stages(
        args.snapshot,
        stage_list,
        shop_a_source=Path(args.shop_a) if args.shop_a else None,
        shop_b_source=Path(args.shop_b) if args.shop_b else None,
        retrain_match_model=bool(args.retrain_match_model),
        job_id=args.job_id,
    )
    print(json.dumps({"snapshot_id": args.snapshot, "completed_stages": list(res.keys())}, indent=2))


if __name__ == "__main__":
    _main()
