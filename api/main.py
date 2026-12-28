"""Thin FastAPI REST backend bridge for SmartBuildLK (Section 22.3).

Strictly transport, Pydantic validation, static asset mounting, and serialisation.
Zero business rules live here — every compatibility check, power estimate,
optimisation solve, manual substitution, analytics computation, and export
delegates directly to ``src/``.
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, Mapping, Optional

from fastapi import FastAPI, HTTPException, Query, Request as FastAPIRequest
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles

from api.admin import router as admin_router
from api.schemas import (
    AutoCompatiblePartsPayload,
    AutoEditPayload,
    AutoFixPayload,
    AutoRequestPayload,
    BudgetSensitivityPayload,
    ExportPayload,
    ManualComparePayload,
    ManualEvaluatePayload,
)
from api.serializers import (
    SLOT_LABELS,
    dataframe_to_records,
    serialize_manual_comparison,
    serialize_part,
    serialize_partial_summary,
    serialize_recommendation,
    serialize_rule,
    serialize_solve_result,
    serialize_unified_option,
)
from src import (
    analytics,
    config,
    data_loader,
    explain,
    export,
    manual_builder,
    media,
    power,
    recommender,
    rules,
)
from src.models import Build, Part, Recommendation, Request, ShopId, Slot, StorageMode

CORS_ORIGINS: tuple[str, ...] = (
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:3000",
    "http://127.0.0.1:3000",
)


@dataclass
class AppCache:
    """Reloadable runtime cache stored on ``app.state.cache``."""

    data_source: str
    snapshot_id: str
    cats: dict[ShopId, list[Part]]
    parts_by_id: dict[ShopId, dict[str, Part]]
    all_parts_by_id: dict[str, Part]
    unified: dict[str, list[manual_builder.UnifiedPartOption]]
    image_manifest: dict[str, str]
    price_dates: dict[ShopId, str]


def _load_app_cache(data_source: Optional[str] = None) -> AppCache:
    src = data_source or config.DATA_SOURCE
    snap_id = config.active_snapshot_id() if src == "real" else "sample"
    cats: dict[ShopId, list[Part]] = {
        "shop_a": data_loader.load_catalogue("shop_a", src),  # type: ignore[arg-type]
        "shop_b": data_loader.load_catalogue("shop_b", src),  # type: ignore[arg-type]
    }
    parts_by_id: dict[ShopId, dict[str, Part]] = {"shop_a": {}, "shop_b": {}}
    all_parts_by_id: dict[str, Part] = {}
    price_dates: dict[ShopId, str] = {}

    for shop_id in ("shop_a", "shop_b"):
        s_id: ShopId = shop_id  # type: ignore[assignment]
        active = [p for p in cats[s_id] if not p.reference_only and p.shop == s_id]
        if active:
            price_dates[s_id] = active[0].price_date
        for p in active:
            parts_by_id[s_id][p.part_id] = p
            all_parts_by_id[p.part_id] = p

    unified = manual_builder.build_unified_catalogue(cats, data_source=src)
    image_manifest = media.load_image_manifest()
    return AppCache(
        data_source=src,
        snapshot_id=snap_id,
        cats=cats,
        parts_by_id=parts_by_id,
        all_parts_by_id=all_parts_by_id,
        unified=unified,
        image_manifest=image_manifest,
        price_dates=price_dates,
    )


def reload_state(app_instance: FastAPI, data_source: Optional[str] = None) -> AppCache:
    """Reload cached catalogues, unified manual catalogue, and image manifest after publish/rollback (25.9)."""
    src = data_source if data_source is not None else getattr(app_instance.state, "configured_data_source", None)
    new_cache = _load_app_cache(data_source=src)
    app_instance.state.cache = new_cache
    return new_cache


def _get_cache(req: FastAPIRequest) -> AppCache:
    cache = getattr(req.app.state, "cache", None)
    if cache is None:
        cache = _load_app_cache()
        req.app.state.cache = cache
    return cache


def _resolve_shop_part(cache: AppCache, shop: ShopId, slot: str, part_id: str) -> Part:
    """Validate that ``part_id`` exists, belongs strictly to ``shop``, and matches ``slot``."""
    part = cache.parts_by_id[shop].get(part_id)
    if part is None:
        other = cache.all_parts_by_id.get(part_id)
        if other is not None and other.shop != shop:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Single-shop rule violation: part_id '{part_id}' belongs to "
                    f"{config.shop_display_name(other.shop, cache.data_source)} ({other.shop}), "
                    f"not {config.shop_display_name(shop, cache.data_source)} ({shop})."
                ),
            )
        raise HTTPException(
            status_code=400,
            detail=f"Unknown part_id '{part_id}' for slot '{slot}' in {shop}.",
        )
    if part.slot != slot:
        raise HTTPException(
            status_code=400,
            detail=f"Part '{part_id}' is slot '{part.slot}', expected '{slot}'.",
        )
    return part


def _reconstruct_build(
    cache: AppCache,
    shop: ShopId,
    storage_mode: StorageMode,
    part_ids_by_slot: Mapping[str, str],
    locked_slots: list[str] | tuple[str, ...] = (),
) -> Build:
    if not part_ids_by_slot:
        raise HTTPException(status_code=400, detail="part_ids_by_slot must contain at least one part.")
    parts: dict[str, Part] = {}
    for slot, pid in part_ids_by_slot.items():
        if not pid:
            continue
        if slot == "hdd" and storage_mode == "ssd_only":
            continue
        parts[slot] = _resolve_shop_part(cache, shop, slot, pid)
    return Build(
        shop=shop,
        storage_mode=storage_mode,
        parts=parts,
        locked=frozenset(s for s in locked_slots if s in parts),
    )


def _evaluate_auto_state(
    cache: AppCache,
    payload: AutoEditPayload,
    *,
    changes: tuple[str, ...] = (),
) -> Recommendation:
    req = payload.request.to_request()
    shop = payload.shop
    updated_build = _reconstruct_build(
        cache,
        shop,
        payload.storage_mode,
        payload.part_ids_by_slot,
        payload.locked_slots,
    )
    base_rec = Recommendation(
        request=req,
        results_by_shop={},
        chosen_shop=shop,
        choice_reason=payload.choice_reason or f"Active build in {config.shop_display_name(shop, cache.data_source)}.",
        price_dates=dict(cache.price_dates),
    )
    if payload.other_shop_part_ids:
        other_shop: ShopId = "shop_b" if shop == "shop_a" else "shop_a"
        other_build = _reconstruct_build(cache, other_shop, payload.storage_mode, payload.other_shop_part_ids)
        base_rec = recommender.update_recommendation_build(
            base_rec,
            other_shop,
            other_build,
            catalogue=cache.cats[other_shop],
        )

    return recommender.update_recommendation_build(
        base_rec,
        shop,
        updated_build,
        changes=changes,
        catalogue=cache.cats[shop],
    )


def _resolve_manual_overrides(
    cache: AppCache,
    overrides_by_shop: Optional[Mapping[ShopId, Mapping[str, str]]],
) -> Optional[dict[ShopId, dict[str, Part]]]:
    if not overrides_by_shop:
        return None
    resolved: dict[ShopId, dict[str, Part]] = {}
    for shop_id, slot_map in overrides_by_shop.items():
        resolved[shop_id] = {}
        for slot, pid in slot_map.items():
            if not pid:
                continue
            resolved[shop_id][slot] = _resolve_shop_part(cache, shop_id, slot, pid)
    return resolved


def create_app(data_source: Optional[str] = None) -> FastAPI:
    """Create the thin FastAPI application exposing all SmartBuildLK endpoints."""

    @asynccontextmanager
    async def _lifespan(app_instance: FastAPI):
        app_instance.state.configured_data_source = data_source
        app_instance.state.reload_state = lambda: reload_state(app_instance, data_source=data_source)
        app_instance.state.cache = _load_app_cache(data_source=data_source)
        yield

    app_instance = FastAPI(
        title="SmartBuildLK API",
        version="1.0.0",
        description="Thin REST bridge over the pure-Python SmartBuildLK engine.",
        lifespan=_lifespan,
    )
    app_instance.state.configured_data_source = data_source
    app_instance.state.reload_state = lambda: reload_state(app_instance, data_source=data_source)
    app_instance.include_router(admin_router)

    app_instance.add_middleware(
        CORSMiddleware,
        allow_origins=list(CORS_ORIGINS),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    if config.IMAGES_DIR.exists():
        app_instance.mount(
            "/assets/images",
            StaticFiles(directory=str(config.IMAGES_DIR)),
            name="assets_images",
        )

    # ------------------------------------------------------------------
    # 1. Health & Metadata
    # ------------------------------------------------------------------
    @app_instance.get("/api/health")
    def health(request: FastAPIRequest) -> dict[str, Any]:
        cache = _get_cache(request)
        cov = media.image_coverage_summary(cache.unified, cache.image_manifest)
        return {
            "status": "ok",
            "data_source": cache.data_source,
            "snapshot_id": cache.snapshot_id,
            "shop_display_names": {
                "shop_a": config.shop_display_name("shop_a", cache.data_source),
                "shop_b": config.shop_display_name("shop_b", cache.data_source),
            },
            "catalogue_counts": {
                "shop_a": len(cache.parts_by_id["shop_a"]),
                "shop_b": len(cache.parts_by_id["shop_b"]),
                "unified_unique": sum(len(v) for v in cache.unified.values()),
            },
            "price_dates": dict(cache.price_dates),
            "image_coverage": cov,
        }

    @app_instance.get("/api/meta/options")
    def meta_options(
        request: FastAPIRequest,
        uses: list[str] = Query(default=["gaming"]),
        resolution: Optional[str] = Query(default="1080p"),
        storage_mode: StorageMode = Query(default="ssd_only"),
    ) -> dict[str, Any]:
        cache = _get_cache(request)
        valid_uses = tuple(u for u in uses if u in config.USE_PROFILES) or ("gaming",)
        res_val = (resolution or "1080p") if "gaming" in valid_uses else None
        probe_req = Request(
            uses=valid_uses,
            resolution=res_val,  # type: ignore[arg-type]
            budget_lkr=config.BUDGET_MAX_LKR,
            storage_mode=storage_mode,
        )
        cat_opts = recommender.catalogue_options(probe_req, cache.cats)
        coverage = recommender.data_coverage_summary(cache.cats, probe_req)
        metric_coverage = recommender.metric_coverage_summary(cache.cats, data_source=cache.data_source)
        ml3_gates = recommender.ml3_gate_summary()
        price_model_gates = recommender.fair_price_gate_summary()
        first_date = next(iter(cache.price_dates.values()), "unknown date")

        return {
            "data_source": cache.data_source,
            "uses": [
                {"key": k, "label": str(v["label"]), "gpu_required": k in config.GPU_REQUIRED_USES}
                for k, v in config.USE_PROFILES.items()
            ],
            "resolutions": list(config.GAMING_RESOLUTIONS),
            "storage_modes": [
                {"key": k, "label": v}
                for k, v in config.STORAGE_MODE_LABELS.items()
            ],
            "styles": [
                {"key": "best_performance", "label": "Best Performance"},
                {"key": "best_value", "label": "Best Value"},
            ],
            "catalogue_options": {
                "cpu_brands": cat_opts["cpu_brands"],
                "gpu_brands": cat_opts["gpu_brands"],
                "ssd_sizes": cat_opts["ssd_sizes"],
                "hdd_sizes": cat_opts["hdd_sizes"],
                "gpu_required": bool(cat_opts["gpu_required"][0]),
            },
            "shop_display_names": {
                "shop_a": config.shop_display_name("shop_a", cache.data_source),
                "shop_b": config.shop_display_name("shop_b", cache.data_source),
            },
            "price_dates": dict(cache.price_dates),
            "power_disclaimer": power.POWER_DISCLAIMER,
            "fair_price_disclaimer": explain.fair_price_disclaimer(first_date),
            "attributions": export.dataset_attributions(),
            "help_texts": explain.part_help_texts(),
            "coverage": coverage,
            "metric_coverage": metric_coverage,
            "ml3_gates": ml3_gates,
            "price_model_gates": price_model_gates,
        }

    # ------------------------------------------------------------------
    # 2. Auto Build Endpoints
    # ------------------------------------------------------------------
    @app_instance.post("/api/auto/budget-list")
    def auto_budget_list(payload: AutoRequestPayload, request: FastAPIRequest) -> dict[str, Any]:
        cache = _get_cache(request)
        req = payload.to_request()
        budgets = recommender.budget_list(req, cache.cats)
        mins = recommender.storage_mode_minimums(req, cache.cats)
        return {
            "budget_list": budgets,
            "storage_mode_minimums": mins,
        }

    @app_instance.post("/api/auto/recommend")
    def auto_recommend(payload: AutoRequestPayload, request: FastAPIRequest) -> dict[str, Any]:
        cache = _get_cache(request)
        req = payload.to_request()
        rec = recommender.recommend(req, cache.cats)
        fallback = (
            recommender.ssd_only_fallback(req, cache.cats)
            if (rec.chosen_shop is None and req.storage_mode == "ssd_hdd")
            else None
        )
        return serialize_recommendation(
            rec,
            cache.image_manifest,
            fallback_offer=fallback,
            data_source=cache.data_source,
        )

    @app_instance.post("/api/auto/compatible-parts")
    def auto_compatible_parts(payload: AutoCompatiblePartsPayload, request: FastAPIRequest) -> dict[str, Any]:
        cache = _get_cache(request)
        build = _reconstruct_build(
            cache,
            payload.shop,
            payload.storage_mode,
            payload.part_ids_by_slot,
        )
        compat = rules.compatible_parts(payload.slot, build, cache.cats[payload.shop])
        return {
            "shop": payload.shop,
            "shop_display": config.shop_display_name(payload.shop, cache.data_source),
            "slot": payload.slot,
            "slot_label": SLOT_LABELS.get(payload.slot, payload.slot),
            "count": len(compat),
            "parts": [
                serialize_part(p, cache.image_manifest, data_source=cache.data_source)
                for p in compat
            ],
        }

    @app_instance.post("/api/auto/edit-build")
    def auto_edit_build(payload: AutoEditPayload, request: FastAPIRequest) -> dict[str, Any]:
        cache = _get_cache(request)
        rec = _evaluate_auto_state(cache, payload)
        return serialize_recommendation(
            rec,
            cache.image_manifest,
            data_source=cache.data_source,
        )

    @app_instance.post("/api/auto/fix-build")
    def auto_fix_build(payload: AutoFixPayload, request: FastAPIRequest) -> dict[str, Any]:
        cache = _get_cache(request)
        req = payload.request.to_request()
        build = _reconstruct_build(
            cache,
            payload.shop,
            payload.storage_mode,
            payload.part_ids_by_slot,
            payload.locked_slots,
        )
        edited_parts: dict[str, Part] = {}
        for slot, pid in payload.edited_part_ids.items():
            if not pid:
                continue
            edited_parts[slot] = _resolve_shop_part(cache, payload.shop, slot, pid)

        fixed = recommender.fix_build(build, edited_parts, req, cache.cats[payload.shop])
        rec_out: Optional[dict[str, Any]] = None
        if fixed.build is not None:
            base_rec = Recommendation(
                request=req,
                results_by_shop={},
                chosen_shop=payload.shop,
                choice_reason=f"Auto-fixed build in {config.shop_display_name(payload.shop, cache.data_source)}.",
                price_dates=dict(cache.price_dates),
            )
            updated_rec = recommender.update_recommendation_build(
                base_rec,
                payload.shop,
                fixed.build,
                changes=fixed.changes,
                catalogue=cache.cats[payload.shop],
            )
            rec_out = serialize_recommendation(
                updated_rec,
                cache.image_manifest,
                data_source=cache.data_source,
            )

        return {
            "solve_result": serialize_solve_result(
                fixed,
                cache.image_manifest,
                budget_lkr=req.budget_lkr,
                data_source=cache.data_source,
            ),
            "recommendation": rec_out,
        }

    @app_instance.post("/api/auto/what-if")
    def auto_what_if(payload: AutoRequestPayload, request: FastAPIRequest) -> dict[str, Any]:
        cache = _get_cache(request)
        req = payload.to_request()
        rec = recommender.what_if(req, cache.cats)
        return serialize_recommendation(
            rec,
            cache.image_manifest,
            data_source=cache.data_source,
        )

    # ------------------------------------------------------------------
    # 3. Manual Build Endpoints
    # ------------------------------------------------------------------
    @app_instance.get("/api/manual/catalogue")
    def manual_catalogue(request: FastAPIRequest) -> dict[str, Any]:
        cache = _get_cache(request)
        by_slot: dict[str, list[dict[str, Any]]] = {}
        filter_options_by_slot: dict[str, dict[str, list[Any]]] = {}
        avail_counts = {"both": 0, "shop_a": 0, "shop_b": 0}

        for slot in manual_builder.MANUAL_SLOT_ORDER:
            opts = cache.unified.get(slot, [])
            by_slot[slot] = [
                serialize_unified_option(o, cache.image_manifest, data_source=cache.data_source)
                for o in opts
            ]
            filter_options_by_slot[slot] = manual_builder.get_slot_filter_options(opts, slot)  # type: ignore[arg-type]
            for o in opts:
                avail_counts[o.availability] += 1

        return {
            "slot_order": list(manual_builder.MANUAL_SLOT_ORDER),
            "slot_labels": dict(SLOT_LABELS),
            "total_unique_skus": sum(avail_counts.values()),
            "availability_counts": avail_counts,
            "shop_display_names": {
                "shop_a": config.shop_display_name("shop_a", cache.data_source),
                "shop_b": config.shop_display_name("shop_b", cache.data_source),
            },
            "by_slot": by_slot,
            "filter_options_by_slot": filter_options_by_slot,
        }

    @app_instance.post("/api/manual/evaluate")
    def manual_evaluate(payload: ManualEvaluatePayload, request: FastAPIRequest) -> dict[str, Any]:
        cache = _get_cache(request)
        clean_sel: dict[str, Optional[str]] = {
            k: (v if v else None) for k, v in payload.selections.items()
        }
        summary = manual_builder.summarize_partial_selection(clean_sel, cache.unified)
        is_ready, missing_msgs = manual_builder.selection_readiness(clean_sel, cache.unified)
        live_rules = manual_builder.evaluate_partial_selection(clean_sel, cache.unified, cache.cats)

        target_slots: tuple[str, ...] = (
            (payload.slot,) if payload.slot is not None else manual_builder.MANUAL_SLOT_ORDER
        )
        slots_out: dict[str, Any] = {}
        for slot in target_slots:
            compat_opts = manual_builder.filter_unified_options(
                slot,  # type: ignore[arg-type]
                clean_sel,
                cache.unified,
                cache.cats,
                smart_filter=payload.smart_filter,
            )
            filter_meta = manual_builder.get_slot_filter_options(compat_opts, slot)  # type: ignore[arg-type]

            if payload.slot is not None and slot == payload.slot:
                s_query = payload.search_query
                s_filters = payload.filters
                s_sort = payload.sort_by
            elif payload.per_slot_controls and slot in payload.per_slot_controls:
                ctrl = payload.per_slot_controls[slot]
                s_query = ctrl.search_query
                s_filters = ctrl.filters
                s_sort = ctrl.sort_by
            else:
                s_query = ""
                s_filters = {}
                s_sort = "price_asc"

            shown_opts = manual_builder.apply_slot_filters_and_sort(
                compat_opts,
                slot,  # type: ignore[arg-type]
                search_query=s_query,
                filters=s_filters,
                sort_by=s_sort,
            )
            compat_map = {o.key: o for o in compat_opts}
            shown_keys = {o.key for o in shown_opts}
            cur_key = clean_sel.get(slot)
            pinned_current = bool(cur_key and cur_key in compat_map and cur_key not in shown_keys)
            display_opts = ([compat_map[cur_key]] + shown_opts) if (pinned_current and cur_key) else shown_opts

            slots_out[slot] = {
                "compatible_count": len(compat_opts),
                "shown_count": len(shown_opts),
                "pinned_current": pinned_current,
                "filter_options": filter_meta,
                "options": [
                    serialize_unified_option(o, cache.image_manifest, data_source=cache.data_source)
                    for o in display_opts
                ],
            }

        return {
            "summary": serialize_partial_summary(summary),
            "power_disclaimer": power.POWER_DISCLAIMER,
            "is_ready": is_ready,
            "missing_messages": list(missing_msgs),
            "live_rules": [serialize_rule(r) for r in live_rules],
            "slots": slots_out,
        }

    @app_instance.post("/api/manual/compare")
    def manual_compare(payload: ManualComparePayload, request: FastAPIRequest) -> dict[str, Any]:
        cache = _get_cache(request)
        clean_sel: dict[str, Optional[str]] = {
            k: (v if v else None) for k, v in payload.selections.items()
        }
        overrides = _resolve_manual_overrides(cache, payload.overrides_by_shop)
        comp = manual_builder.compare_manual_build(
            clean_sel,
            cache.unified,
            cache.cats,
            overrides_by_shop=overrides,
            use_case=payload.use_case,
            resolution=payload.resolution,
        )
        return serialize_manual_comparison(comp, cache.image_manifest, data_source=cache.data_source)

    # ------------------------------------------------------------------
    # 4. Analytics (Charts) Endpoints
    # ------------------------------------------------------------------
    @app_instance.get("/api/analytics/pareto")
    def analytics_pareto(
        request: FastAPIRequest,
        metric: str = Query(..., description="One of cpu_gaming, cpu_mt, gpu_gaming, gpu_compute"),
    ) -> dict[str, Any]:
        if metric not in config.METRICS:
            raise HTTPException(
                status_code=400,
                detail=f"Unknown metric {metric!r}; expected one of {list(config.METRICS)}.",
            )
        cache = _get_cache(request)
        pooled = list(cache.cats["shop_a"]) + list(cache.cats["shop_b"])
        df = analytics.compute_value_frontier(pooled, metric, data_source=cache.data_source)
        records = dataframe_to_records(df)
        gems = [r for r in records if r.get("value_label") == "Undervalued Gem"]
        gems.sort(key=lambda r: float(r.get("z_score") or 0.0), reverse=True)
        return {
            "metric": metric,
            "category": str(config.METRICS[metric]["category"]),
            "z_threshold": config.VALUE_OUTLIER_Z_THRESHOLD,
            "count": len(records),
            "rows": records,
            "top_gems": gems,
        }

    @app_instance.post("/api/analytics/budget-sensitivity")
    def analytics_budget_sensitivity(
        payload: BudgetSensitivityPayload,
        request: FastAPIRequest,
    ) -> dict[str, Any]:
        cache = _get_cache(request)
        req = payload.request.to_request()
        curve_df = analytics.compute_budget_sensitivity_curve(
            req,
            cache.cats,
            max_points=payload.max_points,
            max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME,
            data_source=cache.data_source,
        )
        sweet_spot = analytics.detect_budget_sweet_spot(curve_df)
        return {
            "current_budget_lkr": int(req.budget_lkr),
            "points": dataframe_to_records(curve_df),
            "sweet_spot": sweet_spot,
        }

    @app_instance.get("/api/analytics/shop-prices")
    def analytics_shop_prices(request: FastAPIRequest) -> dict[str, Any]:
        cache = _get_cache(request)
        shop_a_disp = config.shop_display_name("shop_a", cache.data_source)
        shop_b_disp = config.shop_display_name("shop_b", cache.data_source)
        rows: list[dict[str, Any]] = []
        for slot in manual_builder.MANUAL_SLOT_ORDER:
            for opt in cache.unified.get(slot, []):
                if opt.availability != "both":
                    continue
                pa = int(opt.parts_by_shop["shop_a"].price_lkr)
                pb = int(opt.parts_by_shop["shop_b"].price_lkr)
                diff = pb - pa
                abs_pct = round(abs(diff) / max(pa, pb) * 100.0, 2) if max(pa, pb) > 0 else 0.0
                if pa == pb:
                    cheaper = "identical"
                    cheaper_disp = "Same price"
                elif pa < pb:
                    cheaper = "shop_a"
                    cheaper_disp = shop_a_disp
                else:
                    cheaper = "shop_b"
                    cheaper_disp = shop_b_disp
                rows.append({
                    "slot": slot,
                    "slot_label": SLOT_LABELS.get(slot, slot),
                    "name": opt.name,
                    "brand": opt.brand,
                    "price_a_lkr": pa,
                    "price_b_lkr": pb,
                    "diff_lkr": diff,
                    "abs_pct_diff": abs_pct,
                    "cheaper_shop": cheaper,
                    "cheaper_shop_display": cheaper_disp,
                    "price_flag": abs_pct > config.PRICE_FLAG_PCT,
                })
        return {
            "shop_a_display": shop_a_disp,
            "shop_b_display": shop_b_disp,
            "flag_pct_threshold": config.PRICE_FLAG_PCT,
            "count": len(rows),
            "rows": rows,
        }

    @app_instance.get("/api/analytics/fair-prices")
    def analytics_fair_prices(
        request: FastAPIRequest,
        slot: str = Query(default="cpu", description="Component slot (cpu, gpu, ram, motherboard, psu, ssd, cooler, case, hdd)"),
    ) -> dict[str, Any]:
        if slot not in SLOT_LABELS:
            raise HTTPException(
                status_code=400,
                detail=f"Unknown slot {slot!r}; expected one of {list(SLOT_LABELS)}.",
            )
        cache = _get_cache(request)
        gates = recommender.fair_price_gate_summary()
        gate_by_slot = {g["slot"]: g for g in gates}
        slot_gate = gate_by_slot.get(slot)

        rows: list[dict[str, Any]] = []
        for shop_id in ("shop_a", "shop_b"):
            s_id: ShopId = shop_id  # type: ignore[assignment]
            shop_disp = config.shop_display_name(s_id, cache.data_source)
            for part in cache.cats[s_id]:
                if part.reference_only or part.slot != slot or part.fair_price is None:
                    continue
                fp = part.fair_price
                rows.append({
                    "part_id": part.part_id,
                    "shop": s_id,
                    "shop_display": shop_disp,
                    "name": part.name,
                    "brand": part.brand,
                    "price_lkr": int(part.price_lkr),
                    "fair_price_lkr": int(fp.fair_price_lkr),
                    "fair_price_low_lkr": int(fp.low_lkr),
                    "fair_price_high_lkr": int(fp.high_lkr),
                    "price_gap_pct": float(fp.gap_pct),
                    "price_label": fp.label,
                    "model_id": fp.model_id,
                    "price_date": part.price_date,
                })
        rows.sort(key=lambda r: (r["fair_price_lkr"], r["price_lkr"], r["name"]))

        available_slots = []
        for s_name in ("cpu", "gpu", "ram", "motherboard", "psu", "ssd", "cooler", "case", "hdd"):
            g = gate_by_slot.get(s_name)
            cnt = sum(
                1
                for sid in ("shop_a", "shop_b")
                for p in cache.cats[sid]  # type: ignore[index]
                if not p.reference_only and p.slot == s_name and p.fair_price is not None
            )
            available_slots.append({
                "slot": s_name,
                "slot_label": SLOT_LABELS.get(s_name, s_name),
                "gate_passed": bool(g["gate_passed"]) if g else (cnt > 0),
                "count": cnt,
            })

        gate_passed = bool(slot_gate["gate_passed"]) if slot_gate is not None else (len(rows) > 0)
        first_date = next(iter(cache.price_dates.values()), "unknown date")
        message = (
            None
            if (gate_passed and rows)
            else "Not enough data to estimate a fair price for this part type."
        )
        return {
            "slot": slot,
            "slot_label": SLOT_LABELS.get(slot, slot),
            "gate_passed": gate_passed,
            "gate": slot_gate,
            "message": message,
            "disclaimer": explain.fair_price_disclaimer(first_date),
            "count": len(rows),
            "rows": rows,
            "available_slots": available_slots,
        }

    # ------------------------------------------------------------------
    # 5. Export Endpoints (CSV & ReportLab PDF)
    # ------------------------------------------------------------------
    def _build_export_recommendation(cache: AppCache, payload: ExportPayload) -> Recommendation:
        if payload.mode == "auto":
            assert payload.auto_state is not None
            if payload.auto_state.shop != payload.shop:
                raise HTTPException(
                    status_code=400,
                    detail=f"Export shop '{payload.shop}' does not match auto_state.shop '{payload.auto_state.shop}'.",
                )
            return _evaluate_auto_state(cache, payload.auto_state)

        assert payload.manual_state is not None
        ms = payload.manual_state
        clean_sel: dict[str, Optional[str]] = {
            k: (v if v else None) for k, v in ms.selections.items()
        }
        overrides = _resolve_manual_overrides(cache, ms.overrides_by_shop)
        comp = manual_builder.compare_manual_build(
            clean_sel,
            cache.unified,
            cache.cats,
            overrides_by_shop=overrides,
            use_case=ms.use_case,
            resolution=ms.resolution,
        )
        try:
            return manual_builder.to_recommendation(comp, payload.shop)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app_instance.post("/api/export/csv")
    def export_csv(payload: ExportPayload, request: FastAPIRequest) -> Response:
        cache = _get_cache(request)
        rec = _build_export_recommendation(cache, payload)
        data = export.to_csv_bytes(rec)
        fname = f"smartbuildlk_{payload.mode}_{payload.shop}.csv"
        return Response(
            content=data,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )

    @app_instance.post("/api/export/pdf")
    def export_pdf(payload: ExportPayload, request: FastAPIRequest) -> Response:
        cache = _get_cache(request)
        rec = _build_export_recommendation(cache, payload)
        data = export.to_pdf_bytes(rec)
        fname = f"smartbuildlk_{payload.mode}_{payload.shop}.pdf"
        return Response(
            content=data,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )

    return app_instance


app = create_app()
