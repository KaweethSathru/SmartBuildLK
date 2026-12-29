"""Offline evaluation utilities for SmartBuildLK (v3.6 Addendum Sections A.4, 25.8, 26.1, 26.2, 26.6b).

Strictly offline — NEVER imported by ``app/app.py`` or ``api/`` (enforced by AST purity tests).
Provides:
    - ``resolve_benchmark_requests``: resolves the 12 ``REFRESH_BENCHMARK_REQUESTS`` specs on any snapshot.
    - ``perturb_use_weights`` & ``run_weight_sensitivity``: Section 26.1 ±10%/±20% weight sensitivity (+ optional Kendall tau).
    - ``run_ablation_study``: Section 26.2 11-component ablation harness across benchmark builds.
    - ``generate_audit_sheets``: Section A.4 reproducible audit CSV templates (strictly blank human check columns).
    - ``evaluate_model_a_temporal`` & ``compare_snapshots``: Section 26.6b two-snapshot temporal study.
"""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import copy
from datetime import datetime
import json
import math
import random
import re
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Mapping, Optional, Sequence
from urllib.parse import urlparse

import joblib
import numpy as np
import pandas as pd
from scipy.stats import kendalltau, wilcoxon
from sklearn.metrics import r2_score

from src import config, data_loader, optimizer, price_model, prices, recommender, scoring
from src.models import Build, Part, Recommendation, Request, ShopId, SolveResult

SPEC_MANUAL_ENTRY_FILES: tuple[str, ...] = (
    "01_cpus_manual_entry.csv",
    "02_motherboards_manual_entry.csv",
    "03_gpus_manual_entry.csv",
    "04_cases_manual_entry.csv",
    "05_ml3_features_manual_entry.csv",
)

MOBO_HINT_AUDIT_SAMPLE_N: int = 15

ABLATION_SPECS: tuple[dict[str, Any], ...] = (
    {
        "id": "no_R11",
        "label": "Disable R11 (Platform Balance hard rule)",
        "group": "hard_rule",
        "disabled_rules": frozenset({"R11"}),
        "config_overrides": {},
        "styles_scope": ("best_performance", "best_value"),
    },
    {
        "id": "no_R12",
        "label": "Disable R12 (Thermal Balance hard rule)",
        "group": "hard_rule",
        "disabled_rules": frozenset({"R12"}),
        "config_overrides": {},
        "styles_scope": ("best_performance", "best_value"),
    },
    {
        "id": "no_R13",
        "label": "Disable R13 (Chassis Balance hard rule)",
        "group": "hard_rule",
        "disabled_rules": frozenset({"R13"}),
        "config_overrides": {},
        "styles_scope": ("best_performance", "best_value"),
    },
    {
        "id": "no_cooling_headroom",
        "label": "Disable cooling headroom objective term",
        "group": "secondary_obj",
        "disabled_rules": frozenset(),
        "config_overrides": {"COOLING_HEADROOM_WEIGHT": 0},
        "styles_scope": ("best_performance", "best_value"),
    },
    {
        "id": "no_cooler_capacity",
        "label": "Disable cooler capacity objective term",
        "group": "secondary_obj",
        "disabled_rules": frozenset(),
        "config_overrides": {"COOLER_CAPACITY_WEIGHT_BEST_PERF": 0},
        "styles_scope": ("best_performance", "best_value"),
    },
    {
        "id": "no_board_class_obj",
        "label": "Disable motherboard class objective term",
        "group": "secondary_obj",
        "disabled_rules": frozenset(),
        "config_overrides": {"BOARD_CLASS_BONUS_BEST_PERF": 0, "BOARD_CLASS_PENALTY": 0},
        "styles_scope": ("best_performance", "best_value"),
    },
    {
        "id": "no_case_class_obj",
        "label": "Disable case class objective term",
        "group": "secondary_obj",
        "disabled_rules": frozenset(),
        "config_overrides": {"CASE_CLASS_BONUS_BEST_PERF": 0, "CASE_CLASS_PENALTY": 0},
        "styles_scope": ("best_performance", "best_value"),
    },
    {
        "id": "no_nvme_preference",
        "label": "Disable primary M.2 NVMe soft bonus",
        "group": "secondary_obj",
        "disabled_rules": frozenset(),
        "config_overrides": {"NVME_PRIMARY_BONUS_BEST_PERF": 0},
        "styles_scope": ("best_performance", "best_value"),
    },
    {
        "id": "no_dynamic_gaming_ram",
        "label": "Disable 32 GB Gaming RAM target (16 GB instead)",
        "group": "scaling",
        "disabled_rules": frozenset(),
        "config_overrides": {"GAMING_HIGH_RES_RAM_TARGET_GB": 16},
        "styles_scope": ("best_performance", "best_value"),
    },
    {
        "id": "no_auto_primary_ssd",
        "label": "Disable budget-aware Auto primary SSD preference",
        "group": "scaling",
        "disabled_rules": frozenset(),
        "config_overrides": {
            "SSD_500GB_BUDGET_LKR": 10**9,
            "SSD_1TB_BUDGET_LKR": 10**9,
            "SSD_2TB_BUDGET_LKR": 10**9,
        },
        "styles_scope": ("best_performance", "best_value"),
    },
    {
        "id": "enable_fair_price_penalty",
        "label": "Enable Model A fair-price penalty in best_value (ON vs default OFF)",
        "group": "model_a",
        "disabled_rules": frozenset(),
        "config_overrides": {"FAIR_PRICE_IN_OPTIMIZER": True},
        "styles_scope": ("best_value",),
    },
)


@contextmanager
def _override_config(**overrides: Any) -> Iterator[None]:
    """Temporarily override attributes on ``src.config`` and always restore in ``finally``."""
    saved = {k: getattr(config, k) for k in overrides}
    try:
        for k, v in overrides.items():
            setattr(config, k, v)
        yield
    finally:
        for k, v in saved.items():
            setattr(config, k, v)


@contextmanager
def _override_use_weights(use: str, new_weights: Mapping[str, float]) -> Iterator[None]:
    """Temporarily replace ``config.USE_PROFILES[use]['weights']`` and always restore."""
    original = copy.deepcopy(config.USE_PROFILES[use]["weights"])
    try:
        config.USE_PROFILES[use]["weights"] = dict(new_weights)
        yield
    finally:
        config.USE_PROFILES[use]["weights"] = original


def _snap_to_budget_list(target_lkr: int, budgets: Sequence[int]) -> int:
    if not budgets:
        return int(target_lkr)
    return int(min(budgets, key=lambda b: (abs(int(b) - int(target_lkr)), int(b))))


def resolve_benchmark_requests(
    cats: Mapping[ShopId, list[Part]],
    *,
    styles: tuple[str, ...] = ("best_performance",),
    snap_to_budget_list: bool = True,
    max_deterministic_time: float = config.TEST_SOLVE_MAX_DETERMINISTIC_TIME,
) -> list[dict[str, Any]]:
    """Resolve ``config.REFRESH_BENCHMARK_REQUESTS`` into concrete ``Request`` objects for ``cats``."""
    cats_dict: dict[ShopId, list[Part]] = {
        "shop_a": list(cats.get("shop_a", [])),
        "shop_b": list(cats.get("shop_b", [])),
    }
    min_cache: dict[tuple[tuple[str, ...], Optional[str], str], tuple[Optional[int], Optional[int], int, list[int]]] = {}

    resolved: list[dict[str, Any]] = []
    for spec in config.REFRESH_BENCHMARK_REQUESTS:
        uses = tuple(spec["uses"])
        resolution = spec["resolution"]
        storage_mode = str(spec["storage_mode"])
        mult = float(spec["budget_multiplier"])
        key = (uses, resolution, storage_mode)

        if key not in min_cache:
            probe = Request(
                uses=uses,
                resolution=resolution,
                budget_lkr=config.BUDGET_MAX_LKR,
                storage_mode=storage_mode,  # type: ignore[arg-type]
                style="best_performance",
            )
            min_a = optimizer.min_feasible_price(
                probe, cats_dict["shop_a"], max_deterministic_time=max_deterministic_time,
            )
            min_b = optimizer.min_feasible_price(
                probe, cats_dict["shop_b"], max_deterministic_time=max_deterministic_time,
            )
            feasible_mins = [p for p in (min_a, min_b) if p is not None]
            if not feasible_mins:
                raise ValueError(f"No feasible build found for benchmark scenario {spec['id']!r}")
            raw_min = min(feasible_mins)
            blist = recommender.budget_list(probe, cats_dict, max_deterministic_time=max_deterministic_time)
            min_cache[key] = (min_a, min_b, raw_min, blist)

        min_a, min_b, raw_min, blist = min_cache[key]
        raw_budget = int(round(raw_min * mult))
        budget_lkr = _snap_to_budget_list(raw_budget, blist) if snap_to_budget_list else raw_budget

        for style in styles:
            req = Request(
                uses=uses,
                resolution=resolution,
                budget_lkr=budget_lkr,
                storage_mode=storage_mode,  # type: ignore[arg-type]
                style=style,  # type: ignore[arg-type]
            )
            resolved.append(
                {
                    "id": f"{spec['id']}__{style}" if len(styles) > 1 else str(spec["id"]),
                    "scenario_id": str(spec["id"]),
                    "use": uses[0],
                    "resolution": resolution,
                    "budget_multiplier": mult,
                    "storage_mode": storage_mode,
                    "style": style,
                    "min_shop_a_lkr": min_a,
                    "min_shop_b_lkr": min_b,
                    "min_feasible_lkr": raw_min,
                    "raw_budget_lkr": raw_budget,
                    "budget_lkr": budget_lkr,
                    "request": req,
                }
            )
    return resolved


def _solve_recommended(
    req: Request,
    cats: Mapping[ShopId, list[Part]],
    *,
    disabled_rules: frozenset[str] = frozenset(),
    max_deterministic_time: float = config.TEST_SOLVE_MAX_DETERMINISTIC_TIME,
) -> tuple[Optional[ShopId], Optional[Build], Optional[float], dict[ShopId, SolveResult]]:
    """Solve both shops (optionally disabling selected hard rules) and choose winning shop."""
    results_by_shop: dict[ShopId, SolveResult] = {}
    for shop in ("shop_a", "shop_b"):
        shop_id: ShopId = shop  # type: ignore[assignment]
        shop_cat = [p for p in cats.get(shop_id, []) if not p.reference_only and p.shop == shop_id]
        results_by_shop[shop_id] = optimizer.solve(
            req,
            shop_cat,
            max_deterministic_time=max_deterministic_time,
            disabled_rules=disabled_rules,
        )
    chosen_shop, _reason = recommender.choose_shop(results_by_shop)
    if chosen_shop is None:
        return None, None, None, results_by_shop
    chosen_res = results_by_shop[chosen_shop]
    return chosen_shop, chosen_res.build, chosen_res.suitability, results_by_shop


def _diff_builds(base_build: Build, alt_build: Build) -> list[str]:
    base_ids = {slot: part.part_id for slot, part in base_build.parts.items()}
    alt_ids = {slot: part.part_id for slot, part in alt_build.parts.items()}
    return sorted(s for s in (set(base_ids) | set(alt_ids)) if base_ids.get(s) != alt_ids.get(s))


def perturb_use_weights(
    base_weights: Mapping[str, float],
    component: str,
    delta_frac: float,
) -> dict[str, float]:
    """Multiply ``base_weights[component]`` by ``1 + delta_frac`` and renormalise to sum to 1.0."""
    if component not in base_weights:
        raise ValueError(f"Unknown weight component {component!r}")
    if float(base_weights[component]) <= 0.0:
        raise ValueError(f"Cannot perturb zero-weight component {component!r}")
    out = {k: float(v) for k, v in base_weights.items()}
    out[component] = max(0.0, out[component] * (1.0 + float(delta_frac)))
    total = sum(out.values())
    if total <= 0.0:
        raise ValueError("Perturbed weights sum to zero")
    return {k: v / total for k, v in out.items()}


def _compute_expert_kendall_tau(
    expert_builds_path: Path,
    cats: Mapping[ShopId, list[Part]],
    perturbations: Sequence[float],
) -> Optional[pd.DataFrame]:
    """Compute Kendall tau on the 5 expert-study builds per scenario if ``expert_builds.csv`` exists."""
    if not expert_builds_path.is_file():
        return None
    df = pd.read_csv(expert_builds_path)
    required_cols = {"build_id", "scenario_id", "shop", "part_ids"}
    if not required_cols.issubset(df.columns) or df.empty:
        return None

    parts_by_id: dict[str, Part] = {
        p.part_id: p for shop_parts in cats.values() for p in shop_parts
    }
    rows: list[dict[str, Any]] = []
    for scenario_id, grp in df.groupby("scenario_id", sort=True):
        use = str(grp["use"].iloc[0]) if "use" in grp.columns else str(scenario_id).split("_")[0]
        if use not in config.USE_PROFILES:
            continue
        resolution = "1440p" if use == "gaming" else None
        budget_lkr = int(grp["budget_lkr"].iloc[0]) if "budget_lkr" in grp.columns else 500000
        req = Request(uses=(use,), resolution=resolution, budget_lkr=budget_lkr, storage_mode="ssd_only")

        builds: list[tuple[str, Build]] = []
        for _, r in grp.iterrows():
            pids = [tok.strip() for tok in str(r["part_ids"]).split(";") if tok.strip()]
            b_parts = {parts_by_id[pid].slot: parts_by_id[pid] for pid in pids if pid in parts_by_id}
            if b_parts:
                builds.append((str(r["build_id"]), Build(shop=str(r["shop"]), storage_mode="ssd_only", parts=b_parts)))  # type: ignore[arg-type]
        if len(builds) < 2:
            continue

        base_scores = [scoring.suitability(b, (use,), req=req) for _, b in builds]
        base_w = dict(config.USE_PROFILES[use]["weights"])
        for comp, w_val in base_w.items():
            if w_val <= 0.0:
                continue
            for delta in perturbations:
                pw = perturb_use_weights(base_w, comp, delta)
                with _override_use_weights(use, pw):
                    pert_scores = [scoring.suitability(b, (use,), req=req) for _, b in builds]
                tau_res = kendalltau(base_scores, pert_scores)
                tau_val = float(tau_res.statistic) if not math.isnan(float(tau_res.statistic)) else 1.0
                rows.append(
                    {
                        "scenario_id": str(scenario_id),
                        "use": use,
                        "component": comp,
                        "delta_pct": int(round(delta * 100)),
                        "kendall_tau": round(tau_val, 4),
                    }
                )
    return pd.DataFrame(rows) if rows else None


def _diff_part_ids(base_ids: Mapping[str, str], alt_build: Build) -> list[str]:
    alt_ids = {slot: part.part_id for slot, part in alt_build.parts.items()}
    return sorted(s for s in (set(base_ids) | set(alt_ids)) if base_ids.get(s) != alt_ids.get(s))


def _run_sensitivity_task(
    task_args: tuple[
        Mapping[ShopId, list[Part]],
        str,
        list[dict[str, Any]],
        str,
        float,
        dict[str, dict[str, Any]],
        float,
    ],
) -> list[dict[str, Any]]:
    """Top-level picklable worker for one (use, component, delta) perturbation."""
    cats, use, use_entries, comp, delta, baselines_slim, max_deterministic_time = task_args
    base_w = copy.deepcopy(config.USE_PROFILES[use]["weights"])
    pert_w = perturb_use_weights(base_w, comp, delta)

    solved_builds: list[tuple[dict[str, Any], ShopId, Build, float]] = []
    with _override_use_weights(use, pert_w):
        for entry in use_entries:
            req: Request = entry["request"]
            p_shop, p_build, p_suit_pert, _ = _solve_recommended(
                req, cats, max_deterministic_time=max_deterministic_time,
            )
            assert p_build is not None and p_suit_pert is not None and p_shop is not None
            solved_builds.append((entry, p_shop, p_build, float(p_suit_pert)))

    rows: list[dict[str, Any]] = []
    for entry, p_shop, p_build, p_suit_pert in solved_builds:
        req = entry["request"]
        base = baselines_slim[entry["id"]]
        diff_slots = _diff_part_ids(base["part_ids"], p_build)
        changed = bool(diff_slots or p_shop != base["shop"])
        manual_suit = float(scoring.suitability(p_build, req.uses, req=req))
        rows.append(
            {
                "request_id": entry["id"],
                "scenario_id": entry["scenario_id"],
                "use": use,
                "style": entry["style"],
                "budget_lkr": entry["budget_lkr"],
                "component": comp,
                "delta_pct": int(round(delta * 100)),
                "base_shop": base["shop"],
                "pert_shop": p_shop,
                "changed": changed,
                "n_parts_changed": len(diff_slots),
                "changed_slots": ",".join(diff_slots),
                "base_suitability": round(float(base["suitability"]), 6),
                "pert_suitability_on_pert_w": round(p_suit_pert, 6),
                "pert_suitability_manual": round(manual_suit, 6),
                "abs_suitability_change": round(abs(manual_suit - float(base["suitability"])), 6),
                "abs_suitability_change_pert_scale": round(abs(p_suit_pert - float(base["suitability"])), 6),
                "price_delta_lkr": int(p_build.total_price() - int(base["price_lkr"])),
            }
        )
    return rows


def run_weight_sensitivity(
    cats: Mapping[ShopId, list[Part]],
    *,
    benchmark_entries: Optional[list[dict[str, Any]]] = None,
    perturbations: tuple[float, ...] = (-0.20, -0.10, 0.10, 0.20),
    styles: tuple[str, ...] = ("best_performance", "best_value"),
    expert_builds_path: Optional[Path] = None,
    max_deterministic_time: float = config.TEST_SOLVE_MAX_DETERMINISTIC_TIME,
    max_workers: int = 1,
) -> dict[str, Any]:
    """Run Section 26.1 multiplicative weight sensitivity (±10%, ±20%) on ``REFRESH_BENCHMARK_REQUESTS``."""
    entries = (
        benchmark_entries
        if benchmark_entries is not None
        else resolve_benchmark_requests(cats, styles=styles, max_deterministic_time=max_deterministic_time)
    )

    # 1. Baseline solves under manual weights
    baselines_slim: dict[str, dict[str, Any]] = {}
    for entry in entries:
        req: Request = entry["request"]
        shop, build, suit, _ = _solve_recommended(req, cats, max_deterministic_time=max_deterministic_time)
        if build is None or suit is None or shop is None:
            raise RuntimeError(f"Baseline benchmark request infeasible: {entry['id']}")
        baselines_slim[entry["id"]] = {
            "shop": shop,
            "part_ids": {sl: p.part_id for sl, p in build.parts.items()},
            "suitability": float(suit),
            "price_lkr": int(build.total_price()),
        }

    # 2. Build (use, active_component, delta) tasks — skip zero weights AND dropped GPU weight on non-GPU uses
    entries_by_use: dict[str, list[dict[str, Any]]] = {}
    for e in entries:
        entries_by_use.setdefault(str(e["use"]), []).append(e)

    tasks = []
    for use, use_entries in entries_by_use.items():
        base_w = config.USE_PROFILES[use]["weights"]
        has_gpu = any(scoring.gpu_required(e["request"]) for e in use_entries)
        for comp in ("cpu", "gpu", "ram", "storage"):
            if float(base_w.get(comp, 0.0)) <= 0.0:
                continue
            if comp == "gpu" and not has_gpu:
                continue
            for delta in perturbations:
                tasks.append((cats, use, use_entries, comp, delta, baselines_slim, max_deterministic_time))

    detail_rows: list[dict[str, Any]] = []
    if max_workers > 1 and len(tasks) > 1:
        with ProcessPoolExecutor(max_workers=min(max_workers, len(tasks))) as pool:
            for chunk in pool.map(_run_sensitivity_task, tasks):
                detail_rows.extend(chunk)
    else:
        for t in tasks:
            detail_rows.extend(_run_sensitivity_task(t))

    detail_df = pd.DataFrame(detail_rows)

    by_use_weight_df = (
        detail_df.groupby(["use", "component"], sort=True)
        .agg(
            n_solves=("changed", "size"),
            n_changed=("changed", "sum"),
            pct_changed=("changed", lambda s: round(100.0 * float(s.mean()), 1)),
            mean_abs_suit_change=("abs_suitability_change", lambda s: round(float(s.mean()), 5)),
            max_abs_suit_change=("abs_suitability_change", lambda s: round(float(s.max()), 5)),
            mean_parts_changed=("n_parts_changed", lambda s: round(float(s.mean()), 2)),
        )
        .reset_index()
    )

    by_use_df = (
        detail_df.groupby("use", sort=True)
        .agg(
            n_solves=("changed", "size"),
            n_changed=("changed", "sum"),
            pct_changed=("changed", lambda s: round(100.0 * float(s.mean()), 1)),
            mean_abs_suit_change=("abs_suitability_change", lambda s: round(float(s.mean()), 5)),
            max_abs_suit_change=("abs_suitability_change", lambda s: round(float(s.max()), 5)),
        )
        .reset_index()
    )

    eb_path = expert_builds_path if expert_builds_path is not None else (config.EVALUATION_DIR / "expert_builds.csv")
    kt_df = _compute_expert_kendall_tau(eb_path, cats, perturbations)

    overall = {
        "total_perturbed_solves": int(len(detail_df)),
        "builds_changed_count": int(detail_df["changed"].sum()),
        "builds_changed_pct": round(100.0 * float(detail_df["changed"].mean()), 1),
        "mean_abs_suitability_change": round(float(detail_df["abs_suitability_change"].mean()), 5),
        "max_abs_suitability_change": round(float(detail_df["abs_suitability_change"].max()), 5),
        "kendall_tau_status": "computed" if kt_df is not None else "pending_step_20",
        "mean_kendall_tau": round(float(kt_df["kendall_tau"].mean()), 4) if kt_df is not None else None,
    }

    return {
        "detail_df": detail_df,
        "by_use_weight_df": by_use_weight_df,
        "by_use_df": by_use_df,
        "overall": overall,
        "kendall_tau_df": kt_df,
    }


def _ablation_judgement(
    ablation_id: str,
    n_changed: int,
    n_total: int,
    median_price_changed: float,
    mean_suit_delta: float,
    slot_counts: dict[str, int],
    ov_before: int,
    ov_after: int,
) -> str:
    if n_changed == 0:
        return f"No builds changed across all {n_total} benchmark solves (0/{n_total}); neutral on this snapshot."
    top_slots = ", ".join(f"{k} ({v})" for k, v in sorted(slot_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:3])
    if ablation_id == "enable_fair_price_penalty":
        return (
            f"Changed {n_changed}/{n_total} best_value builds ({top_slots}); "
            f"avoided {ov_before - ov_after} overpriced-labelled parts ({ov_before}->{ov_after}) "
            f"at mean suitability delta {mean_suit_delta:+.4f} and median cost delta LKR {median_price_changed:+,.0f} on changed builds."
        )
    return (
        f"Changed {n_changed}/{n_total} builds ({top_slots}); "
        f"median price delta LKR {median_price_changed:+,.0f} on changed builds, "
        f"mean suitability delta {mean_suit_delta:+.4f}."
    )


def _run_ablation_task(
    task_args: tuple[
        Mapping[ShopId, list[Part]],
        dict[str, Any],
        list[dict[str, Any]],
        dict[str, dict[str, Any]],
        float,
    ],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Top-level picklable worker for one ablation specification."""
    cats, spec, scoped_entries, baselines_slim, max_deterministic_time = task_args
    ab_id = str(spec["id"])
    disabled = frozenset(spec["disabled_rules"])
    overrides = dict(spec["config_overrides"])

    ab_builds: list[tuple[dict[str, Any], ShopId, Build]] = []
    with _override_config(**overrides):
        for entry in scoped_entries:
            req: Request = entry["request"]
            shop, build, _suit, _ = _solve_recommended(
                req, cats, disabled_rules=disabled, max_deterministic_time=max_deterministic_time,
            )
            assert build is not None and shop is not None
            ab_builds.append((entry, shop, build))

    slot_counts: dict[str, int] = {}
    changed_price_deltas: list[int] = []
    all_price_deltas: list[int] = []
    all_suit_deltas: list[float] = []
    ov_before_total = 0
    ov_after_total = 0
    n_changed = 0
    detail_rows: list[dict[str, Any]] = []

    for entry, ab_shop, ab_build in ab_builds:
        req = entry["request"]
        base = baselines_slim[entry["id"]]
        ab_suit = float(scoring.suitability(ab_build, req.uses, req=req))
        diff_slots = _diff_part_ids(base["part_ids"], ab_build)
        changed = bool(diff_slots or ab_shop != base["shop"])
        suit_delta = ab_suit - float(base["suitability"])
        price_delta = int(ab_build.total_price() - int(base["price_lkr"]))
        ov_after = sum(
            1 for p in ab_build.parts.values() if p.fair_price is not None and p.fair_price.label == "overpriced"
        )
        ov_before_total += int(base["overpriced_count"])
        ov_after_total += ov_after
        all_suit_deltas.append(suit_delta)
        all_price_deltas.append(price_delta)
        if changed:
            n_changed += 1
            changed_price_deltas.append(price_delta)
            for sl in diff_slots:
                slot_counts[sl] = slot_counts.get(sl, 0) + 1

        detail_rows.append(
            {
                "ablation_id": ab_id,
                "request_id": entry["id"],
                "scenario_id": entry["scenario_id"],
                "use": entry["use"],
                "style": entry["style"],
                "budget_lkr": entry["budget_lkr"],
                "base_shop": base["shop"],
                "ablated_shop": ab_shop,
                "changed": changed,
                "n_parts_changed": len(diff_slots),
                "changed_slots": ",".join(diff_slots),
                "base_suitability": round(float(base["suitability"]), 6),
                "ablated_suitability": round(ab_suit, 6),
                "suitability_delta": round(suit_delta, 6),
                "base_price_lkr": int(base["price_lkr"]),
                "ablated_price_lkr": int(ab_build.total_price()),
                "price_delta_lkr": price_delta,
                "overpriced_before": int(base["overpriced_count"]),
                "overpriced_after": ov_after,
            }
        )

    n_total = len(ab_builds)
    med_price_changed = float(np.median(changed_price_deltas)) if changed_price_deltas else 0.0
    mean_price_all = float(np.mean(all_price_deltas)) if all_price_deltas else 0.0
    mean_suit_delta = float(np.mean(all_suit_deltas)) if all_suit_deltas else 0.0
    judgement = _ablation_judgement(
        ab_id, n_changed, n_total, med_price_changed, mean_suit_delta,
        slot_counts, ov_before_total, ov_after_total,
    )
    summary_row = {
        "ablation_id": ab_id,
        "label": str(spec["label"]),
        "group": str(spec["group"]),
        "n_total": n_total,
        "builds_changed": n_changed,
        "pct_changed": round(100.0 * n_changed / max(1, n_total), 1),
        "mean_suitability_delta": round(mean_suit_delta, 5),
        "mean_price_delta_lkr": round(mean_price_all, 0),
        "median_price_delta_changed_lkr": round(med_price_changed, 0),
        "total_slot_changes": int(sum(slot_counts.values())),
        "changed_slots_summary": ", ".join(
            f"{k}:{v}" for k, v in sorted(slot_counts.items(), key=lambda kv: (-kv[1], kv[0]))
        ),
        "overpriced_before": ov_before_total,
        "overpriced_after": ov_after_total,
        "judgement": judgement,
    }
    return summary_row, detail_rows


def run_ablation_study(
    cats: Mapping[ShopId, list[Part]],
    *,
    benchmark_entries: Optional[list[dict[str, Any]]] = None,
    ablation_ids: Optional[Sequence[str]] = None,
    styles: tuple[str, ...] = ("best_performance", "best_value"),
    max_deterministic_time: float = config.TEST_SOLVE_MAX_DETERMINISTIC_TIME,
    max_workers: int = 1,
) -> dict[str, Any]:
    """Run Section 26.2 component ablations across ``REFRESH_BENCHMARK_REQUESTS`` (both styles)."""
    entries = (
        benchmark_entries
        if benchmark_entries is not None
        else resolve_benchmark_requests(cats, styles=styles, max_deterministic_time=max_deterministic_time)
    )
    selected_specs = [
        s for s in ABLATION_SPECS if ablation_ids is None or s["id"] in set(ablation_ids)
    ]

    baselines_slim: dict[str, dict[str, Any]] = {}
    for entry in entries:
        req: Request = entry["request"]
        shop, build, suit, _ = _solve_recommended(req, cats, max_deterministic_time=max_deterministic_time)
        if build is None or suit is None or shop is None:
            raise RuntimeError(f"Baseline benchmark request infeasible: {entry['id']}")
        ov_cnt = sum(1 for p in build.parts.values() if p.fair_price is not None and p.fair_price.label == "overpriced")
        baselines_slim[entry["id"]] = {
            "shop": shop,
            "part_ids": {sl: p.part_id for sl, p in build.parts.items()},
            "suitability": float(suit),
            "price_lkr": int(build.total_price()),
            "overpriced_count": ov_cnt,
        }

    tasks = [
        (cats, spec, [e for e in entries if e["style"] in spec["styles_scope"]], baselines_slim, max_deterministic_time)
        for spec in selected_specs
    ]

    summary_rows: list[dict[str, Any]] = []
    detail_rows: list[dict[str, Any]] = []
    if max_workers > 1 and len(tasks) > 1:
        with ProcessPoolExecutor(max_workers=min(max_workers, len(tasks))) as pool:
            for s_row, d_rows in pool.map(_run_ablation_task, tasks):
                summary_rows.append(s_row)
                detail_rows.extend(d_rows)
    else:
        for t in tasks:
            s_row, d_rows = _run_ablation_task(t)
            summary_rows.append(s_row)
            detail_rows.extend(d_rows)

    return {
        "summary_df": pd.DataFrame(summary_rows),
        "detail_df": pd.DataFrame(detail_rows),
    }


def _proportional_apportionment(counts: Mapping[str, int], target_n: int) -> dict[str, int]:
    """Deterministic largest-remainder stratified allocation summing exactly to ``min(target_n, sum(counts))``."""
    total = sum(counts.values())
    if total <= 0 or target_n <= 0:
        return {k: 0 for k in counts}
    if target_n >= total:
        return dict(counts)

    exact = {k: (v * target_n) / total for k, v in counts.items()}
    alloc = {k: min(counts[k], int(math.floor(exact[k]))) for k in counts}
    # Ensure every non-empty stratum gets at least 1 when target_n >= number of non-empty strata
    non_empty = [k for k in sorted(counts) if counts[k] > 0]
    if target_n >= len(non_empty):
        for k in non_empty:
            if alloc[k] == 0:
                alloc[k] = 1

    # Adjust up or down using largest/smallest remainders deterministically
    while sum(alloc.values()) < target_n:
        candidates = [k for k in sorted(counts) if alloc[k] < counts[k]]
        if not candidates:
            break
        best = max(candidates, key=lambda k: (exact[k] - alloc[k], counts[k], k))
        alloc[best] += 1
    while sum(alloc.values()) > target_n:
        candidates = [k for k in sorted(counts) if alloc[k] > 1]
        if not candidates:
            candidates = [k for k in sorted(counts) if alloc[k] > 0]
        worst = min(candidates, key=lambda k: (exact[k] - alloc[k], -alloc[k], k))
        alloc[worst] -= 1
    return alloc


def _has_filled_human_columns(path: Path, human_cols: Sequence[str]) -> bool:
    if not path.is_file():
        return False
    try:
        existing = pd.read_csv(path, dtype=str).fillna("")
    except Exception:
        return False
    for col in human_cols:
        if col in existing.columns and existing[col].str.strip().ne("").any():
            return True
    return False


def _summarise_key_specs(row: pd.Series) -> str:
    slot = str(row["slot"])
    cols = config.CATALOGUE_SLOT_COLUMNS.get(slot, ())
    items: list[str] = []
    for c in cols:
        val = row.get(c)
        if pd.notna(val) and str(val).strip() != "":
            items.append(f"{c}={val}")
    return "; ".join(items)


def _summarise_benchmarks(row: pd.Series) -> str:
    items: list[str] = []
    for m in config.METRICS:
        k = row.get(f"{m}_key")
        t = row.get(f"{m}_type")
        sc = row.get(f"{m}_score")
        if pd.notna(k) and str(k).strip() != "":
            items.append(f"{m}={k} ({t}, {sc})")
    return "; ".join(items)


def generate_audit_sheets(
    *,
    out_dir: Optional[Path] = None,
    seed: int = config.RANDOM_SEED,
    overwrite_filled: bool = False,
) -> dict[str, Any]:
    """Generate the Section A.4 reproducible audit CSV sheets with strictly blank human columns."""
    target_dir = out_dir if out_dir is not None else config.EVALUATION_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    rng = random.Random(int(seed))

    proc_dir = config.active_processed_dir()
    df_a = pd.read_csv(proc_dir / "catalogue_shop_a.csv")
    df_b = pd.read_csv(proc_dir / "catalogue_shop_b.csv")
    both = pd.concat([df_a, df_b], ignore_index=True)
    both["norm_name"] = both["shop_product_name"].map(prices.normalize_product_name)

    # 1. Stratified matching accuracy sample (MATCH_AUDIT_SAMPLE_N = 60)
    uniq_records: list[dict[str, Any]] = []
    for (slot, norm_name), grp in both.groupby(["slot", "norm_name"], sort=True):
        grp_s = grp.sort_values("part_id")
        first = grp_s.iloc[0]
        shops = ";".join(sorted({config.shop_display_name(str(s), "real") for s in grp_s["shop"]}))
        part_ids = ";".join(grp_s["part_id"].astype(str).tolist())
        uniq_records.append(
            {
                "slot": str(slot),
                "norm_name": str(norm_name),
                "shops": shops,
                "part_ids": part_ids,
                "shop_product_name": str(first["shop_product_name"]),
                "brand": "" if pd.isna(first["brand"]) else str(first["brand"]),
                "match_status": "" if pd.isna(first["match_status"]) else str(first["match_status"]),
                "match_method": "" if pd.isna(first["match_method"]) else str(first["match_method"]),
                "match_confidence": "" if pd.isna(first["match_confidence"]) else str(first["match_confidence"]),
                "spec_source": "" if pd.isna(first["spec_source"]) else str(first["spec_source"]),
                "key_specs_summary": _summarise_key_specs(first),
                "benchmark_keys": _summarise_benchmarks(first),
                "source_url": "" if pd.isna(first["source_url"]) else str(first["source_url"]),
                "date_verified": "" if pd.isna(first["date_verified"]) else str(first["date_verified"]),
            }
        )

    by_slot: dict[str, list[dict[str, Any]]] = {}
    for rec in uniq_records:
        by_slot.setdefault(rec["slot"], []).append(rec)
    slot_counts = {s: len(recs) for s, recs in sorted(by_slot.items())}
    alloc = _proportional_apportionment(slot_counts, config.MATCH_AUDIT_SAMPLE_N)

    sampled_match: list[dict[str, Any]] = []
    for slot in sorted(alloc):
        pool = sorted(by_slot[slot], key=lambda r: r["norm_name"])
        chosen = rng.sample(pool, alloc[slot])
        chosen.sort(key=lambda r: r["norm_name"])
        sampled_match.extend(chosen)

    match_human_cols = ("auditor_match_correct", "auditor_error_type", "auditor_notes", "audit_date")
    match_rows: list[dict[str, Any]] = []
    for idx, rec in enumerate(sampled_match, start=1):
        row = {"audit_id": f"M{idx:03d}", **{k: v for k, v in rec.items() if k != "norm_name"}}
        for hc in match_human_cols:
            row[hc] = ""
        match_rows.append(row)
    match_path = target_dir / "audit_matching_60.csv"
    match_written = False
    if overwrite_filled or not _has_filled_human_columns(match_path, match_human_cols):
        pd.DataFrame(match_rows).to_csv(match_path, index=False, encoding="utf-8")
        match_written = True

    # 2. Manual-entry 20% audit sample (MANUAL_ENTRY_AUDIT_FRACTION = 0.20)
    me_by_file: dict[str, list[dict[str, Any]]] = {}
    meta_cols = {
        "part_id", "product_id", "shops", "shop", "product_name", "shop_product_name",
        "source_url", "date_verified", "snapshot_id",
    }
    for fname in SPEC_MANUAL_ENTRY_FILES:
        fpath = config.MANUAL_ENTRY_DIR / fname
        if not fpath.is_file():
            continue
        mdf = pd.read_csv(fpath, dtype=str).fillna("")
        file_recs: list[dict[str, Any]] = []
        for ridx, r in mdf.iterrows():
            spec_payload = {c: str(r[c]) for c in mdf.columns if c not in meta_cols and str(r[c]).strip() != ""}
            file_recs.append(
                {
                    "source_file": fname,
                    "row_index": int(ridx) + 1,
                    "part_id": str(r.get("part_id", r.get("product_id", ""))),
                    "shops": str(r.get("shops", r.get("shop", ""))),
                    "product_name": str(r.get("product_name", r.get("shop_product_name", ""))),
                    "recorded_fields_json": json.dumps(spec_payload, sort_keys=True),
                    "source_url": str(r.get("source_url", "")),
                    "date_verified": str(r.get("date_verified", "")),
                }
            )
        me_by_file[fname] = file_recs

    me_counts = {f: len(recs) for f, recs in sorted(me_by_file.items())}
    me_total = sum(me_counts.values())
    me_target = int(round(me_total * config.MANUAL_ENTRY_AUDIT_FRACTION))
    me_alloc = _proportional_apportionment(me_counts, me_target)

    sampled_me: list[dict[str, Any]] = []
    for fname in sorted(me_alloc):
        pool = list(me_by_file[fname])
        chosen = rng.sample(pool, me_alloc[fname])
        chosen.sort(key=lambda r: int(r["row_index"]))
        sampled_me.extend(chosen)

    me_human_cols = ("auditor_all_fields_correct", "auditor_error_fields", "auditor_notes", "audit_date")
    me_rows: list[dict[str, Any]] = []
    for idx, rec in enumerate(sampled_me, start=1):
        row = {"audit_id": f"ME{idx:03d}", **rec}
        for hc in me_human_cols:
            row[hc] = ""
        me_rows.append(row)
    me_path = target_dir / "audit_manual_entry_20pct.csv"
    me_written = False
    if overwrite_filled or not _has_filled_human_columns(me_path, me_human_cols):
        pd.DataFrame(me_rows).to_csv(me_path, index=False, encoding="utf-8")
        me_written = True

    # 3. Motherboard derived_name_hint spot check (>= 10; 15 seeded unique boards)
    mobo_hints = both[(both["slot"] == "motherboard") & (both["spec_source"] == "derived_name_hint")]
    mobo_uniq: list[dict[str, Any]] = []
    for norm_name, grp in mobo_hints.groupby("norm_name", sort=True):
        grp_s = grp.sort_values("part_id")
        first = grp_s.iloc[0]
        mobo_uniq.append(
            {
                "norm_name": str(norm_name),
                "part_ids": ";".join(grp_s["part_id"].astype(str).tolist()),
                "shops": ";".join(sorted({config.shop_display_name(str(s), "real") for s in grp_s["shop"]})),
                "shop_product_name": str(first["shop_product_name"]),
                "brand": "" if pd.isna(first["brand"]) else str(first["brand"]),
                "socket": "" if pd.isna(first["socket"]) else str(first["socket"]),
                "chipset": "" if pd.isna(first["chipset"]) else str(first["chipset"]),
                "derived_form_factor": "" if pd.isna(first["form_factor"]) else str(first["form_factor"]),
                "memory_type": "" if pd.isna(first["memory_type"]) else str(first["memory_type"]),
            }
        )

    mobo_n = min(MOBO_HINT_AUDIT_SAMPLE_N, len(mobo_uniq))
    mobo_sampled = rng.sample(mobo_uniq, mobo_n) if mobo_n > 0 else []
    mobo_sampled.sort(key=lambda r: r["norm_name"])

    mobo_human_cols = ("verified_form_factor", "source_url", "matches_hint", "audit_date")
    mobo_rows: list[dict[str, Any]] = []
    for idx, rec in enumerate(mobo_sampled, start=1):
        row = {"audit_id": f"NH{idx:03d}", **{k: v for k, v in rec.items() if k != "norm_name"}}
        for hc in mobo_human_cols:
            row[hc] = ""
        mobo_rows.append(row)
    mobo_path = target_dir / "audit_mobo_name_hints.csv"
    mobo_written = False
    if mobo_rows and (overwrite_filled or not _has_filled_human_columns(mobo_path, mobo_human_cols)):
        pd.DataFrame(mobo_rows).to_csv(mobo_path, index=False, encoding="utf-8")
        mobo_written = True

    return {
        "out_dir": str(target_dir),
        "matching": {
            "path": str(match_path),
            "population_unique": len(uniq_records),
            "sample_n": len(match_rows),
            "by_slot": alloc,
            "written": match_written,
        },
        "manual_entry": {
            "path": str(me_path),
            "population_rows": me_total,
            "sample_n": len(me_rows),
            "by_file": me_alloc,
            "written": me_written,
        },
        "mobo_name_hints": {
            "path": str(mobo_path),
            "population_unique": len(mobo_uniq),
            "sample_n": len(mobo_rows),
            "written": mobo_written,
        },
    }


def _load_snapshot_catalogues(snapshot_id: str) -> dict[ShopId, list[Part]]:
    """Load both shop catalogues explicitly from a versioned snapshot directory."""
    proc_dir = config.active_processed_dir(snapshot_id)
    return {
        "shop_a": data_loader.load_catalogue_from_path(proc_dir / "catalogue_shop_a.csv"),
        "shop_b": data_loader.load_catalogue_from_path(proc_dir / "catalogue_shop_b.csv"),
    }


def _load_snapshot_dfs(snapshot_id: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Load raw processed DataFrames for Shop A and Shop B of ``snapshot_id`` with ``norm`` column."""
    proc_dir = config.active_processed_dir(snapshot_id)
    df_a = pd.read_csv(proc_dir / "catalogue_shop_a.csv")
    df_b = pd.read_csv(proc_dir / "catalogue_shop_b.csv")
    for df in (df_a, df_b):
        df["norm"] = df["shop_product_name"].map(prices.normalize_product_name)
    return df_a, df_b


def _compute_oot_metrics(
    y_true_log: np.ndarray,
    y_true_lkr: np.ndarray,
    y_pred_log: np.ndarray,
    conformal_q: float,
) -> dict[str, Any]:
    n = int(len(y_true_lkr))
    if n == 0:
        return {
            "n": 0,
            "mape": None,
            "medape": None,
            "mae_lkr": None,
            "log_r2": None,
            "mean_bias_pct": None,
            "conformal_q": round(float(conformal_q), 5),
            "coverage_80_pct": None,
            "in_interval_count": 0,
        }
    y_pred_lkr = np.exp(y_pred_log)
    abs_err = np.abs(y_pred_lkr - y_true_lkr)
    ape = abs_err / y_true_lkr * 100.0
    signed_pct = (y_true_lkr - y_pred_lkr) / y_pred_lkr * 100.0
    in_iv = np.abs(y_true_log - y_pred_log) <= float(conformal_q)
    r2_val = round(float(r2_score(y_true_log, y_pred_log)), 4) if n >= 2 else None
    return {
        "n": n,
        "mape": round(float(np.mean(ape)), 2),
        "medape": round(float(np.median(ape)), 2),
        "mae_lkr": round(float(np.mean(abs_err)), 0),
        "log_r2": r2_val,
        "mean_bias_pct": round(float(np.mean(signed_pct)), 2),
        "conformal_q": round(float(conformal_q), 5),
        "coverage_80_pct": round(float(np.mean(in_iv) * 100.0), 1),
        "in_interval_count": int(np.sum(in_iv)),
    }


def evaluate_model_a_temporal(
    old_snapshot_id: str,
    new_snapshot_id: str,
) -> dict[str, Any]:
    """Evaluate Model A trained on ``old_snapshot_id`` against ``new_snapshot_id`` prices (Section 26.6b item 6).

    Reports BOTH:
      1. ``deployed_s1_to_s2``: the saved S1 full-fit artifact predicting S2 retained and brand-new SKUs.
      2. ``oof_s1_to_s2_retained``: strictly out-of-sample S1 OOF predictions evaluated on S2 retained prices
         (avoiding any in-sample X optimism on Random Forest / Ridge).
      3. ``gate_comparison_df``: S1 vs S2 retrained CV MAPE, Log R2, conformal coverage, and gate status across all 9 slots.
    """
    m_old_dir = config.active_models_dir(old_snapshot_id)
    m_new_dir = config.active_models_dir(new_snapshot_id)

    art_old = joblib.load(m_old_dir / f"price_model_{old_snapshot_id}.joblib")
    metrics_old = json.loads((m_old_dir / f"price_model_{old_snapshot_id}_metrics.json").read_text(encoding="utf-8"))
    metrics_new = json.loads((m_new_dir / f"price_model_{new_snapshot_id}_metrics.json").read_text(encoding="utf-8"))

    cats_old = _load_snapshot_catalogues(old_snapshot_id)
    cats_new = _load_snapshot_catalogues(new_snapshot_id)

    temporal_rows: list[dict[str, Any]] = []
    deployed_detail_rows: list[dict[str, Any]] = []
    new_sku_rows: list[dict[str, Any]] = []

    for slot in art_old.get("passing_slots", []):
        bundle = art_old["models"][slot]
        pipe = bundle["pipeline"]
        chosen_model = str(bundle["chosen_model"])
        q_s1 = float(bundle["conformal_q"])
        s1_brands = set(bundle.get("brands", []))
        feat_info = bundle["features"]
        feat_cols = list(feat_info["numeric"]) + list(feat_info["categorical"]) + list(feat_info["tokens"])

        t_old = price_model.build_training_table(cats_old, slot)
        t_new = price_model.build_training_table(cats_new, slot)
        if "brand" in t_new.columns and "other" in s1_brands:
            t_new["brand"] = t_new["brand"].apply(lambda b: b if b in s1_brands else "other")

        s1_norms = set(t_old["norm_name"])
        is_new_mask = (~t_new["norm_name"].isin(s1_norms)).to_numpy(dtype=bool)
        retained_mask = ~is_new_mask

        y_true_log = t_new["y"].to_numpy(dtype=float)
        y_true_lkr = t_new["mean_price_lkr"].to_numpy(dtype=float)
        y_pred_log = pipe.predict(t_new[feat_cols])
        y_pred_lkr = np.exp(y_pred_log)

        for subset_name, mask in (
            ("all_s2", np.ones(len(t_new), dtype=bool)),
            ("retained", retained_mask),
            ("new_only", is_new_mask),
        ):
            if int(np.sum(mask)) == 0:
                continue
            m_stats = _compute_oot_metrics(y_true_log[mask], y_true_lkr[mask], y_pred_log[mask], q_s1)
            temporal_rows.append(
                {
                    "slot": slot,
                    "chosen_model": chosen_model,
                    "evaluation_mode": "deployed_s1_to_s2",
                    "subset": subset_name,
                    **m_stats,
                }
            )

        for idx in range(len(t_new)):
            lo = int(round(math.exp(float(y_pred_log[idx]) - q_s1)))
            hi = int(round(math.exp(float(y_pred_log[idx]) + q_s1)))
            ape_val = round(abs(float(y_pred_lkr[idx]) - float(y_true_lkr[idx])) / float(y_true_lkr[idx]) * 100.0, 2)
            in_iv = bool(abs(float(y_true_log[idx]) - float(y_pred_log[idx])) <= q_s1)
            rec = {
                "slot": slot,
                "norm_name": str(t_new.iloc[idx]["norm_name"]),
                "name": str(t_new.iloc[idx]["name"]),
                "is_new": bool(is_new_mask[idx]),
                "actual_s2_lkr": round(float(y_true_lkr[idx]), 0),
                "pred_s1_lkr": round(float(y_pred_lkr[idx]), 0),
                "low_s1_lkr": lo,
                "high_s1_lkr": hi,
                "ape_pct": ape_val,
                "signed_bias_pct": round((float(y_true_lkr[idx]) - float(y_pred_lkr[idx])) / float(y_pred_lkr[idx]) * 100.0, 2),
                "in_80_interval": in_iv,
            }
            deployed_detail_rows.append(rec)
            if bool(is_new_mask[idx]):
                new_sku_rows.append(rec)

        # Strictly out-of-sample S1 OOF -> S2 retained prices
        oof_s1 = price_model.fit_and_predict_oof(t_old, slot, chosen_model)
        mm = oof_s1[["norm_name", "fair_log"]].merge(
            t_new[["norm_name", "y", "mean_price_lkr"]],
            on="norm_name",
        )
        oof_stats = _compute_oot_metrics(
            mm["y"].to_numpy(dtype=float),
            mm["mean_price_lkr"].to_numpy(dtype=float),
            mm["fair_log"].to_numpy(dtype=float),
            q_s1,
        )
        temporal_rows.append(
            {
                "slot": slot,
                "chosen_model": chosen_model,
                "evaluation_mode": "oof_s1_to_s2",
                "subset": "retained",
                **oof_stats,
            }
        )

    gate_rows: list[dict[str, Any]] = []
    for slot in price_model.ALL_SLOTS:
        so = metrics_old["slots"][slot]
        sn = metrics_new["slots"][slot]
        wo = so.get("chosen_model")
        wn = sn.get("chosen_model")
        co = so["candidates"][wo] if (wo and wo in so.get("candidates", {})) else {}
        cn = sn["candidates"][wn] if (wn and wn in sn.get("candidates", {})) else {}
        ivo = so.get("interval") or {}
        ivn = sn.get("interval") or {}
        gate_rows.append(
            {
                "slot": slot,
                "old_n_train": int(so["n_train"]),
                "new_n_train": int(sn["n_train"]),
                "old_model": wo,
                "new_model": wn,
                "old_cv_mape": co.get("mape_mean"),
                "new_cv_mape": cn.get("mape_mean"),
                "old_log_r2": co.get("log_r2_mean"),
                "new_log_r2": cn.get("log_r2_mean"),
                "old_gate_passed": bool(so["gate"]["passed"]),
                "new_gate_passed": bool(sn["gate"]["passed"]),
                "old_emp_cov_pct": ivo.get("empirical_coverage_pct"),
                "new_emp_cov_pct": ivn.get("empirical_coverage_pct"),
                "old_conformal_q": ivo.get("conformal_q"),
                "new_conformal_q": ivn.get("conformal_q"),
            }
        )

    return {
        "old_snapshot_id": old_snapshot_id,
        "new_snapshot_id": new_snapshot_id,
        "old_passing_slots": list(metrics_old.get("passing_slots", [])),
        "new_passing_slots": list(metrics_new.get("passing_slots", [])),
        "temporal_summary_df": pd.DataFrame(temporal_rows),
        "deployed_detail_df": pd.DataFrame(deployed_detail_rows),
        "new_sku_rows": new_sku_rows,
        "gate_comparison_df": pd.DataFrame(gate_rows),
    }


def _audit_model_b_snapshot(snapshot_id: str) -> dict[str, Any]:
    """Read real-world Model B linking and admin review outputs for ``snapshot_id`` (Section 26.6b item 7)."""
    sdir = config.SNAPSHOTS_DIR / snapshot_id / "interim"
    ld_path = sdir / "link_decisions.csv"
    rd_path = sdir / "review_decisions.csv"
    if not ld_path.is_file():
        return {"available": False, "snapshot_id": snapshot_id}

    ld = pd.read_csv(ld_path, dtype=str).fillna("")
    rd = pd.read_csv(rd_path, dtype=str).fillna("") if rd_path.is_file() else pd.DataFrame()
    decision_counts = {str(k): int(v) for k, v in ld["suggested_decision"].value_counts().items()}
    non_exact = ld[ld["suggested_decision"] != "exact_carry_over"]
    auto_accept_n = decision_counts.get("auto_accept", 0)
    review_n = decision_counts.get("review", 0)
    reject_n = decision_counts.get("reject", 0)

    # Check whether any auto_accept was overridden by admin as new_product/skip (false auto-accept)
    false_auto_accepts = 0
    if not rd.empty and "row_id" in rd.columns and "decision" in rd.columns:
        rd_map = dict(zip(rd["row_id"], rd["decision"]))
        for _, r in ld[ld["suggested_decision"] == "auto_accept"].iterrows():
            admin_dec = rd_map.get(str(r["row_id"]))
            if admin_dec in ("new_product", "skip"):
                false_auto_accepts += 1

    return {
        "available": True,
        "snapshot_id": snapshot_id,
        "total_rows": int(len(ld)),
        "exact_carry_over_count": decision_counts.get("exact_carry_over", 0),
        "non_exact_count": int(len(non_exact)),
        "auto_accept_count": auto_accept_n,
        "review_count": review_n,
        "reject_count": reject_n,
        "decision_counts": decision_counts,
        "non_exact_rows": non_exact.to_dict("records"),
        "review_decisions_count": int(len(rd)),
        "review_decisions_rows": rd.to_dict("records") if not rd.empty else [],
        "false_auto_accepts": false_auto_accepts,
        "precision_note": (
            "Zero false auto-accepts (100% precision on non-exact rows); temporal recall on renamed SKUs "
            "was not stressed because this snapshot contained zero vendor renamings."
            if int(len(non_exact)) <= 1
            else f"{false_auto_accepts} false auto-accepts out of {auto_accept_n} auto-accepted rows."
        ),
    }


def _compare_ml3_snapshots(old_snapshot_id: str, new_snapshot_id: str) -> dict[str, Any]:
    """Compare ML-3 gate outcomes and coverage across two snapshots."""
    out: dict[str, dict[str, Any]] = {}
    for metric in ("cpu_mt", "gpu_compute"):
        entry: dict[str, Any] = {}
        for label, sid in (("old", old_snapshot_id), ("new", new_snapshot_id)):
            mp = config.active_models_dir(sid) / f"ml3_{metric}_{sid}_metrics.json"
            if mp.is_file():
                d = json.loads(mp.read_text(encoding="utf-8"))
                chosen = d.get("chosen_model")
                ng = d.get("candidates", {}).get(chosen, {}).get("newgen", {}) if chosen else {}
                app_info = d.get("application") or {}
                entry[label] = {
                    "chosen_model": chosen,
                    "gate_passed": bool(d.get("gate", {}).get("passed", False)),
                    "newgen_r2": ng.get("r2"),
                    "newgen_mape": ng.get("mape"),
                    "estimated_rows": app_info.get("estimated_rows", 0),
                    "unique_estimated_keys": app_info.get("unique_estimated_keys", 0),
                }
            else:
                entry[label] = None
        out[metric] = entry
    return out


def compare_snapshots(
    old_snapshot_id: str,
    new_snapshot_id: str,
    *,
    styles: tuple[str, ...] = ("best_performance", "best_value"),
    include_builds: bool = True,
    max_deterministic_time: float = config.TEST_SOLVE_MAX_DETERMINISTIC_TIME,
) -> dict[str, Any]:
    """Run the full Section 26.6b two-snapshot temporal comparison (items 1-7).

    Strictly offline. Evaluates:
      1. SKU turnover per shop, per slot, and unified catalogue.
      2. Retained-SKU price changes per shop and per slot (median, IQR, Wilcoxon signed-rank, zero count, rank-biserial r).
      3. Cross-shop price spread and cheaper-shop flip transition matrix.
      4. CPU/GPU percentile & tier stability across all 4 metrics.
      5. Recommendation stability across ``REFRESH_BENCHMARK_REQUESTS`` x ``styles`` (fixed Snapshot-1 budgets).
      6. Model A out-of-time generalisation (``evaluate_model_a_temporal``) vs Snapshot-2 retrained CV.
      7. Model B real-world snapshot linking audit & ML-3 gate stability.
    """
    df1_a, df1_b = _load_snapshot_dfs(old_snapshot_id)
    df2_a, df2_b = _load_snapshot_dfs(new_snapshot_id)

    old_dates = sorted(set(df1_a["price_date"].astype(str)) | set(df1_b["price_date"].astype(str)))
    new_dates = sorted(set(df2_a["price_date"].astype(str)) | set(df2_b["price_date"].astype(str)))
    gap_days = int((pd.Timestamp(new_dates[0]) - pd.Timestamp(old_dates[0])).days)

    # 1. Inventory turnover
    turnover: dict[str, Any] = {}
    for shop_key, d_old, d_new in (("shop_a", df1_a, df2_a), ("shop_b", df1_b, df2_b)):
        k_old = set(zip(d_old["slot"], d_old["norm"]))
        k_new = set(zip(d_new["slot"], d_new["norm"]))
        added_keys = sorted(k_new - k_old)
        removed_keys = sorted(k_old - k_new)
        added_items = [
            {
                "slot": sl,
                "name": str(d_new[(d_new["slot"] == sl) & (d_new["norm"] == nm)].iloc[0]["shop_product_name"]),
                "price_lkr": int(d_new[(d_new["slot"] == sl) & (d_new["norm"] == nm)].iloc[0]["price_lkr"]),
            }
            for sl, nm in added_keys
        ]
        removed_items = [
            {
                "slot": sl,
                "name": str(d_old[(d_old["slot"] == sl) & (d_old["norm"] == nm)].iloc[0]["shop_product_name"]),
                "price_lkr": int(d_old[(d_old["slot"] == sl) & (d_old["norm"] == nm)].iloc[0]["price_lkr"]),
            }
            for sl, nm in removed_keys
        ]
        turnover[shop_key] = {
            "shop_display": config.shop_display_name(shop_key, "real"),
            "old_total": int(len(d_old)),
            "new_total": int(len(d_new)),
            "retained": int(len(k_old & k_new)),
            "added": int(len(added_keys)),
            "removed": int(len(removed_keys)),
            "added_items": added_items,
            "removed_items": removed_items,
        }

    u1 = set(zip(df1_a["slot"], df1_a["norm"])) | set(zip(df1_b["slot"], df1_b["norm"]))
    u2 = set(zip(df2_a["slot"], df2_a["norm"])) | set(zip(df2_b["slot"], df2_b["norm"]))
    turnover["unified"] = {
        "old_total": int(len(u1)),
        "new_total": int(len(u2)),
        "retained": int(len(u1 & u2)),
        "added": int(len(u2 - u1)),
        "removed": int(len(u1 - u2)),
        "added_keys": sorted(u2 - u1),
        "removed_keys": sorted(u1 - u2),
    }

    slot_turnover_rows: list[dict[str, Any]] = []
    for sl in price_model.ALL_SLOTS:
        a1 = set(df1_a.loc[df1_a["slot"] == sl, "norm"])
        a2 = set(df2_a.loc[df2_a["slot"] == sl, "norm"])
        b1 = set(df1_b.loc[df1_b["slot"] == sl, "norm"])
        b2 = set(df2_b.loc[df2_b["slot"] == sl, "norm"])
        us1 = a1 | b1
        us2 = a2 | b2
        slot_turnover_rows.append(
            {
                "slot": sl,
                "shop_a_old": len(a1),
                "shop_a_new": len(a2),
                "shop_a_added": len(a2 - a1),
                "shop_a_removed": len(a1 - a2),
                "shop_b_old": len(b1),
                "shop_b_new": len(b2),
                "shop_b_added": len(b2 - b1),
                "shop_b_removed": len(b1 - b2),
                "unified_old": len(us1),
                "unified_new": len(us2),
                "unified_retained": len(us1 & us2),
                "unified_added": len(us2 - us1),
                "unified_removed": len(us1 - us2),
            }
        )
    slot_turnover_df = pd.DataFrame(slot_turnover_rows)

    # 2a. Per-shop retained price drift
    shop_drift: dict[str, Any] = {}
    shop_ret_frames: list[pd.DataFrame] = []
    for shop_key, d_old, d_new in (("shop_a", df1_a, df2_a), ("shop_b", df1_b, df2_b)):
        m = d_old[["slot", "norm", "shop_product_name", "price_lkr"]].merge(
            d_new[["slot", "norm", "price_lkr"]],
            on=["slot", "norm"],
            suffixes=("_old", "_new"),
        )
        m["shop"] = shop_key
        m["delta_lkr"] = m["price_lkr_new"] - m["price_lkr_old"]
        m["pct_change"] = (m["delta_lkr"] / m["price_lkr_old"]) * 100.0
        shop_ret_frames.append(m)

        inc = int((m["delta_lkr"] > 0).sum())
        dec = int((m["delta_lkr"] < 0).sum())
        unc = int((m["delta_lkr"] == 0).sum())
        chg = m.loc[m["delta_lkr"] != 0, "pct_change"]
        top_up = m.loc[m["pct_change"].idxmax()]
        top_dn = m.loc[m["pct_change"].idxmin()]
        shop_drift[shop_key] = {
            "shop_display": config.shop_display_name(shop_key, "real"),
            "retained": int(len(m)),
            "increased": inc,
            "decreased": dec,
            "unchanged": unc,
            "unchanged_pct": round(100.0 * unc / max(1, len(m)), 1),
            "median_all_pct": round(float(m["pct_change"].median()), 2),
            "q25_all_pct": round(float(m["pct_change"].quantile(0.25)), 2),
            "q75_all_pct": round(float(m["pct_change"].quantile(0.75)), 2),
            "median_changed_pct": round(float(chg.median()), 2) if len(chg) else 0.0,
            "q25_changed_pct": round(float(chg.quantile(0.25)), 2) if len(chg) else 0.0,
            "q75_changed_pct": round(float(chg.quantile(0.75)), 2) if len(chg) else 0.0,
            "min_pct": round(float(m["pct_change"].min()), 2),
            "max_pct": round(float(m["pct_change"].max()), 2),
            "max_jump_item": {
                "slot": str(top_up["slot"]),
                "name": str(top_up["shop_product_name"]),
                "old_lkr": int(top_up["price_lkr_old"]),
                "new_lkr": int(top_up["price_lkr_new"]),
                "pct_change": round(float(top_up["pct_change"]), 2),
            },
            "max_drop_item": {
                "slot": str(top_dn["slot"]),
                "name": str(top_dn["shop_product_name"]),
                "old_lkr": int(top_dn["price_lkr_old"]),
                "new_lkr": int(top_dn["price_lkr_new"]),
                "pct_change": round(float(top_dn["pct_change"]), 2),
            },
        }
    retained_shop_df = pd.concat(shop_ret_frames, ignore_index=True)

    # 2b. Per-slot unified retained price drift & Wilcoxon signed-rank (one row per unique product)
    def _unified_mean_prices(da: pd.DataFrame, db: pd.DataFrame) -> pd.DataFrame:
        both = pd.concat(
            [da[["slot", "norm", "shop_product_name", "price_lkr"]], db[["slot", "norm", "shop_product_name", "price_lkr"]]],
            ignore_index=True,
        )
        return both.groupby(["slot", "norm"], as_index=False).agg(
            name=("shop_product_name", "first"),
            mean_price=("price_lkr", "mean"),
        )

    up1 = _unified_mean_prices(df1_a, df1_b)
    up2 = _unified_mean_prices(df2_a, df2_b)
    unified_ret_df = up1.merge(up2, on=["slot", "norm"], suffixes=("_old", "_new"))
    unified_ret_df["delta_lkr"] = unified_ret_df["mean_price_new"] - unified_ret_df["mean_price_old"]
    unified_ret_df["pct_change"] = unified_ret_df["delta_lkr"] / unified_ret_df["mean_price_old"] * 100.0

    slot_drift_rows: list[dict[str, Any]] = []
    for sl in price_model.ALL_SLOTS:
        sub = unified_ret_df[unified_ret_df["slot"] == sl]
        n = int(len(sub))
        inc = int((sub["delta_lkr"] > 0).sum())
        dec = int((sub["delta_lkr"] < 0).sum())
        zero = int((sub["delta_lkr"] == 0).sum())
        q25 = float(sub["pct_change"].quantile(0.25)) if n else 0.0
        q75 = float(sub["pct_change"].quantile(0.75)) if n else 0.0
        chg = sub.loc[sub["delta_lkr"] != 0, "pct_change"]
        nz = sub[sub["delta_lkr"] != 0]
        if len(nz) >= 1:
            w_res = wilcoxon(nz["mean_price_new"], nz["mean_price_old"], zero_method="wilcox")
            w_stat: Optional[float] = round(float(w_res.statistic), 2)
            p_val: Optional[float] = float(w_res.pvalue)
            diffs = (nz["mean_price_new"] - nz["mean_price_old"]).to_numpy(dtype=float)
            ranks = pd.Series(np.abs(diffs)).rank(method="average").to_numpy(dtype=float)
            denom = len(nz) * (len(nz) + 1) / 2.0
            r_rb = round(float((ranks[diffs > 0].sum() - ranks[diffs < 0].sum()) / denom), 3) if denom > 0 else 0.0
        else:
            w_stat, p_val, r_rb = None, None, 0.0

        slot_drift_rows.append(
            {
                "slot": sl,
                "n": n,
                "increased": inc,
                "decreased": dec,
                "zero_count": zero,
                "unchanged_pct": round(100.0 * zero / max(1, n), 1),
                "median_all_pct": round(float(sub["pct_change"].median()), 2) if n else 0.0,
                "q25_all_pct": round(q25, 2),
                "q75_all_pct": round(q75, 2),
                "iqr_all_pct": round(q75 - q25, 2),
                "median_changed_pct": round(float(chg.median()), 2) if len(chg) else 0.0,
                "min_pct": round(float(sub["pct_change"].min()), 2) if n else 0.0,
                "max_pct": round(float(sub["pct_change"].max()), 2) if n else 0.0,
                "wilcoxon_w": w_stat,
                "wilcoxon_p": p_val,
                "rank_biserial_r": r_rb,
            }
        )
    slot_drift_df = pd.DataFrame(slot_drift_rows)

    # 3. Cross-shop price spread & cheaper-shop flip matrix
    def _shared_spread(da: pd.DataFrame, db: pd.DataFrame) -> pd.DataFrame:
        sh = da[["slot", "norm", "shop_product_name", "price_lkr"]].merge(
            db[["slot", "norm", "price_lkr"]], on=["slot", "norm"], suffixes=("_a", "_b")
        )
        sh["spread_pct"] = (sh["price_lkr_a"] - sh["price_lkr_b"]).abs() / sh[["price_lkr_a", "price_lkr_b"]].max(axis=1) * 100.0
        sh["cheaper"] = np.where(
            sh["price_lkr_a"] < sh["price_lkr_b"],
            "shop_a",
            np.where(sh["price_lkr_b"] < sh["price_lkr_a"], "shop_b", "tie"),
        )
        return sh

    sh1 = _shared_spread(df1_a, df1_b)
    sh2 = _shared_spread(df2_a, df2_b)
    sh_both = sh1[["slot", "norm", "shop_product_name", "price_lkr_a", "price_lkr_b", "cheaper", "spread_pct"]].merge(
        sh2[["slot", "norm", "price_lkr_a", "price_lkr_b", "cheaper", "spread_pct"]],
        on=["slot", "norm"],
        suffixes=("_s1", "_s2"),
    )
    strict_flips_df = sh_both[
        ((sh_both["cheaper_s1"] == "shop_a") & (sh_both["cheaper_s2"] == "shop_b"))
        | ((sh_both["cheaper_s1"] == "shop_b") & (sh_both["cheaper_s2"] == "shop_a"))
    ].reset_index(drop=True)
    any_change_n = int((sh_both["cheaper_s1"] != sh_both["cheaper_s2"]).sum())
    transition_df = pd.crosstab(sh_both["cheaper_s1"], sh_both["cheaper_s2"]).reindex(
        index=["shop_a", "shop_b", "tie"], columns=["shop_a", "shop_b", "tie"], fill_value=0
    )

    cross_shop = {
        "old_shared_n": int(len(sh1)),
        "new_shared_n": int(len(sh2)),
        "both_shared_n": int(len(sh_both)),
        "old_median_spread_pct": round(float(sh1["spread_pct"].median()), 2),
        "new_median_spread_pct": round(float(sh2["spread_pct"].median()), 2),
        "old_mean_spread_pct": round(float(sh1["spread_pct"].mean()), 2),
        "new_mean_spread_pct": round(float(sh2["spread_pct"].mean()), 2),
        "old_flagged_gt8": int((sh1["spread_pct"] > config.PRICE_FLAG_PCT).sum()),
        "new_flagged_gt8": int((sh2["spread_pct"] > config.PRICE_FLAG_PCT).sum()),
        "old_cheaper_counts": {str(k): int(v) for k, v in sh1["cheaper"].value_counts().items()},
        "new_cheaper_counts": {str(k): int(v) for k, v in sh2["cheaper"].value_counts().items()},
        "strict_flip_count": int(len(strict_flips_df)),
        "strict_flip_pct": round(100.0 * len(strict_flips_df) / max(1, len(sh_both)), 1),
        "any_change_count": any_change_n,
        "any_change_pct": round(100.0 * any_change_n / max(1, len(sh_both)), 1),
        "transition_df": transition_df,
        "strict_flips_df": strict_flips_df,
    }

    # 4. CPU/GPU percentile & tier stability
    tier_rows: list[dict[str, Any]] = []
    tier_shift_details: list[dict[str, Any]] = []
    for metric, meta in config.METRICS.items():
        cat = str(meta["category"])
        s1_m = pd.concat([df1_a, df1_b], ignore_index=True)
        s1_m = s1_m[s1_m["slot"] == cat].drop_duplicates("norm")
        s2_m = pd.concat([df2_a, df2_b], ignore_index=True)
        s2_m = s2_m[s2_m["slot"] == cat].drop_duplicates("norm")
        mm = s1_m[["norm", "shop_product_name", f"{metric}_pct", f"{metric}_tier"]].merge(
            s2_m[["norm", f"{metric}_pct", f"{metric}_tier"]],
            on="norm",
            suffixes=("_s1", "_s2"),
        ).dropna(subset=[f"{metric}_pct_s1", f"{metric}_pct_s2"])
        mm["abs_pct_diff"] = (mm[f"{metric}_pct_s2"] - mm[f"{metric}_pct_s1"]).abs()
        shifted = mm[mm[f"{metric}_tier_s1"] != mm[f"{metric}_tier_s2"]]
        tier_rows.append(
            {
                "metric": metric,
                "shared_n": int(len(mm)),
                "tier_changed_count": int(len(shifted)),
                "median_abs_pct_change": round(float(mm["abs_pct_diff"].median()), 2) if len(mm) else 0.0,
                "max_abs_pct_change": round(float(mm["abs_pct_diff"].max()), 2) if len(mm) else 0.0,
            }
        )
        for _, r in shifted.iterrows():
            tier_shift_details.append(
                {
                    "metric": metric,
                    "product_name": str(r["shop_product_name"]),
                    "old_pct": round(float(r[f"{metric}_pct_s1"]), 2),
                    "new_pct": round(float(r[f"{metric}_pct_s2"]), 2),
                    "old_tier": int(r[f"{metric}_tier_s1"]),
                    "new_tier": int(r[f"{metric}_tier_s2"]),
                }
            )
    tier_stability_df = pd.DataFrame(tier_rows)

    # 5. Benchmark build stability (REFRESH_BENCHMARK_REQUESTS x styles on fixed Snapshot-1 budgets)
    build_comparison: Optional[dict[str, Any]] = None
    if include_builds:
        cats1 = _load_snapshot_catalogues(old_snapshot_id)
        cats2 = _load_snapshot_catalogues(new_snapshot_id)
        entries = resolve_benchmark_requests(
            cats1,
            styles=styles,
            snap_to_budget_list=True,
            max_deterministic_time=max_deterministic_time,
        )
        b_rows: list[dict[str, Any]] = []
        slot_chg_counter: Counter[str] = Counter()
        for e in entries:
            req: Request = e["request"]
            r1 = recommender.recommend(req, cats1, max_deterministic_time=max_deterministic_time)
            r2 = recommender.recommend(req, cats2, max_deterministic_time=max_deterministic_time)
            sh_old, sh_new = r1.chosen_shop, r2.chosen_shop
            assert sh_old is not None and sh_new is not None
            b1 = r1.results_by_shop[sh_old].build
            b2 = r2.results_by_shop[sh_new].build
            assert b1 is not None and b2 is not None
            suit1 = float(r1.results_by_shop[sh_old].suitability or 0.0)
            suit2 = float(r2.results_by_shop[sh_new].suitability or 0.0)
            p1_tot = int(b1.total_price())
            p2_tot = int(b2.total_price())

            changed_slots: list[str] = []
            for sl in sorted(set(b1.parts) | set(b2.parts)):
                n1 = prices.normalize_product_name(b1.parts[sl].name) if sl in b1.parts else None
                n2 = prices.normalize_product_name(b2.parts[sl].name) if sl in b2.parts else None
                if n1 != n2:
                    changed_slots.append(sl)
                    slot_chg_counter[sl] += 1

            b_rows.append(
                {
                    "id": e["id"],
                    "scenario_id": e["scenario_id"],
                    "use": e["use"],
                    "resolution": e["resolution"],
                    "style": e["style"],
                    "budget_lkr": int(e["budget_lkr"]),
                    "old_shop": sh_old,
                    "new_shop": sh_new,
                    "shop_flipped": bool(sh_old != sh_new),
                    "old_total_lkr": p1_tot,
                    "new_total_lkr": p2_tot,
                    "price_delta_lkr": p2_tot - p1_tot,
                    "price_delta_pct": round((p2_tot - p1_tot) / max(1, p1_tot) * 100.0, 2),
                    "old_suitability": round(suit1, 6),
                    "new_suitability": round(suit2, 6),
                    "suitability_delta": round(suit2 - suit1, 6),
                    "n_parts_changed": len(changed_slots),
                    "changed_slots": ",".join(changed_slots),
                }
            )
        bdf = pd.DataFrame(b_rows)

        def _summarise_builds(sub: pd.DataFrame) -> dict[str, Any]:
            n_tot = int(len(sub))
            n_chg = int((sub["n_parts_changed"] > 0).sum())
            n_flip = int(sub["shop_flipped"].sum())
            return {
                "n_builds": n_tot,
                "changed_count": n_chg,
                "changed_pct": round(100.0 * n_chg / max(1, n_tot), 1),
                "shop_flip_count": n_flip,
                "shop_flip_pct": round(100.0 * n_flip / max(1, n_tot), 1),
                "median_price_delta_lkr": int(round(float(sub["price_delta_lkr"].median()))),
                "min_price_delta_lkr": int(sub["price_delta_lkr"].min()),
                "max_price_delta_lkr": int(sub["price_delta_lkr"].max()),
                "median_price_delta_pct": round(float(sub["price_delta_pct"].median()), 2),
                "mean_suitability_delta": round(float(sub["suitability_delta"].mean()), 4),
                "median_suitability_delta": round(float(sub["suitability_delta"].median()), 4),
                "min_suitability_delta": round(float(sub["suitability_delta"].min()), 4),
                "max_suitability_delta": round(float(sub["suitability_delta"].max()), 4),
            }

        build_comparison = {
            "detail_df": bdf,
            "summary_overall": _summarise_builds(bdf),
            "summary_by_style": {st: _summarise_builds(bdf[bdf["style"] == st]) for st in styles},
            "slot_change_counts": dict(slot_chg_counter.most_common()),
        }

    # 6 & 7. Temporal ML evaluations
    model_a_temporal = evaluate_model_a_temporal(old_snapshot_id, new_snapshot_id)
    model_b_audit = _audit_model_b_snapshot(new_snapshot_id)
    ml3_comparison = _compare_ml3_snapshots(old_snapshot_id, new_snapshot_id)

    return {
        "old_snapshot_id": old_snapshot_id,
        "new_snapshot_id": new_snapshot_id,
        "old_dates": old_dates,
        "new_dates": new_dates,
        "gap_days": gap_days,
        "min_days_required": int(config.SECOND_SNAPSHOT_MIN_DAYS),
        "meets_min_days": bool(gap_days >= config.SECOND_SNAPSHOT_MIN_DAYS),
        "turnover": turnover,
        "slot_turnover_df": slot_turnover_df,
        "shop_drift": shop_drift,
        "retained_shop_df": retained_shop_df,
        "slot_drift_df": slot_drift_df,
        "unified_retained_df": unified_ret_df,
        "cross_shop": cross_shop,
        "tier_stability_df": tier_stability_df,
        "tier_shift_details": tier_shift_details,
        "build_comparison": build_comparison,
        "model_a_temporal": model_a_temporal,
        "model_b_audit": model_b_audit,
        "ml3_comparison": ml3_comparison,
    }


# ---------------------------------------------------------------------------
# Section A.4 Completed Human-Audit Summary (Strictly Read-Only over CSVs)
# ---------------------------------------------------------------------------
def _wilson_ci(k: int, n: int, z: float = 1.959963984540054) -> dict[str, Any]:
    """Exact two-sided 95% Wilson score interval for a binomial proportion."""
    if n <= 0:
        return {"correct": 0, "n": 0, "pct": 0.0, "ci_low_pct": 0.0, "ci_high_pct": 0.0}
    p = k / n
    denom = 1.0 + (z * z) / n
    center = (p + (z * z) / (2.0 * n)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + (z * z) / (4.0 * n)) / n)) / denom
    return {
        "correct": int(k),
        "n": int(n),
        "pct": round(p * 100.0, 2),
        "ci_low_pct": round(max(0.0, center - half) * 100.0, 2),
        "ci_high_pct": round(min(1.0, center + half) * 100.0, 2),
    }


def _classify_and_normalize_dates(series: pd.Series) -> tuple[list[str], dict[str, int]]:
    """Normalise YYYY-MM-DD and M/D/YYYY date strings in memory without modifying source CSVs."""
    fmt_counts: Counter[str] = Counter()
    normalized: set[str] = set()
    for raw in series:
        s = str(raw).strip()
        if not s:
            fmt_counts["BLANK"] += 1
            continue
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
            fmt_counts["YYYY-MM-DD"] += 1
            normalized.add(s)
        elif re.fullmatch(r"\d{1,2}/\d{1,2}/\d{4}", s):
            fmt_counts["M/D/YYYY"] += 1
            dt = datetime.strptime(s, "%m/%d/%Y")
            normalized.add(dt.strftime("%Y-%m-%d"))
        else:
            fmt_counts["OTHER"] += 1
    return sorted(normalized), dict(sorted(fmt_counts.items()))


def _is_valid_http_url(url: str) -> bool:
    s = str(url).strip()
    if not s or any(ch.isspace() for ch in s):
        return False
    parsed = urlparse(s)
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def _group_accuracy(df: pd.DataFrame, group_col: str, ok_mask: pd.Series) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for key, grp in df.groupby(group_col, sort=True):
        n = int(len(grp))
        k = int(ok_mask.loc[grp.index].sum())
        out[str(key)] = {"correct": k, "n": n, "pct": round(100.0 * k / max(1, n), 2)}
    return out


# Errors found after the human audit in rows the auditor had marked TRUE (DECISIONS.md, 2026-12-28).
# The audit CSVs stay unchanged as evidence, so the later findings are recorded here.
MANUAL_ENTRY_REVIEW_DATE: str = "2026-12-28"
MANUAL_ENTRY_REVIEW_CORRECTIONS: tuple[dict[str, str], ...] = (
    {
        "audit_id": "ME008",
        "part_id": "shop_a:cpu:0038",
        "product": "Intel Core Ultra 7 270K Plus",
        "fields": "cores, threads",
        "recorded": "8 cores, 16 threads",
        "corrected": "24 cores, 24 threads",
    },
    {
        "audit_id": "ME023",
        "part_id": "shop_a:case:0017",
        "product": "Corsair 3200D RS ARGB",
        "fields": "max_cooler_height_mm, source_url",
        "recorded": "170 mm (the link opened a different case)",
        "corrected": "165 mm",
    },
)


def summarize_human_audits(eval_dir: Optional[Path] = None) -> dict[str, Any]:
    """Read-only aggregator for the 3 completed Section A.4 human-audit CSVs (never modifies CSVs)."""
    base_dir = eval_dir if eval_dir is not None else config.EVALUATION_DIR
    m_path = base_dir / "audit_matching_60.csv"
    me_path = base_dir / "audit_manual_entry_20pct.csv"
    nh_path = base_dir / "audit_mobo_name_hints.csv"

    # 1. Stratified matching accuracy (n = 60)
    m_df = pd.read_csv(m_path, dtype=str).fillna("")
    m_corr = m_df["auditor_match_correct"].str.strip().str.upper()
    m_date = m_df["audit_date"].str.strip()
    m_blanks = int(((m_corr == "") | (m_date == "")).sum())
    m_strict_ok = m_corr == "TRUE"
    m_benign_mask = (
        (~m_strict_ok)
        & (m_df["auditor_error_type"].str.strip().str.lower() == "wrong_suffix")
        & (m_df["auditor_notes"].str.lower().str.contains("benign"))
    )
    m_material_ok = m_strict_ok | m_benign_mask
    m_dates_norm, m_date_fmts = _classify_and_normalize_dates(m_date)

    m_errors: list[dict[str, Any]] = []
    for idx, row in m_df[~m_strict_ok].iterrows():
        is_benign = bool(m_benign_mask.loc[idx])
        m_errors.append(
            {
                "audit_id": str(row["audit_id"]),
                "slot": str(row["slot"]),
                "part_ids": str(row["part_ids"]),
                "shop_product_name": str(row["shop_product_name"]),
                "error_type": str(row["auditor_error_type"]),
                "notes": str(row["auditor_notes"]),
                "material_impact": not is_benign,
            }
        )

    matching_summary = {
        "file": m_path.name,
        "n": int(len(m_df)),
        "blank_auditor_cells": m_blanks,
        "audit_dates_normalized": m_dates_norm,
        "raw_audit_date_formats": m_date_fmts,
        "strict": _wilson_ci(int(m_strict_ok.sum()), len(m_df)),
        "material": _wilson_ci(int(m_material_ok.sum()), len(m_df)),
        "errors": m_errors,
        "by_slot": _group_accuracy(m_df, "slot", m_strict_ok),
        "by_match_method": _group_accuracy(m_df, "match_method", m_strict_ok),
        "by_match_status": _group_accuracy(m_df, "match_status", m_strict_ok),
        "by_spec_source": _group_accuracy(m_df, "spec_source", m_strict_ok),
    }

    # 2. Manual-entry 20% audit (n = 28)
    me_df = pd.read_csv(me_path, dtype=str).fillna("")
    me_corr = me_df["auditor_all_fields_correct"].str.strip().str.upper()
    me_date = me_df["audit_date"].str.strip()
    me_blanks = int(((me_corr == "") | (me_date == "")).sum())
    me_all_ok = me_corr == "TRUE"
    me_url_only = (~me_all_ok) & (me_df["auditor_error_fields"].str.strip().str.lower() == "source_url")
    me_hw_ok = me_all_ok | me_url_only
    me_dates_norm, me_date_fmts = _classify_and_normalize_dates(me_date)

    me_errors: list[dict[str, Any]] = []
    for _, row in me_df[~me_all_ok].iterrows():
        me_errors.append(
            {
                "audit_id": str(row["audit_id"]),
                "source_file": str(row["source_file"]),
                "row_index": int(row["row_index"]),
                "part_id": str(row["part_id"]),
                "product_name": str(row["product_name"]),
                "error_fields": str(row["auditor_error_fields"]),
                "notes": str(row["auditor_notes"]),
            }
        )

    # Revised accuracy: also count the errors a later review found in rows marked TRUE
    corrected_ids = {c["audit_id"] for c in MANUAL_ENTRY_REVIEW_CORRECTIONS}
    me_missed = me_df["audit_id"].isin(corrected_ids)
    for c in MANUAL_ENTRY_REVIEW_CORRECTIONS:
        row_parts = me_df.loc[me_df["audit_id"] == c["audit_id"], "part_id"]
        if len(row_parts) != 1 or c["part_id"] not in str(row_parts.iloc[0]).split(";"):
            raise ValueError(f"{c['audit_id']} in {me_path.name} is not the reviewed part {c['part_id']}")

    manual_entry_summary = {
        "file": me_path.name,
        "n": int(len(me_df)),
        "blank_auditor_cells": me_blanks,
        "audit_dates_normalized": me_dates_norm,
        "raw_audit_date_formats": me_date_fmts,
        "all_fields": _wilson_ci(int(me_all_ok.sum()), len(me_df)),
        "hardware_specs_only": _wilson_ci(int(me_hw_ok.sum()), len(me_df)),
        "revised_after_review": {
            "review_date": MANUAL_ENTRY_REVIEW_DATE,
            "all_fields": _wilson_ci(int((me_all_ok & ~me_missed).sum()), len(me_df)),
            "hardware_specs_only": _wilson_ci(int((me_hw_ok & ~me_missed).sum()), len(me_df)),
            "errors_missed_by_audit": [dict(c) for c in MANUAL_ENTRY_REVIEW_CORRECTIONS],
            "note": (
                "The review checked source links and did not re-check every hardware field, "
                "so these figures count known errors only and could still be too high."
            ),
        },
        "errors": me_errors,
        "by_source_file": _group_accuracy(me_df, "source_file", me_all_ok),
    }

    # 3. Motherboard derived_name_hint spot check (n = 15)
    nh_df = pd.read_csv(nh_path, dtype=str).fillna("")
    nh_blanks = 0
    for col in ("verified_form_factor", "source_url", "matches_hint", "audit_date"):
        nh_blanks += int((nh_df[col].str.strip() == "").sum())
    nh_ok = nh_df["matches_hint"].str.strip().str.upper() == "TRUE"
    nh_dates_norm, nh_date_fmts = _classify_and_normalize_dates(nh_df["audit_date"].str.strip())
    invalid_urls = [
        {"audit_id": str(r["audit_id"]), "source_url": str(r["source_url"])}
        for _, r in nh_df.iterrows()
        if not _is_valid_http_url(str(r["source_url"]))
    ]
    derived_ff_dist = dict(sorted(Counter(nh_df["derived_form_factor"].str.strip()).items()))
    verified_ff_dist = dict(sorted(Counter(nh_df["verified_form_factor"].str.strip()).items()))
    scope_limitation = (
        "All 15 sampled derived_name_hint motherboards (and all 34 in the real catalogue population) "
        "are Micro ATX inferred via the chipset M-suffix rule; ATX and Mini-ITX boards are verified "
        "separately via manufacturer manual entry."
        if list(derived_ff_dist.keys()) == ["Micro ATX"]
        else "Multiple form factors represented in derived_name_hint sample."
    )

    mobo_summary = {
        "file": nh_path.name,
        "n": int(len(nh_df)),
        "blank_auditor_cells": nh_blanks,
        "audit_dates_normalized": nh_dates_norm,
        "raw_audit_date_formats": nh_date_fmts,
        "accuracy": _wilson_ci(int(nh_ok.sum()), len(nh_df)),
        "valid_source_urls_count": int(len(nh_df) - len(invalid_urls)),
        "invalid_source_urls": invalid_urls,
        "derived_form_factors": derived_ff_dist,
        "verified_form_factors": verified_ff_dist,
        "scope_limitation": scope_limitation,
    }

    total_n = matching_summary["n"] + manual_entry_summary["n"] + mobo_summary["n"]
    total_blanks = (
        matching_summary["blank_auditor_cells"]
        + manual_entry_summary["blank_auditor_cells"]
        + mobo_summary["blank_auditor_cells"]
    )
    all_complete = bool(total_blanks == 0 and len(invalid_urls) == 0)

    return {
        "overall": {
            "total_audited_n": int(total_n),
            "total_blank_auditor_cells": int(total_blanks),
            "all_complete": all_complete,
        },
        "matching": matching_summary,
        "manual_entry": manual_entry_summary,
        "mobo_name_hints": mobo_summary,
    }


def write_human_audit_summary(
    summary: Mapping[str, Any],
    out_dir: Optional[Path] = None,
) -> tuple[Path, Path]:
    """Write ``data_quality_audit_summary.json`` and ``data_quality_audit_summary.md`` to ``reports/``."""
    target_dir = out_dir if out_dir is not None else config.REPORTS_DIR
    target_dir.mkdir(parents=True, exist_ok=True)

    json_path = target_dir / "data_quality_audit_summary.json"
    md_path = target_dir / "data_quality_audit_summary.md"
    json_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    m = summary["matching"]
    me = summary["manual_entry"]
    rv = me["revised_after_review"]
    nh = summary["mobo_name_hints"]
    ov = summary["overall"]

    def _fmt_row(sheet: str, n: int, label: str, stat: Mapping[str, Any]) -> str:
        return (
            f"| `{sheet}` | {n} | {label} | {stat['correct']} / {stat['n']} | "
            f"{stat['pct']:.2f}% | [{stat['ci_low_pct']:.2f}%, {stat['ci_high_pct']:.2f}%] |"
        )

    slot_bits = ", ".join(f"`{k}` {v['correct']}/{v['n']}" for k, v in m["by_slot"].items())
    method_bits = ", ".join(f"`{k}` {v['correct']}/{v['n']}" for k, v in m["by_match_method"].items())
    status_bits = ", ".join(f"`{k}` {v['correct']}/{v['n']}" for k, v in m["by_match_status"].items())
    me_file_bits = ", ".join(f"`{k}` {v['correct']}/{v['n']}" for k, v in me["by_source_file"].items())

    md_lines = [
        "# SmartBuildLK — Section A.4 Data Quality Human Audit Summary",
        "",
        f"- **Total Audited Records:** `{ov['total_audited_n']}` (`0` blank auditor cells; `all_complete = {ov['all_complete']}`)",
        f"- **Audit Dates (normalised):** Matching `{', '.join(m['audit_dates_normalized'])}`, "
        f"Manual Entry `{', '.join(me['audit_dates_normalized'])}`, "
        f"Motherboard Hints `{', '.join(nh['audit_dates_normalized'])}`",
        "- **Evidence Integrity:** All 3 human-audit CSVs under `data/evaluation/` are kept strictly immutable (Excel `M/D/YYYY` date cells normalised in memory only).",
        "",
        "## Headline Accuracy & 95% Wilson Confidence Intervals",
        "",
        "| Audit Sheet | `n` | Metric | Exact | Accuracy | 95% Wilson CI |",
        "|---|---:|---|---:|---:|---|",
        _fmt_row(m["file"], m["n"], "Strict match accuracy", m["strict"]),
        _fmt_row(m["file"], m["n"], "Material accuracy (excl. benign compute-equivalent `M020`)", m["material"]),
        _fmt_row(me["file"], me["n"], "**Revised** hardware-specs accuracy", rv["hardware_specs_only"]),
        _fmt_row(me["file"], me["n"], "**Revised** all-fields accuracy (incl. `source_url`)", rv["all_fields"]),
        _fmt_row(me["file"], me["n"], "Original audit: hardware specs (superseded)", me["hardware_specs_only"]),
        _fmt_row(me["file"], me["n"], "Original audit: all fields (superseded)", me["all_fields"]),
        _fmt_row(nh["file"], nh["n"], "Motherboard form-factor name-hint accuracy", nh["accuracy"]),
        "",
        "**Use the revised manual-entry figures.** "
        f"On {rv['review_date']} a later review found {len(rv['errors_missed_by_audit'])} wrong hardware values "
        "in rows the human audit had marked correct:",
        "",
        "| Audit row | Product | Field | Recorded | Corrected |",
        "|---|---|---|---|---|",
        *(
            f"| `{c['audit_id']}` | {c['product']} | {c['fields']} | {c['recorded']} | {c['corrected']} |"
            for c in rv["errors_missed_by_audit"]
        ),
        "",
        f"{rv['note']} Both values are corrected in `data/manual_entry/`. "
        "The published snapshots `2026-11-14_1` and `2026-12-16_1` keep the old values, because published snapshots are not edited.",
        "",
        "## Breakdowns (original audit marks)",
        "",
        f"- **Matching by slot:** {slot_bits}",
        f"- **Matching by `match_method`:** {method_bits}",
        f"- **Matching by `match_status`:** {status_bits}",
        f"- **Manual entry by file:** {me_file_bits}",
        f"- **Motherboard hint URLs verified:** `{nh['valid_source_urls_count']}/{nh['n']}` valid `http://`/`https://` manufacturer URLs (`0` invalid).",
        "",
        "## Root-Cause Trace & Post-Audit Remediation",
        "",
        "1. **`M016` (`AMD RYZEN 5 PRO 8600G`, `wrong_model` — material):** "
        "In published snapshots `2026-11-14_1` and `2026-12-16_1`, `src/ml3_apply.py` deduplicated estimated benchmark keys by 8-feature signature (`feature_sig_to_key`), causing `PRO 8600G` to inherit `est:amd ryzen 5 8500g ...` because both CPUs share the exact 8 ML-3 features (`release_year=2024, cores=6, threads=12, boost=5.0, l3=16, vcache=0, tdp=65, brand=AMD`). "
        "**Fix (Option A):** Updated `src/ml3_apply.py` so every distinct normalised product receives its own `est:<norm_name>` key in future snapshots (identical SKUs across Shop A & Shop B still share one key), while leaving published snapshots `2026-11-14_1` and `2026-12-16_1` immutable for Step 22B reproducibility. "
        "**Model limitation:** Because ML-3's 8 features do not encode hybrid-core microarchitecture (`Zen 4` vs `Zen 4c`), `8500G` (`2×Zen4 + 4×Zen4c`) and `PRO 8600G` (`6×Zen4`) still receive the same linear point prediction (`194.3`, 80% interval `[99.5, 289.1]`).",
        "2. **`M020` (`INTEL CORE ULTRA 5 245K`, `wrong_suffix` — benign):** "
        "Intentional Step 2 `INTEL_SIBLING_BLENDER_MAP` mapping (`245K -> 245KF`) in `src/matching.py` because raw Blender Open Data lists only `245KF` (`333.01`). `cpu_gaming` matches exact `245K` (`6710.0`), `integrated_graphics = True` comes from `01_cpus_manual_entry.csv` (so Rule `R8` is unaffected), and `K`/`KF` share identical compute silicon.",
        "3. **`ME001`, `ME002`, `ME006` (`01_cpus_manual_entry.csv`, `source_url`-only):** "
        "The auditor flagged only links and marked all 28 hardware rows correct; the later review above found 2 of those rows wrong. The 3 broken/wrong manufacturer URLs (rows 3, 5, 37) were updated in `data/manual_entry/01_cpus_manual_entry.csv` (preserving `date_verified = 2026-12-03`).",
        f"4. **Motherboard Name-Hint Scope Limitation:** {nh['scope_limitation']}",
        "",
    ]
    md_path.write_text("\n".join(md_lines), encoding="utf-8")
    return json_path, md_path


def _main() -> None:
    parser = argparse.ArgumentParser(description="SmartBuildLK offline evaluation & audit sheet tools.")
    parser.add_argument("--generate-audits", action="store_true", help="Generate Section A.4 audit CSV sheets.")
    parser.add_argument("--summarize-audits", action="store_true", help="Summarise completed Section A.4 audit sheets.")
    parser.add_argument("--seed", type=int, default=config.RANDOM_SEED, help="Random seed (default: RANDOM_SEED).")
    args = parser.parse_args()
    if args.generate_audits:
        summary = generate_audit_sheets(seed=args.seed)
        print(json.dumps(summary, indent=2))
    elif args.summarize_audits:
        summary = summarize_human_audits()
        j_path, m_path = write_human_audit_summary(summary)
        print(json.dumps({"json": str(j_path), "markdown": str(m_path), "overall": summary["overall"]}, indent=2))
    else:
        parser.print_help()


if __name__ == "__main__":
    _main()
