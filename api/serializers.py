"""Pure JSON & web-URL serialisation helpers for the FastAPI bridge (zero business rules)."""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Mapping, Optional

import pandas as pd

from src import config, explain, export, manual_builder, media
from src.models import Build, Metric, Part, Recommendation, RuleResult, ShopId, SolveResult

TIER_LABELS: dict[int, str] = {0: "Entry", 1: "Mid", 2: "High"}

SLOT_LABELS: dict[str, str] = {
    "cpu": "CPU (Processor)",
    "cooler": "Air CPU Cooler",
    "motherboard": "Motherboard",
    "ram": "Memory (RAM)",
    "ssd": "Primary SSD",
    "hdd": "Bulk HDD",
    "gpu": "Graphics Card (GPU)",
    "psu": "Power Supply (PSU)",
    "case": "PC Case",
}


def to_web_image_url(resolved_path_or_url: str) -> str:
    """Convert a resolved local asset path under ``assets/images/`` to ``/assets/images/...``."""
    s = str(resolved_path_or_url).strip()
    if s.lower().startswith(("http://", "https://")):
        return s
    p = Path(s)
    try:
        rel = p.resolve().relative_to(config.IMAGES_DIR.resolve())
        return "/assets/images/" + rel.as_posix()
    except ValueError:
        return s


def _json_safe_value(val: Any) -> Any:
    if isinstance(val, tuple):
        return [_json_safe_value(x) for x in val]
    if isinstance(val, list):
        return [_json_safe_value(x) for x in val]
    if isinstance(val, float) and (math.isnan(val) or math.isinf(val)):
        return None
    return val


def dataframe_to_records(df: pd.DataFrame) -> list[dict[str, Any]]:
    """Convert a DataFrame to JSON-safe dicts with ``NaN``/``pd.NA`` normalised to ``None``."""
    records: list[dict[str, Any]] = []
    for row in df.to_dict(orient="records"):
        clean: dict[str, Any] = {}
        for k, v in row.items():
            if pd.isna(v):
                clean[str(k)] = None
            elif hasattr(v, "item"):
                clean[str(k)] = v.item()
            else:
                clean[str(k)] = _json_safe_value(v)
        records.append(clean)
    return records


def serialize_metric(m: Metric) -> dict[str, Any]:
    return {
        "benchmark_key": m.benchmark_key,
        "score": m.score,
        "type": m.type,
        "percentile": m.percentile,
        "tier": m.tier,
        "tier_label": TIER_LABELS.get(m.tier, "n/a") if m.tier is not None else "n/a",
        "est_low": m.est_low,
        "est_high": m.est_high,
        "est_model": m.est_model,
    }


def serialize_part(
    part: Part,
    manifest: Mapping[str, str],
    *,
    budget_lkr: Optional[int] = None,
    data_source: Optional[str] = None,
) -> dict[str, Any]:
    raw_img, is_custom = media.resolve_part_image(part.slot, part.name, manifest)
    budget_share = (
        round(100.0 * int(part.price_lkr) / max(1, int(budget_lkr)), 1)
        if budget_lkr is not None
        else None
    )
    fp = part.fair_price
    return {
        "part_id": part.part_id,
        "slot": part.slot,
        "slot_label": SLOT_LABELS.get(part.slot, part.slot),
        "shop": part.shop,
        "shop_display": config.shop_display_name(part.shop, data_source),
        "name": part.name,
        "brand": part.brand,
        "price_lkr": int(part.price_lkr),
        "price_date": part.price_date,
        "budget_share_pct": budget_share,
        "specs": {k: _json_safe_value(v) for k, v in part.specs.items()},
        "metrics": {k: serialize_metric(v) for k, v in part.metrics.items()},
        "image_url": to_web_image_url(raw_img),
        "is_custom_image": is_custom,
        "fair_price_lkr": int(fp.fair_price_lkr) if fp is not None else None,
        "fair_price_low_lkr": int(fp.low_lkr) if fp is not None else None,
        "fair_price_high_lkr": int(fp.high_lkr) if fp is not None else None,
        "price_gap_pct": float(fp.gap_pct) if fp is not None else None,
        "price_label": fp.label if fp is not None else None,
    }


def serialize_rule(rr: RuleResult) -> dict[str, str]:
    return {
        "rule_id": rr.rule_id,
        "status": rr.status,
        "reason": rr.reason,
    }


def serialize_build(
    build: Build,
    manifest: Mapping[str, str],
    *,
    budget_lkr: Optional[int] = None,
    data_source: Optional[str] = None,
) -> dict[str, Any]:
    ordered_parts = [
        serialize_part(build.parts[s], manifest, budget_lkr=budget_lkr, data_source=data_source)
        for s in export.SLOT_DISPLAY_ORDER
        if s in build.parts and (s != "hdd" or build.storage_mode == "ssd_hdd")
    ]
    total_lkr = int(build.total_price())
    storage_lbl = (
        "HDD only (Manual Build)"
        if ("ssd" not in build.parts and "hdd" in build.parts)
        else config.STORAGE_MODE_LABELS[build.storage_mode]
    )
    return {
        "shop": build.shop,
        "shop_display": config.shop_display_name(build.shop, data_source),
        "storage_mode": build.storage_mode,
        "storage_mode_label": storage_lbl,
        "total_price_lkr": total_lkr,
        "money_left_lkr": (int(budget_lkr) - total_lkr) if budget_lkr is not None else None,
        "locked_slots": sorted(build.locked),
        "parts": ordered_parts,
        "parts_by_slot": {p["slot"]: p for p in ordered_parts},
    }


def serialize_solve_result(
    res: SolveResult,
    manifest: Mapping[str, str],
    *,
    budget_lkr: Optional[int] = None,
    data_source: Optional[str] = None,
) -> dict[str, Any]:
    return {
        "status": res.status,
        "suitability": res.suitability,
        "suitability_pct": round(100.0 * res.suitability, 1) if res.suitability is not None else None,
        "blocking": list(res.blocking),
        "dropped_preferences": list(res.dropped_preferences),
        "changes": list(res.changes),
        "build": (
            serialize_build(res.build, manifest, budget_lkr=budget_lkr, data_source=data_source)
            if res.build is not None
            else None
        ),
    }


def serialize_recommendation(
    rec: Recommendation,
    manifest: Mapping[str, str],
    *,
    fallback_offer: Optional[SolveResult] = None,
    data_source: Optional[str] = None,
) -> dict[str, Any]:
    req = rec.request
    shops_payload: dict[str, Any] = {}
    for shop_id in ("shop_a", "shop_b"):
        s_id: ShopId = shop_id  # type: ignore[assignment]
        sr = rec.results_by_shop.get(s_id)
        if sr is None:
            continue
        rule_list = rec.rules_by_shop.get(s_id, ())
        rule_map = {r.rule_id: r for r in rule_list}
        psu_load = rec.psu_load_by_shop.get(s_id)
        bal = rec.balance_by_shop.get(s_id)

        pb_note = tb_note = cb_note = ""
        if sr.build is not None:
            pb_note = explain.platform_balance_note(sr.build, req, r11_result=rule_map.get("R11"))
            tb_note = explain.thermal_balance_note(
                sr.build, req, r7_result=rule_map.get("R7"), r12_result=rule_map.get("R12"),
            )
            cb_note = explain.chassis_balance_note(sr.build, req, r13_result=rule_map.get("R13"))

        shops_payload[s_id] = {
            **serialize_solve_result(sr, manifest, budget_lkr=req.budget_lkr, data_source=data_source),
            "shop": s_id,
            "shop_display": config.shop_display_name(s_id, data_source),
            "price_date": rec.price_dates.get(s_id, "unknown date"),
            "rules": [serialize_rule(r) for r in rule_list],
            "peak_w": rec.peak_w_by_shop.get(s_id),
            "psu_load": (
                {"load_pct": psu_load[0], "band": psu_load[1]}
                if psu_load is not None
                else None
            ),
            "recommended_psu_w": rec.recommended_psu_w_by_shop.get(s_id),
            "balance": (
                {"label": bal[0], "gap_pct_pts": bal[1]}
                if bal is not None
                else None
            ),
            "platform_balance_note": pb_note,
            "thermal_balance_note": tb_note,
            "chassis_balance_note": cb_note,
            "mandatory_footer": export.mandatory_footer(rec, s_id),
        }

    return {
        "request": {
            "uses": list(req.uses),
            "resolution": req.resolution,
            "budget_lkr": int(req.budget_lkr),
            "cpu_brand": req.cpu_brand,
            "gpu_brand": req.gpu_brand,
            "storage_mode": req.storage_mode,
            "ssd_size_gb": req.ssd_size_gb,
            "hdd_size_gb": req.hdd_size_gb,
            "style": req.style,
        },
        "chosen_shop": rec.chosen_shop,
        "chosen_shop_display": (
            config.shop_display_name(rec.chosen_shop, data_source)
            if rec.chosen_shop is not None
            else None
        ),
        "choice_reason": rec.choice_reason,
        "results_by_shop": shops_payload,
        "explanations": explain.explain(rec),
        "price_dates": dict(rec.price_dates),
        "mandatory_footer": export.mandatory_footer(rec),
        "attributions": export.dataset_attributions(),
        "fallback_offer": (
            serialize_solve_result(fallback_offer, manifest, budget_lkr=req.budget_lkr, data_source=data_source)
            if fallback_offer is not None
            else None
        ),
    }


def serialize_unified_option(
    opt: manual_builder.UnifiedPartOption,
    manifest: Mapping[str, str],
    *,
    data_source: Optional[str] = None,
) -> dict[str, Any]:
    raw_img, is_custom = media.resolve_part_image(opt.slot, opt.name, manifest)
    if opt.availability == "both":
        avail_lbl = "Both Shops"
    elif opt.availability == "shop_a":
        avail_lbl = f"{config.shop_display_name('shop_a', data_source)} only"
    else:
        avail_lbl = f"{config.shop_display_name('shop_b', data_source)} only"

    rep = opt.representative_part()
    # Pick cheapest shop entry (tie -> shop_a) as summary fair-price reference
    cheapest_part = min(
        opt.parts_by_shop.items(),
        key=lambda kv: (int(kv[1].price_lkr), 0 if kv[0] == "shop_a" else 1),
    )[1]
    cfp = cheapest_part.fair_price
    return {
        "key": opt.key,
        "slot": opt.slot,
        "slot_label": SLOT_LABELS.get(opt.slot, opt.slot),
        "name": opt.name,
        "brand": opt.brand,
        "spec_summary": opt.spec_summary,
        "availability": opt.availability,
        "availability_label": avail_lbl,
        "price_min_lkr": int(opt.price_min_lkr),
        "price_max_lkr": int(opt.price_max_lkr),
        "display_label": opt.display_label,
        "image_url": to_web_image_url(raw_img),
        "is_custom_image": is_custom,
        "specs": {k: _json_safe_value(v) for k, v in rep.specs.items()},
        "fair_price_lkr": int(cfp.fair_price_lkr) if cfp is not None else None,
        "fair_price_low_lkr": int(cfp.low_lkr) if cfp is not None else None,
        "fair_price_high_lkr": int(cfp.high_lkr) if cfp is not None else None,
        "price_gap_pct": float(cfp.gap_pct) if cfp is not None else None,
        "price_label": cfp.label if cfp is not None else None,
        "parts_by_shop": {
            s: {
                "part_id": p.part_id,
                "price_lkr": int(p.price_lkr),
                "shop_display": config.shop_display_name(s, data_source),
                "fair_price_lkr": int(p.fair_price.fair_price_lkr) if p.fair_price is not None else None,
                "fair_price_low_lkr": int(p.fair_price.low_lkr) if p.fair_price is not None else None,
                "fair_price_high_lkr": int(p.fair_price.high_lkr) if p.fair_price is not None else None,
                "price_gap_pct": float(p.fair_price.gap_pct) if p.fair_price is not None else None,
                "price_label": p.fair_price.label if p.fair_price is not None else None,
            }
            for s, p in opt.parts_by_shop.items()
        },
    }


def serialize_partial_summary(summary: manual_builder.PartialBuildSummary) -> dict[str, int]:
    return {
        "parts_chosen_count": summary.parts_chosen_count,
        "estimated_total_min_lkr": summary.estimated_total_min_lkr,
        "estimated_total_max_lkr": summary.estimated_total_max_lkr,
        "estimated_power_w": summary.estimated_power_w,
        "suggested_psu_w": summary.suggested_psu_w,
    }


def serialize_manual_comparison(
    comp: manual_builder.ManualComparisonResult,
    manifest: Mapping[str, str],
    *,
    data_source: Optional[str] = None,
) -> dict[str, Any]:
    by_shop_out: dict[str, Any] = {}
    for shop_id in ("shop_a", "shop_b"):
        s_id: ShopId = shop_id  # type: ignore[assignment]
        sc = comp.by_shop[s_id]
        shop_disp = config.shop_display_name(s_id, data_source)

        resolutions_out: list[dict[str, Any]] = []
        for slot in manual_builder.MANUAL_SLOT_ORDER:
            sr = sc.slot_resolutions.get(slot)
            if sr is None:
                continue
            resolutions_out.append({
                "slot": sr.slot,
                "slot_label": SLOT_LABELS.get(sr.slot, sr.slot),
                "requested_key": sr.requested_key,
                "requested_name": sr.requested_name,
                "status": sr.status,
                "reason": sr.reason,
                "selected_part": (
                    serialize_part(sr.selected_part, manifest, data_source=data_source)
                    if sr.selected_part is not None
                    else None
                ),
                "auto_substitute": (
                    serialize_part(sr.auto_substitute, manifest, data_source=data_source)
                    if sr.auto_substitute is not None
                    else None
                ),
                "alternatives": [
                    serialize_part(alt, manifest, data_source=data_source)
                    for alt in sr.alternatives
                ],
            })

        by_shop_out[s_id] = {
            "shop": s_id,
            "shop_display": shop_disp,
            "is_complete": sc.build is not None,
            "exact_count": sc.exact_count,
            "substituted_count": sc.substituted_count,
            "missing_count": sc.missing_count,
            "total_price_lkr": int(sc.total_price_lkr),
            "price_date": sc.price_date,
            "slot_resolutions": resolutions_out,
            "rules": [serialize_rule(r) for r in sc.rules],
            "peak_w": sc.peak_w,
            "psu_load": (
                {"load_pct": sc.psu_load[0], "band": sc.psu_load[1]}
                if sc.psu_load is not None
                else None
            ),
            "recommended_psu_w": sc.recommended_psu_w,
            "suitability": sc.suitability,
            "suitability_pct": round(100.0 * sc.suitability, 1) if sc.suitability is not None else None,
            "balance": (
                {"label": sc.balance[0], "gap_pct_pts": sc.balance[1]}
                if sc.balance is not None
                else None
            ),
            "notes": list(sc.notes),
            "mandatory_footer": f"Prices as of {sc.price_date}, from {shop_disp}. Availability is not checked.",
        }

    return {
        "selections": dict(comp.selections),
        "use_case": comp.use_case,
        "resolution": comp.resolution,
        "cheaper_shop": comp.cheaper_shop,
        "cheaper_shop_display": (
            config.shop_display_name(comp.cheaper_shop, data_source)
            if comp.cheaper_shop is not None
            else None
        ),
        "savings_lkr": int(comp.savings_lkr),
        "summary_reason": comp.summary_reason,
        "by_shop": by_shop_out,
        "attributions": export.dataset_attributions(),
    }
