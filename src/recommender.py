"""Two-shop recommendation, budget list, what-if, auto-fix, and SSD-only fallback
(Sections 11.4-11.7, 12, 18, 22.3, 22.6).

Pure recommendation logic — no I/O, no UI. Never mixes parts across shops.
Public API (Section 22.3):
    recommend(req: Request, cats: dict[ShopId, list[Part]]) -> Recommendation
    budget_list(req: Request, cats: dict[ShopId, list[Part]]) -> list[int]
    what_if(req: Request, cats: dict[ShopId, list[Part]]) -> Recommendation
    fix_build(build: Build, edited: dict[str, Part], req: Request, catalogue: list[Part]) -> SolveResult
    ssd_only_fallback(req: Request, cats: dict[ShopId, list[Part]]) -> Optional[SolveResult]
"""
from __future__ import annotations

import json
import math
from typing import Any, Literal, Optional

from src import config, optimizer, power, rules, scoring
from src.models import Build, Part, Recommendation, Request, RuleResult, ShopId, SolveResult


def _shop_name(shop: ShopId) -> str:
    return config.shop_display_name(shop)


def _balance_for_build(req: Request, build: Build) -> Optional[tuple[Literal["balanced", "gpu_limits", "cpu_limits"], int]]:
    """Compute balance indicator for Gaming / Video Editing builds with a GPU (Section 8.4)."""
    if "gpu" not in build.parts:
        return None
    if "gaming" in req.uses:
        cpu_m, gpu_m = "cpu_gaming", "gpu_gaming"
    elif "video_editing" in req.uses:
        cpu_m, gpu_m = "cpu_mt", "gpu_compute"
    else:
        return None

    cpu_metric = build.parts["cpu"].metrics.get(cpu_m)
    gpu_metric = build.parts["gpu"].metrics.get(gpu_m)
    if cpu_metric is None or gpu_metric is None:
        return None
    if cpu_metric.percentile is None or gpu_metric.percentile is None:
        return None
    return scoring.balance_indicator(cpu_metric.percentile, gpu_metric.percentile)


def choose_shop(
    results: dict[ShopId, SolveResult],
    tolerance: float = config.TWO_SHOP_TOLERANCE,
) -> tuple[Optional[ShopId], str]:
    """Apply the exact Section 12 / 22.6 two-shop selection rule."""
    res_a = results.get("shop_a")
    res_b = results.get("shop_b")
    ok_a = res_a is not None and res_a.build is not None and res_a.suitability is not None
    ok_b = res_b is not None and res_b.build is not None and res_b.suitability is not None
    name_a, name_b = _shop_name("shop_a"), _shop_name("shop_b")

    if not ok_a and not ok_b:
        reasons_a = "; ".join(res_a.blocking) if (res_a and res_a.blocking) else "no catalogue"
        reasons_b = "; ".join(res_b.blocking) if (res_b and res_b.blocking) else "no catalogue"
        return None, f"Neither shop could form a valid build. {name_a}: {reasons_a}. {name_b}: {reasons_b}."

    if ok_a and not ok_b:
        assert res_a is not None and res_a.build is not None and res_a.suitability is not None
        why_b = "; ".join(res_b.blocking) if (res_b and res_b.blocking) else "no catalogue"
        return (
            "shop_a",
            f"Only {name_a} could form a valid build (LKR {res_a.build.total_price():,}, "
            f"suitability {res_a.suitability:.3f}). {name_b} could not: {why_b}.",
        )

    if ok_b and not ok_a:
        assert res_b is not None and res_b.build is not None and res_b.suitability is not None
        why_a = "; ".join(res_a.blocking) if (res_a and res_a.blocking) else "no catalogue"
        return (
            "shop_b",
            f"Only {name_b} could form a valid build (LKR {res_b.build.total_price():,}, "
            f"suitability {res_b.suitability:.3f}). {name_a} could not: {why_a}.",
        )

    assert res_a is not None and res_a.build is not None and res_a.suitability is not None
    assert res_b is not None and res_b.build is not None and res_b.suitability is not None

    s_a, s_b = float(res_a.suitability), float(res_b.suitability)
    p_a, p_b = res_a.build.total_price(), res_b.build.total_price()
    max_s = max(s_a, s_b)
    rel_diff = abs(s_a - s_b) / max_s if max_s > 0 else 0.0
    tol_pct = tolerance * 100.0

    if rel_diff <= tolerance:
        if p_a < p_b:
            return (
                "shop_a",
                f"{name_a} is LKR {p_b - p_a:,} cheaper (LKR {p_a:,} vs LKR {p_b:,}) with suitability within "
                f"the {tol_pct:.1f}% tolerance ({s_a:.3f} vs {s_b:.3f}, difference {rel_diff * 100:.2f}%).",
            )
        if p_b < p_a:
            return (
                "shop_b",
                f"{name_b} is LKR {p_a - p_b:,} cheaper (LKR {p_b:,} vs LKR {p_a:,}) with suitability within "
                f"the {tol_pct:.1f}% tolerance ({s_b:.3f} vs {s_a:.3f}, difference {rel_diff * 100:.2f}%).",
            )
        if s_a > s_b:
            return (
                "shop_a",
                f"Both shops cost LKR {p_a:,}; {name_a} has higher suitability ({s_a:.3f} vs {s_b:.3f}).",
            )
        if s_b > s_a:
            return (
                "shop_b",
                f"Both shops cost LKR {p_a:,}; {name_b} has higher suitability ({s_b:.3f} vs {s_a:.3f}).",
            )
        return (
            "shop_a",
            f"Both shops tie on price (LKR {p_a:,}) and suitability ({s_a:.3f}); {name_a} chosen by tie-break rule.",
        )

    if s_a >= s_b:
        return (
            "shop_a",
            f"{name_a} has higher suitability ({s_a:.3f} vs {s_b:.3f}, difference {rel_diff * 100:.2f}% > "
            f"{tol_pct:.1f}% tolerance; totals: {name_a} LKR {p_a:,}, {name_b} LKR {p_b:,}).",
        )
    return (
        "shop_b",
        f"{name_b} has higher suitability ({s_b:.3f} vs {s_a:.3f}, difference {rel_diff * 100:.2f}% > "
        f"{tol_pct:.1f}% tolerance; totals: {name_b} LKR {p_b:,}, {name_a} LKR {p_a:,}).",
    )


def recommend(
    req: Request,
    cats: dict[ShopId, list[Part]],
    *,
    tolerance: float = config.TWO_SHOP_TOLERANCE,
    max_deterministic_time: float = config.SOLVE_MAX_DETERMINISTIC_TIME,
) -> Recommendation:
    """Solve independently for Shop A and Shop B, apply the two-shop rule, and populate Recommendation."""
    results_by_shop: dict[ShopId, SolveResult] = {}
    rules_by_shop: dict[ShopId, tuple[RuleResult, ...]] = {}
    peak_w_by_shop: dict[ShopId, int] = {}
    psu_load_by_shop: dict[ShopId, tuple[float, Literal["green", "amber", "red", "fail"]]] = {}
    recommended_psu_w_by_shop: dict[ShopId, int] = {}
    balance_by_shop: dict[ShopId, tuple[Literal["balanced", "gpu_limits", "cpu_limits"], int]] = {}
    price_dates: dict[ShopId, str] = {}

    for shop in ("shop_a", "shop_b"):
        shop_id: ShopId = shop  # type: ignore[assignment]
        shop_cat = [p for p in cats.get(shop_id, []) if not p.reference_only and p.shop == shop_id]
        if shop_cat:
            price_dates[shop_id] = shop_cat[0].price_date

        res = optimizer.solve(req, shop_cat, max_deterministic_time=max_deterministic_time)
        results_by_shop[shop_id] = res

        if res.build is not None:
            build = res.build
            rules_by_shop[shop_id] = tuple(rules.check_build(build, catalogue=shop_cat))
            peak_w_by_shop[shop_id] = power.estimate_peak_w(build)
            psu_load_by_shop[shop_id] = power.psu_load(build)
            recommended_psu_w_by_shop[shop_id] = power.recommended_psu_w(build)
            bal = _balance_for_build(req, build)
            if bal is not None:
                balance_by_shop[shop_id] = bal
            if shop_id not in price_dates:
                first_part = next(iter(build.parts.values()))
                price_dates[shop_id] = first_part.price_date

    chosen_shop, choice_reason = choose_shop(results_by_shop, tolerance=tolerance)
    return Recommendation(
        request=req,
        results_by_shop=results_by_shop,
        chosen_shop=chosen_shop,
        choice_reason=choice_reason,
        rules_by_shop=rules_by_shop,
        peak_w_by_shop=peak_w_by_shop,
        psu_load_by_shop=psu_load_by_shop,
        recommended_psu_w_by_shop=recommended_psu_w_by_shop,
        balance_by_shop=balance_by_shop,
        price_dates=price_dates,
    )


def _step_for_budget(amount_lkr: int) -> int:
    for limit, step in config.BUDGET_STEPS:
        if amount_lkr < limit:
            return int(step)
    return int(config.BUDGET_STEPS[-1][1])


def budget_list(
    req: Request,
    cats: dict[ShopId, list[Part]],
    *,
    max_deterministic_time: float = config.SOLVE_MAX_DETERMINISTIC_TIME,
) -> list[int]:
    """Generate selectable LKR budgets starting from the cheapest valid build (Section 11.7 & 22.6)."""
    mins: list[int] = []
    for shop in ("shop_a", "shop_b"):
        shop_id: ShopId = shop  # type: ignore[assignment]
        shop_cat = [p for p in cats.get(shop_id, []) if not p.reference_only and p.shop == shop_id]
        if not shop_cat:
            continue
        p = optimizer.min_feasible_price(req, shop_cat, max_deterministic_time=max_deterministic_time)
        if p is not None:
            mins.append(p)

    if not mins:
        return []

    raw_min = min(mins)
    round_unit = config.BUDGET_START_ROUNDING_LKR
    start = int(math.ceil(raw_min / round_unit) * round_unit)
    if start > config.BUDGET_MAX_LKR:
        return []

    budgets = [start]
    cur = start
    while cur < config.BUDGET_MAX_LKR:
        step = _step_for_budget(cur)
        nxt = min(cur + step, config.BUDGET_MAX_LKR)
        if nxt == cur:
            break
        budgets.append(nxt)
        cur = nxt
    return budgets


def storage_mode_minimums(
    req: Request,
    cats: dict[ShopId, list[Part]],
    *,
    max_deterministic_time: float = config.SOLVE_MAX_DETERMINISTIC_TIME,
) -> dict[Literal["ssd_only", "ssd_hdd"], Optional[int]]:
    """Return the lowest feasible LKR price across shops for both storage modes (Section 11.7)."""
    out: dict[Literal["ssd_only", "ssd_hdd"], Optional[int]] = {"ssd_only": None, "ssd_hdd": None}
    for mode in ("ssd_only", "ssd_hdd"):
        m: Literal["ssd_only", "ssd_hdd"] = mode  # type: ignore[assignment]
        probe = Request(
            uses=req.uses,
            resolution=req.resolution,
            budget_lkr=config.BUDGET_MAX_LKR,
            cpu_brand=req.cpu_brand,
            gpu_brand=req.gpu_brand,
            storage_mode=m,
            ssd_size_gb=req.ssd_size_gb,
            hdd_size_gb=req.hdd_size_gb if m == "ssd_hdd" else None,
            style=req.style,
        )
        vals = []
        for shop in ("shop_a", "shop_b"):
            shop_id: ShopId = shop  # type: ignore[assignment]
            shop_cat = [p for p in cats.get(shop_id, []) if not p.reference_only and p.shop == shop_id]
            if shop_cat:
                v = optimizer.min_feasible_price(probe, shop_cat, max_deterministic_time=max_deterministic_time)
                if v is not None:
                    vals.append(v)
        out[m] = min(vals) if vals else None
    return out


def what_if(
    req: Request,
    cats: dict[ShopId, list[Part]],
    *,
    tolerance: float = config.TWO_SHOP_TOLERANCE,
    max_deterministic_time: float = config.SOLVE_MAX_DETERMINISTIC_TIME,
) -> Recommendation:
    """Solve at the next budget step strictly above ``req.budget_lkr`` (Section 11.7 & 22.3)."""
    budgets = budget_list(req, cats, max_deterministic_time=max_deterministic_time)
    next_budget = next((b for b in budgets if b > req.budget_lkr), None)
    if next_budget is None:
        step = _step_for_budget(req.budget_lkr)
        next_budget = min(req.budget_lkr + step, max(req.budget_lkr, config.BUDGET_MAX_LKR))

    next_req = Request(
        uses=req.uses,
        resolution=req.resolution,
        budget_lkr=next_budget,
        cpu_brand=req.cpu_brand,
        gpu_brand=req.gpu_brand,
        storage_mode=req.storage_mode,
        ssd_size_gb=req.ssd_size_gb,
        hdd_size_gb=req.hdd_size_gb,
        style=req.style,
    )
    return recommend(next_req, cats, tolerance=tolerance, max_deterministic_time=max_deterministic_time)


def fix_build(
    build: Build,
    edited: dict[str, Part],
    req: Request,
    catalogue: list[Part],
    *,
    max_deterministic_time: float = config.SOLVE_MAX_DETERMINISTIC_TIME,
) -> SolveResult:
    """Auto-fix a build after manual edits inside the same shop and storage mode (Section 11.5 & 22.3)."""
    for slot, part in edited.items():
        if part.shop != build.shop:
            raise ValueError(
                f"Auto-fix cannot mix shops: build is from {build.shop}, edited '{slot}' is from {part.shop}."
            )

    shop_cat = [p for p in catalogue if not p.reference_only and p.shop == build.shop]
    # Preserve the build's storage mode strictly (Section 11.4 / 11.5 / 22.6)
    fix_req = Request(
        uses=req.uses,
        resolution=req.resolution,
        budget_lkr=req.budget_lkr,
        cpu_brand=req.cpu_brand,
        gpu_brand=req.gpu_brand,
        storage_mode=build.storage_mode,
        ssd_size_gb=req.ssd_size_gb,
        hdd_size_gb=req.hdd_size_gb if build.storage_mode == "ssd_hdd" else None,
        style=req.style,
    )
    locks = {
        slot: build.parts[slot]
        for slot in build.locked
        if slot in build.parts and slot not in edited
    }
    res = optimizer.solve(
        fix_req,
        shop_cat,
        locks=locks,
        edited=edited,
        max_deterministic_time=max_deterministic_time,
    )
    if res.build is None:
        return res

    # List EVERY part replaced relative to the pre-fix build with its rule-grounded reason (Section 11.5)
    changes: list[str] = []
    for slot in sorted(build.parts):
        if slot in edited or slot not in res.build.parts:
            continue
        old_part = build.parts[slot]
        new_part = res.build.parts[slot]
        if old_part.part_id == new_part.part_id:
            continue
        probe_parts = dict(res.build.parts)
        probe_parts[slot] = old_part
        probe_build = Build(shop=res.build.shop, storage_mode=res.build.storage_mode, parts=probe_parts)
        bad_rules = [r for r in rules.check_build(probe_build) if r.status in ("fail", "unverified")]
        if bad_rules:
            reasons = "; ".join(f"{r.rule_id}: {r.reason}" for r in bad_rules)
            changes.append(f"{slot} changed from '{old_part.name}' to '{new_part.name}' because {reasons}")
        else:
            changes.append(
                f"{slot} changed from '{old_part.name}' to '{new_part.name}' to fit budget or updated constraints."
            )

    return SolveResult(
        status=res.status,
        build=res.build,
        suitability=res.suitability,
        blocking=res.blocking,
        dropped_preferences=res.dropped_preferences,
        changes=tuple(changes),
    )


def ssd_only_fallback(
    req: Request,
    cats: dict[ShopId, list[Part]],
    *,
    tolerance: float = config.TWO_SHOP_TOLERANCE,
    max_deterministic_time: float = config.SOLVE_MAX_DETERMINISTIC_TIME,
) -> Optional[SolveResult]:
    """Offer a clearly labelled SSD-only build when ``ssd_hdd`` is infeasible (Section 11.7 & 22.3).

    Never labels the returned build as ``ssd_hdd``. Returns ``None`` if ``req.storage_mode``
    is already ``ssd_only`` or if ``ssd_only`` is also infeasible.
    """
    if req.storage_mode != "ssd_hdd":
        return None

    fallback_req = Request(
        uses=req.uses,
        resolution=req.resolution,
        budget_lkr=req.budget_lkr,
        cpu_brand=req.cpu_brand,
        gpu_brand=req.gpu_brand,
        storage_mode="ssd_only",
        ssd_size_gb=req.ssd_size_gb,
        hdd_size_gb=None,
        style=req.style,
    )
    rec = recommend(
        fallback_req,
        cats,
        tolerance=tolerance,
        max_deterministic_time=max_deterministic_time,
    )
    if rec.chosen_shop is None:
        return None

    chosen_res = rec.results_by_shop[rec.chosen_shop]
    if chosen_res.build is None:
        return None

    note = (
        f"SSD-only fallback from {_shop_name(rec.chosen_shop)}: requested SSD + HDD mode was not feasible; "
        f"this build uses SSD only and contains no HDD."
    )
    return SolveResult(
        status=chosen_res.status,
        build=chosen_res.build,
        suitability=chosen_res.suitability,
        blocking=chosen_res.blocking,
        dropped_preferences=chosen_res.dropped_preferences,
        changes=(note, *chosen_res.changes),
    )


# ---------------------------------------------------------------------------
# UI-support helpers (keep business/eligibility logic out of app/app.py)
# ---------------------------------------------------------------------------
def catalogue_options(req: Request, cats: dict[ShopId, list[Part]]) -> dict[str, list]:
    """Return available brands and storage sizes among eligible parts in ``cats`` (Section 22.7)."""
    probe_req = Request(
        uses=req.uses,
        resolution=req.resolution,
        budget_lkr=config.BUDGET_MAX_LKR,
        cpu_brand="any",
        gpu_brand="any",
        storage_mode=req.storage_mode,
        ssd_size_gb=None,
        hdd_size_gb=None,
        style=req.style,
    )
    all_parts = [p for shop_list in cats.values() for p in shop_list if not p.reference_only]
    cpu_brands = sorted({p.brand.lower() for p in all_parts if p.slot == "cpu" and scoring.is_eligible(p, probe_req)})
    gpu_brands = sorted({
        str(p.specs.get("gpu_vendor", "")).lower()
        for p in all_parts
        if p.slot == "gpu" and scoring.is_eligible(p, probe_req) and p.specs.get("gpu_vendor")
    })
    ssd_sizes = sorted({
        int(p.specs["capacity_gb"])
        for p in all_parts
        if p.slot == "ssd" and scoring.is_eligible(p, probe_req)
    })
    hdd_probe = Request(
        uses=req.uses, resolution=req.resolution, budget_lkr=config.BUDGET_MAX_LKR,
        storage_mode="ssd_hdd",
    )
    hdd_sizes = sorted({
        int(p.specs["capacity_gb"])
        for p in all_parts
        if p.slot == "hdd" and scoring.is_eligible(p, hdd_probe)
    })
    return {
        "cpu_brands": cpu_brands,
        "gpu_brands": gpu_brands,
        "ssd_sizes": ssd_sizes,
        "hdd_sizes": hdd_sizes,
        "gpu_required": [scoring.gpu_required(req)],
    }


def data_coverage_summary(cats: dict[ShopId, list[Part]], req: Request) -> list[dict]:
    """Per-shop, per-slot coverage counts and missing critical field reasons (Section 22.7)."""
    crit_fields: dict[str, tuple[str, ...]] = {
        "cpu": ("socket", "processor_power_w"),
        "cooler": ("supported_sockets", "supported_power_w", "cooler_height_mm"),
        "motherboard": ("socket", "board_class", "memory_type", "form_factor"),
        "ram": ("ddr_generation", "capacity_gb"),
        "ssd": ("capacity_gb", "storage_type", "drive_form"),
        "hdd": ("capacity_gb", "storage_type", "drive_form"),
        "gpu": ("gpu_model", "board_power_w", "length_mm"),
        "psu": ("rated_wattage_w",),
        "case": ("supported_form_factors", "max_gpu_length_mm", "max_cooler_height_mm"),
    }
    needed_metrics = scoring.metrics_needed(req)
    rows: list[dict] = []
    for shop in ("shop_a", "shop_b"):
        shop_id: ShopId = shop  # type: ignore[assignment]
        parts = [p for p in cats.get(shop_id, []) if not p.reference_only and p.shop == shop_id]
        for slot in ("cpu", "cooler", "motherboard", "ram", "ssd", "hdd", "gpu", "psu", "case"):
            sub = [p for p in parts if p.slot == slot]
            elig = [p for p in sub if scoring.is_eligible(p, req)]
            excl = len(sub) - len(elig)
            reasons: list[str] = []
            for f in crit_fields[slot]:
                n_miss = sum(p.specs.get(f) is None for p in sub)
                if n_miss:
                    reasons.append(f"{f} missing ({n_miss})")
            if slot == "case" and req.storage_mode == "ssd_hdd":
                n_35 = sum(p.specs.get("drive_bays_3_5") is None or int(p.specs["drive_bays_3_5"]) < 1 for p in sub)
                if n_35:
                    reasons.append(f"no verified 3.5-inch bay ({n_35})")
            if slot == "ssd":
                n_small = sum(p.specs.get("capacity_gb") is not None and int(p.specs["capacity_gb"]) < config.MIN_PRIMARY_SSD_GB for p in sub)
                if n_small:
                    reasons.append(f"below {config.MIN_PRIMARY_SSD_GB} GB ({n_small})")
            if slot == "cpu" and not scoring.gpu_required(req):
                n_no_igpu = sum(p.specs.get("integrated_graphics") is not True for p in sub)
                if n_no_igpu:
                    reasons.append(f"no verified integrated graphics ({n_no_igpu})")
            if slot in ("cpu", "gpu"):
                for m in sorted(needed_metrics):
                    if config.METRICS[m]["category"] == slot:
                        n_m = sum(m not in p.metrics or p.metrics[m].percentile is None for p in sub)
                        if n_m:
                            reasons.append(f"{m} metric missing ({n_m})")
            if slot == "hdd" and req.storage_mode == "ssd_only" and sub:
                reasons.append("not used in SSD only mode")
            if slot == "gpu" and not scoring.gpu_required(req) and sub:
                reasons.append("GPU not required for selected uses")
            rows.append({
                "shop": _shop_name(shop_id),
                "slot": slot,
                "listed": len(sub),
                "eligible": len(elig),
                "excluded": excl,
                "exclusion_reasons": "; ".join(reasons) if reasons else "none",
            })
    return rows


def metric_coverage_summary(
    cats: dict[ShopId, list[Part]],
    data_source: Optional[str] = None,
) -> list[dict[str, Any]]:
    """Per-shop, per-metric counts of measured, modelled, estimated, proxy, and missing scores (24.1.10)."""
    rows: list[dict[str, Any]] = []
    for shop in ("shop_a", "shop_b"):
        shop_id: ShopId = shop  # type: ignore[assignment]
        shop_parts = [p for p in cats.get(shop_id, []) if not p.reference_only and p.shop == shop_id]
        shop_disp = config.shop_display_name(shop_id, data_source)
        for metric_name, meta in config.METRICS.items():
            target_slot = str(meta["category"])
            sub = [p for p in shop_parts if p.slot == target_slot]
            counts = {"measured": 0, "modelled": 0, "estimated": 0, "proxy": 0, "missing": 0}
            for part in sub:
                m_obj = part.metrics.get(metric_name)
                if m_obj is None or m_obj.score is None:
                    counts["missing"] += 1
                elif m_obj.type in counts:
                    counts[m_obj.type] += 1
                else:
                    counts["missing"] += 1
            rows.append({
                "shop": shop_disp,
                "metric": metric_name,
                "category": target_slot,
                "total": len(sub),
                **counts,
            })
    return rows


def ml3_gate_summary(snapshot_id: Optional[str] = None) -> list[dict[str, Any]]:
    """Read saved ML-3 model selection & gate JSON summaries without importing ML modules (24.1.10)."""
    sid = snapshot_id if snapshot_id is not None else config.active_snapshot_id()
    models_dir = config.active_models_dir(sid)
    out: list[dict[str, Any]] = []
    for metric_name in ("cpu_mt", "gpu_compute"):
        path = models_dir / f"ml3_{metric_name}_{sid}_metrics.json"
        if not path.is_file():
            path = config.MODELS_DIR / f"ml3_{metric_name}_{sid}_metrics.json"
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        chosen = str(data.get("chosen_model", ""))
        cand_new = data.get("candidates", {}).get(chosen, {}).get("newgen", {})
        gate = data.get("gate", {})
        interval = data.get("interval", {})
        app_info = data.get("application", {})
        out.append({
            "metric": metric_name,
            "snapshot_id": str(data.get("snapshot_id", sid)),
            "chosen_model": chosen,
            "n_train_all": int(data.get("n_train_all", 0)),
            "gate_passed": bool(gate.get("passed", False)),
            "gate_reasons": list(gate.get("reasons", [])),
            "newgen_r2": cand_new.get("r2"),
            "newgen_mae": cand_new.get("mae"),
            "newgen_mape": cand_new.get("mape"),
            "conformal_q": interval.get("conformal_q"),
            "bootstrap_coverage_mean": interval.get("bootstrap_coverage_mean"),
            "estimated_rows": int(app_info.get("estimated_rows", 0)),
        })
    return out


def fair_price_gate_summary(snapshot_id: Optional[str] = None) -> list[dict[str, Any]]:
    """Read saved Model A fair-price per-slot gate summaries without importing ML modules (24.2.9)."""
    sid = snapshot_id if snapshot_id is not None else config.active_snapshot_id()
    path = config.active_models_dir(sid) / f"price_model_{sid}_metrics.json"
    if not path.is_file():
        path = config.MODELS_DIR / f"price_model_{sid}_metrics.json"
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    slots_map = data.get("slots", {})
    out: list[dict[str, Any]] = []
    for slot_name in ("cpu", "gpu", "ram", "motherboard", "psu", "ssd", "cooler", "case", "hdd"):
        info = slots_map.get(slot_name)
        if not isinstance(info, dict):
            continue
        chosen = info.get("chosen_model")
        cand = info.get("candidates", {}).get(chosen, {}) if chosen else {}
        base = info.get("candidates", {}).get("median_baseline", {})
        gate = info.get("gate", {})
        interval = info.get("interval") or {}
        out.append({
            "slot": slot_name,
            "snapshot_id": str(data.get("snapshot_id", sid)),
            "skipped": bool(info.get("skipped", False)),
            "skip_reason": info.get("skip_reason"),
            "n_total": int(info.get("n_total", 0)),
            "n_train": int(info.get("n_train", 0)),
            "n_groups": int(info.get("n_groups", 0)),
            "chosen_model": chosen,
            "gate_passed": bool(gate.get("passed", False)),
            "gate_reasons": list(gate.get("reasons", [])),
            "baseline_mae": base.get("mae_mean"),
            "mae_mean": cand.get("mae_mean"),
            "mae_gain_pct": info.get("mae_gain_pct"),
            "mape_mean": cand.get("mape_mean"),
            "mape_sd": cand.get("mape_sd"),
            "medape_mean": cand.get("medape_mean"),
            "log_r2_mean": cand.get("log_r2_mean"),
            "conformal_q": interval.get("conformal_q"),
            "approx_half_width_pct": interval.get("approx_half_width_pct"),
            "empirical_coverage_pct": interval.get("empirical_coverage_pct"),
            "published_shop_rows": int(info.get("published_shop_rows", 0)),
            "label_counts": dict(info.get("label_counts", {})),
        })
    return out


def update_recommendation_build(
    rec: Recommendation,
    shop: ShopId,
    updated_build: Build,
    changes: tuple[str, ...] = (),
    catalogue: Optional[list[Part]] = None,
) -> Recommendation:
    """Recompute all Recommendation panels after a manual edit or auto-fix (keeps UI logic-free)."""
    results = dict(rec.results_by_shop)
    rules_map = dict(rec.rules_by_shop)
    peak_map = dict(rec.peak_w_by_shop)
    load_map = dict(rec.psu_load_by_shop)
    rec_psu_map = dict(rec.recommended_psu_w_by_shop)
    bal_map = dict(rec.balance_by_shop)

    old_res = results.get(shop)
    try:
        new_suit = round(scoring.suitability(updated_build, rec.request.uses, req=rec.request), 6)
    except ValueError:
        new_suit = old_res.suitability if old_res else None

    results[shop] = SolveResult(
        status="optimal",
        build=updated_build,
        suitability=new_suit,
        blocking=(),
        dropped_preferences=old_res.dropped_preferences if old_res else (),
        changes=changes,
    )
    rules_map[shop] = tuple(rules.check_build(updated_build, catalogue=catalogue))
    try:
        peak_map[shop] = power.estimate_peak_w(updated_build)
        load_map[shop] = power.psu_load(updated_build)
        rec_psu_map[shop] = power.recommended_psu_w(updated_build)
    except ValueError:
        pass
    bal = _balance_for_build(rec.request, updated_build)
    if bal is not None:
        bal_map[shop] = bal
    elif shop in bal_map:
        del bal_map[shop]

    return Recommendation(
        request=rec.request,
        results_by_shop=results,
        chosen_shop=shop,
        choice_reason=rec.choice_reason,
        rules_by_shop=rules_map,
        peak_w_by_shop=peak_map,
        psu_load_by_shop=load_map,
        recommended_psu_w_by_shop=rec_psu_map,
        balance_by_shop=bal_map,
        price_dates=rec.price_dates,
    )
