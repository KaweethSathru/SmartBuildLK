"""Tests for Step 17 — Model A Fair Price Model (v3.6 Addendum Section 24.2.11)."""
from __future__ import annotations

import dataclasses
import json
import math
import shutil
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from api.main import create_app
from src import config, data_loader, explain, optimizer, price_model, recommender, rules
from src.models import Part, Request, ShopId


@pytest.fixture(scope="module")
def real_cats() -> dict[ShopId, list[Part]]:
    """Snapshot-1 real catalogues (frozen baseline for Model A Step 17 contract assertions)."""
    s1_dir = config.active_processed_dir(config.DEFAULT_SNAPSHOT_ID)
    return {
        "shop_a": data_loader.load_catalogue_from_path(s1_dir / "catalogue_shop_a.csv"),
        "shop_b": data_loader.load_catalogue_from_path(s1_dir / "catalogue_shop_b.csv"),
    }


def test_training_table_unified_no_shop_no_price_features(real_cats: dict[ShopId, list[Part]]) -> None:
    """One row per unified product; shop is never a feature; no price-derived feature."""
    expected_counts = {
        "cpu": 42, "cooler": 25, "motherboard": 59, "ram": 32,
        "ssd": 22, "hdd": 15, "gpu": 33, "psu": 42, "case": 37,
    }
    forbidden_feature_substrings = ("shop", "price", "fair_", "gap_pct")

    for slot, exp_n in expected_counts.items():
        tbl = price_model.build_training_table(real_cats, slot)
        assert len(tbl) == exp_n, f"{slot}: expected {exp_n} unified rows, got {len(tbl)}"
        assert tbl["norm_name"].is_unique
        num_c, cat_c, tok_c, dropped = price_model.active_feature_columns(tbl, slot)
        all_feats = num_c + cat_c + tok_c
        for feat in all_feats:
            low = feat.lower()
            assert low != "y"
            assert not any(bad in low for bad in forbidden_feature_substrings), (
                f"{slot}: forbidden feature '{feat}'"
            )

    # Cooler has exactly 2 price-flagged products (> 8% diff between shops)
    cooler_tbl = price_model.build_training_table(real_cats, "cooler")
    assert int(cooler_tbl["price_flagged"].sum()) == 2

    # GPU drops zero-match tokens (rgb, white)
    gpu_tbl = price_model.build_training_table(real_cats, "gpu")
    _, _, gpu_toks, gpu_dropped = price_model.active_feature_columns(gpu_tbl, "gpu")
    assert gpu_toks == ["tok_oc"]
    assert set(gpu_dropped) == {"rgb", "white"}

    # PSU modular regex never falsely triggers on "Non-Modular"
    assert price_model.parse_name_tokens("NZXT C750 - 750W Bronze Non-Modular Power Supply", ("modular",))["tok_modular"] == 0
    assert price_model.parse_name_tokens("Corsair RM750e Fully Modular Power Supply", ("modular",))["tok_modular"] == 1
    assert price_model.parse_name_tokens("Antec Atom G650 Semi Modular", ("modular",))["tok_modular"] == 1


def test_group_kfold_never_splits_chip_groups(real_cats: dict[ShopId, list[Part]]) -> None:
    """GroupKFold never splits a CPU model or GPU chip across train and test in any repeat."""
    for slot in ("cpu", "gpu"):
        tbl = price_model.build_training_table(real_cats, slot)
        train_df = tbl.loc[~tbl["price_flagged"]].reset_index(drop=True)
        groups = train_df["group_id"].to_numpy()
        n_splits = min(5, int(train_df["group_id"].nunique()))

        for r in range(config.PRICE_MODEL_CV_REPEATS):
            seen_test: list[int] = []
            for tr_idx, te_idx in price_model.iter_shuffled_group_splits(groups, n_splits, config.RANDOM_SEED + r):
                tr_groups = set(groups[tr_idx].tolist())
                te_groups = set(groups[te_idx].tolist())
                assert tr_groups.isdisjoint(te_groups), f"{slot} repeat {r}: chip group leaked across train/test"
                seen_test.extend(te_idx.tolist())
            assert sorted(seen_test) == list(range(len(train_df)))


def test_oof_extreme_price_cannot_pull_own_fair_price(real_cats: dict[ShopId, list[Part]]) -> None:
    """Strictly OOF: mutating a product's own price 10x must leave its own fair_log identical."""
    tbl = price_model.build_training_table(real_cats, "cpu")
    # Pick a CPU whose group_id has size 1 (sole member of its fold group)
    grp_counts = tbl["group_id"].value_counts()
    solo_group = next(g for g, c in grp_counts.items() if c == 1)
    target_row = tbl.loc[tbl["group_id"] == solo_group].iloc[0]
    target_norm = str(target_row["norm_name"])

    oof_orig = price_model.fit_and_predict_oof(tbl, "cpu", "ridge", cv_repeats=3, seed=config.RANDOM_SEED)
    orig_fair_log = float(oof_orig.loc[oof_orig["norm_name"] == target_norm, "fair_log"].iloc[0])

    mutated = tbl.copy()
    mask = mutated["norm_name"] == target_norm
    mutated.loc[mask, "mean_price_lkr"] = mutated.loc[mask, "mean_price_lkr"] * 10.0
    mutated.loc[mask, "y"] = np.log(mutated.loc[mask, "mean_price_lkr"])

    oof_mut = price_model.fit_and_predict_oof(mutated, "cpu", "ridge", cv_repeats=3, seed=config.RANDOM_SEED)
    mut_fair_log = float(oof_mut.loc[oof_mut["norm_name"] == target_norm, "fair_log"].iloc[0])

    assert mut_fair_log == pytest.approx(orig_fair_log, abs=1e-9)


def test_gate_failure_writes_no_fair_price_columns(tmp_path: Path) -> None:
    """When a slot fails the acceptance gate, all 6 fair-price columns remain empty."""
    copy_a = tmp_path / "catalogue_shop_a.csv"
    copy_b = tmp_path / "catalogue_shop_b.csv"
    shutil.copy2(config.CATALOGUE_FILES["real"]["shop_a"], copy_a)
    shutil.copy2(config.CATALOGUE_FILES["real"]["shop_b"], copy_b)

    res = price_model.apply_fair_prices(
        snapshot_id="test_fail_gate",
        catalogue_paths={"shop_a": copy_a, "shop_b": copy_b},
        models_dir=tmp_path / "models",
        cv_repeats=2,
        max_mape=1.0,  # Impossibly strict gate -> every slot fails/skips
    )
    assert res["passing_slots"] == []
    assert len(res["failing_slots"]) == 8
    assert res["skipped_slots"] == ["hdd"]

    for p_path in (copy_a, copy_b):
        loaded = data_loader.load_catalogue_from_path(p_path)
        assert all(part.fair_price is None for part in loaded)


def test_real_catalogues_fair_prices_interval_rounding_and_explanations(
    real_cats: dict[ShopId, list[Part]],
) -> None:
    """Verify live real catalogues: passing slots only, LKR 500 rounding, exact interval labels & explanations."""
    passing_slots = {"cpu", "gpu", "ram"}
    unpublished_slots = {"motherboard", "psu", "ssd", "cooler", "case", "hdd"}

    published_count = 0
    for shop_id in ("shop_a", "shop_b"):
        for part in real_cats[shop_id]:
            if part.slot in passing_slots:
                assert part.fair_price is not None, f"Missing fair_price on passing slot {part.part_id}"
                fp = part.fair_price
                published_count += 1
                assert fp.fair_price_lkr % config.FAIR_PRICE_ROUNDING_LKR == 0
                assert fp.low_lkr < fp.high_lkr
                expected_gap = round(100.0 * (part.price_lkr - fp.fair_price_lkr) / fp.fair_price_lkr, 1)
                assert fp.gap_pct == pytest.approx(expected_gap, abs=1e-6)
                if part.price_lkr < fp.low_lkr:
                    assert fp.label == "good_deal"
                elif part.price_lkr > fp.high_lkr:
                    assert fp.label == "overpriced"
                else:
                    assert fp.label == "fair"
                assert fp.model_id.startswith(f"{part.slot}:")
            elif part.slot in unpublished_slots:
                assert part.fair_price is None, f"Unexpected fair_price on failing/skipped slot {part.part_id}"

    assert published_count == 203  # 78 CPU + 61 GPU + 64 RAM shop rows

    # Explanations include fair-price sentences + mandatory disclaimer
    req = Request(uses=("gaming",), resolution="1440p", budget_lkr=700000, storage_mode="ssd_only", style="best_performance")
    rec = recommender.recommend(req, real_cats, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    lines = explain.explain(rec)
    assert any("expected price for its specs" in ln for ln in lines)
    assert any("Expected prices are estimated from these two shops' own listings on" in ln and "not market prices." in ln for ln in lines)


def test_optimizer_invariance_false_and_zero_violations_true(
    real_cats: dict[ShopId, list[Part]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """FAIR_PRICE_IN_OPTIMIZER=False produces byte-identical builds; True keeps zero violations."""
    assert config.FAIR_PRICE_IN_OPTIMIZER is False

    stripped_cats: dict[ShopId, list[Part]] = {
        shop: [dataclasses.replace(p, fair_price=None) for p in parts]
        for shop, parts in real_cats.items()
    }
    test_requests = [
        Request(uses=("gaming",), resolution="1080p", budget_lkr=450000, storage_mode="ssd_only", style="best_performance"),
        Request(uses=("gaming",), resolution="1080p", budget_lkr=450000, storage_mode="ssd_only", style="best_value"),
        Request(uses=("gaming",), resolution="1440p", budget_lkr=875000, storage_mode="ssd_hdd", style="best_value"),
        Request(uses=("video_editing",), resolution=None, budget_lkr=700000, storage_mode="ssd_hdd", style="best_value"),
        Request(uses=("programming",), resolution=None, budget_lkr=350000, storage_mode="ssd_only", style="best_value"),
        Request(uses=("office",), resolution=None, budget_lkr=200000, storage_mode="ssd_only", style="best_value"),
    ]

    # 1. With FAIR_PRICE_IN_OPTIMIZER = False, builds are 100% identical with vs without fair_price
    baseline_perf_builds: dict[tuple[int, str], dict[str, str]] = {}
    for idx, req in enumerate(test_requests):
        for shop in ("shop_a", "shop_b"):
            s_id: ShopId = shop  # type: ignore[assignment]
            r_with = optimizer.solve(req, real_cats[s_id], max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
            r_without = optimizer.solve(req, stripped_cats[s_id], max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
            assert r_with.status == r_without.status
            assert r_with.build is not None and r_without.build is not None
            ids_with = {k: v.part_id for k, v in r_with.build.parts.items()}
            ids_without = {k: v.part_id for k, v in r_without.build.parts.items()}
            assert ids_with == ids_without
            assert r_with.build.total_price() == r_without.build.total_price()
            if req.style == "best_performance":
                baseline_perf_builds[(idx, s_id)] = ids_with

    # 2. With FAIR_PRICE_IN_OPTIMIZER = True, zero violations across all solves and best_performance unchanged
    monkeypatch.setattr(config, "FAIR_PRICE_IN_OPTIMIZER", True)
    for idx, req in enumerate(test_requests):
        for shop in ("shop_a", "shop_b"):
            s_id = shop  # type: ignore[assignment]
            res = optimizer.solve(req, real_cats[s_id], max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
            assert res.status in ("optimal", "feasible")
            assert res.build is not None
            assert res.build.total_price() <= req.budget_lkr
            assert all(p.shop == s_id for p in res.build.parts.values())
            if req.storage_mode == "ssd_only":
                assert "hdd" not in res.build.parts
            else:
                assert "hdd" in res.build.parts
            checks = rules.check_build(res.build, catalogue=real_cats[s_id])
            assert not any(c.status in ("fail", "unverified") for c in checks)
            if req.style == "best_performance":
                assert {k: v.part_id for k, v in res.build.parts.items()} == baseline_perf_builds[(idx, s_id)]


def test_api_fair_prices_endpoint_and_meta_gates() -> None:
    """FastAPI serves fair-price DTO fields, meta gates, and /api/analytics/fair-prices cleanly on the active snapshot."""
    import json

    active_sid = config.active_snapshot_id()
    metrics_path = config.active_models_dir(active_sid) / f"price_model_{active_sid}_metrics.json"
    active_metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
    expected_passing = set(active_metrics["passing_slots"])
    expected_cpu_rows = int(active_metrics["slots"]["cpu"]["published_shop_rows"])

    app = create_app(data_source="real")
    with TestClient(app) as client:
        meta = client.get("/api/meta/options").json()
        assert len(meta["price_model_gates"]) == 9
        passing = {g["slot"] for g in meta["price_model_gates"] if g["gate_passed"]}
        assert passing == expected_passing
        assert {"cpu", "gpu"} <= passing
        assert "not market prices" in meta["fair_price_disclaimer"]

        # Passing slot -> populated scatter rows
        cpu_resp = client.get("/api/analytics/fair-prices", params={"slot": "cpu"})
        assert cpu_resp.status_code == 200
        cpu_data = cpu_resp.json()
        assert cpu_data["gate_passed"] is True
        assert cpu_data["count"] == expected_cpu_rows
        assert cpu_data["message"] is None
        assert "not market prices" in cpu_data["disclaimer"]

        # Failing slot -> empty rows + honest message
        mb_resp = client.get("/api/analytics/fair-prices", params={"slot": "motherboard"})
        assert mb_resp.status_code == 200
        mb_data = mb_resp.json()
        assert mb_data["gate_passed"] is False
        assert mb_data["count"] == 0
        assert mb_data["message"] == "Not enough data to estimate a fair price for this part type."

        # Invalid slot -> HTTP 400
        assert client.get("/api/analytics/fair-prices", params={"slot": "invalid"}).status_code == 400


# ---------------------------------------------------------------------------
# Phase 3.1: out-of-sample interval coverage
# ---------------------------------------------------------------------------
def test_nested_coverage_holds_out_whole_groups_and_ignores_held_out_prices(
    real_cats: dict[ShopId, list[Part]],
) -> None:
    table = price_model.build_training_table(real_cats, "gpu")
    jobs = price_model.nested_coverage_jobs(table, "gpu", model_name="ridge", outer_repeats=2, cv_repeats=1)
    n = int((~table["price_flagged"].astype(bool)).sum())
    for repeat in (jobs[:5], jobs[5:]):
        assert sorted(i for job in repeat for i in job[3]) == list(range(n))
    for train_df, _, tr, te, *_ in jobs:
        assert set(train_df["group_id"].iloc[tr]).isdisjoint(train_df["group_id"].iloc[te])

    # Moving only the held-out prices shifts their errors one for one and leaves the width alone.
    train_df, slot, tr, te, *rest = jobs[0]
    base = price_model._nested_fold(train_df, slot, tr, te, *rest)
    moved_df = train_df.copy()
    moved_df.loc[te, "y"] += 5.0
    moved = price_model._nested_fold(moved_df, slot, tr, te, *rest)
    assert moved["q"] == base["q"]
    np.testing.assert_allclose(moved["error"], base["error"] + 5.0)

    res = price_model.nested_interval_coverage(table, "gpu", model_name="ridge", outer_repeats=2, cv_repeats=1)
    assert res["n_products"] == n and res["models_used"] == {"ridge": 10}
    assert res["coverage_pct"] == pytest.approx(100.0 * sum(res["covered_per_repeat"]) / (2 * n), abs=0.01)
    total = res["coverage_pct"] + res["price_above_interval_pct"] + res["price_below_interval_pct"]
    assert total == pytest.approx(100.0, abs=0.02)


def test_live_model_a_interval_width_matches_the_published_snapshot() -> None:
    sid = "2026-12-16_1"
    proc = config.SNAPSHOTS_DIR / sid / "processed"
    cats = {s: data_loader.load_catalogue_from_path(proc / f"catalogue_{s}.csv") for s in ("shop_a", "shop_b")}
    metrics = json.loads(
        (config.SNAPSHOTS_DIR / sid / "models" / f"price_model_{sid}_metrics.json").read_text(encoding="utf-8")
    )
    for slot in ("cpu", "gpu"):
        info = metrics["slots"][slot]
        oof = price_model.fit_and_predict_oof(price_model.build_training_table(cats, slot), slot, info["chosen_model"])
        assert round(float(oof["conformal_q"].iloc[0]), 5) == info["interval"]["conformal_q"]
