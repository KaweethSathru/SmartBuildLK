"""Unit and integration tests for src/optimizer.py (Step 9 / Checkpoint 3)."""
from __future__ import annotations

import pytest

from src import config, data_loader, optimizer, rules, scoring
from src.models import Part, Request


@pytest.fixture(scope="module")
def sample_cats():
    return {
        "shop_a": data_loader.load_catalogue("shop_a", "sample"),
        "shop_b": data_loader.load_catalogue("shop_b", "sample"),
    }


def test_min_feasible_price_and_storage_mode_ordering(sample_cats) -> None:
    cat_a = sample_cats["shop_a"]
    req_office_ssd = Request(uses=("office",), resolution=None, budget_lkr=500000, storage_mode="ssd_only")
    req_office_mixed = Request(uses=("office",), resolution=None, budget_lkr=500000, storage_mode="ssd_hdd")
    req_gaming_ssd = Request(uses=("gaming",), resolution="1080p", budget_lkr=500000, storage_mode="ssd_only")

    p_office_ssd = optimizer.min_feasible_price(req_office_ssd, cat_a)
    p_office_mixed = optimizer.min_feasible_price(req_office_mixed, cat_a)
    p_gaming_ssd = optimizer.min_feasible_price(req_gaming_ssd, cat_a)

    assert p_office_ssd is not None and p_office_mixed is not None and p_gaming_ssd is not None
    assert p_office_mixed > p_office_ssd  # adding an HDD increases minimum cost
    assert p_gaming_ssd > p_office_ssd    # dedicated GPU increases minimum cost


def test_determinism_two_runs_identical(sample_cats) -> None:
    cat_a = sample_cats["shop_a"]
    req = Request(
        uses=("gaming", "video_editing"),
        resolution="1440p",
        budget_lkr=550000,
        storage_mode="ssd_hdd",
        style="best_performance",
    )
    r1 = optimizer.solve(req, cat_a, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    r2 = optimizer.solve(req, cat_a, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    assert r1.status == "optimal" and r2.status == "optimal"
    assert r1.build is not None and r2.build is not None
    assert r1.suitability == r2.suitability
    assert {s: p.part_id for s, p in r1.build.parts.items()} == {s: p.part_id for s, p in r2.build.parts.items()}


def test_styles_best_performance_vs_best_value_vs_upgrade_friendly(sample_cats) -> None:
    cat_a = sample_cats["shop_a"]
    base_kwargs = dict(uses=("gaming",), resolution="1080p", budget_lkr=450000, storage_mode="ssd_only")

    r_perf = optimizer.solve(Request(**base_kwargs, style="best_performance"), cat_a, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    r_val = optimizer.solve(Request(**base_kwargs, style="best_value"), cat_a, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    r_upg = optimizer.solve(Request(**base_kwargs, style="upgrade_friendly"), cat_a, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)

    for res in (r_perf, r_val, r_upg):
        assert res.status == "optimal" and res.build is not None and res.suitability is not None
        assert all(rr.status in ("pass", "warning") for rr in rules.check_build(res.build))

    assert r_val.build is not None and r_perf.build is not None
    assert r_val.suitability is not None and r_perf.suitability is not None
    # Best value meets >= 60% suitability floor and is not more expensive than Best Performance
    assert r_val.suitability >= (config.VALUE_FLOOR_PCT / 100.0) * r_perf.suitability - 1e-3
    assert r_val.build.total_price() <= r_perf.build.total_price()


def test_preference_relaxation_order_and_dropped_preferences(sample_cats) -> None:
    cat_a = sample_cats["shop_a"]
    # Impossible HDD size (8000 GB does not exist in sample catalogue) + impossible SSD size (4000 GB)
    req = Request(
        uses=("general",),
        resolution=None,
        budget_lkr=350000,
        storage_mode="ssd_hdd",
        ssd_size_gb=4000,
        hdd_size_gb=8000,
        cpu_brand="amd",
    )
    res = optimizer.solve(req, cat_a, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    assert res.status == "optimal" and res.build is not None
    # Relaxed in exact order: hdd_size first, then ssd_size; cpu_brand kept!
    assert res.dropped_preferences == ("hdd_size", "ssd_size")
    assert res.build.parts["cpu"].brand.lower() == "amd"
    assert "hdd" in res.build.parts


def test_infeasible_cases_return_explained_blocking_reasons(sample_cats) -> None:
    cat_a = sample_cats["shop_a"]

    # 1. Budget too low
    req_low = Request(uses=("gaming",), resolution="1080p", budget_lkr=50000, storage_mode="ssd_only")
    res_low = optimizer.solve(req_low, cat_a, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    assert res_low.status == "infeasible" and res_low.build is None and res_low.suitability is None
    assert res_low.blocking and any("below the cheapest" in b.lower() or "budget" in b.lower() for b in res_low.blocking)

    # 2. Shop with no case having a verified 3.5" bay -> ssd_hdd infeasible with clear reason, ssd_only still works
    no_35_cat = [p for p in cat_a if not (p.slot == "case" and p.specs.get("drive_bays_3_5") is not None and int(p.specs["drive_bays_3_5"]) >= 1)]
    req_mixed = Request(uses=("office",), resolution=None, budget_lkr=300000, storage_mode="ssd_hdd")
    res_mixed = optimizer.solve(req_mixed, no_35_cat, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    assert res_mixed.status == "infeasible"
    assert any("3.5-inch" in b for b in res_mixed.blocking)

    req_ssd = Request(uses=("office",), resolution=None, budget_lkr=300000, storage_mode="ssd_only")
    res_ssd = optimizer.solve(req_ssd, no_35_cat, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    assert res_ssd.status == "optimal" and res_ssd.build is not None

    # 3. Empty catalogue
    res_empty = optimizer.solve(req_ssd, [])
    assert res_empty.status == "infeasible" and res_empty.blocking

    # 4. Catalogue with missing critical CPU power_w (0 eligible CPUs -> clear blocking reasons, never fabricates specs)
    no_cpu_power_cat = [
        Part(
            part_id=p.part_id, slot=p.slot, shop=p.shop, name=p.name, brand=p.brand,
            price_lkr=p.price_lkr, price_date=p.price_date,
            specs={**p.specs, "processor_power_w": None} if p.slot == "cpu" else p.specs,
            metrics=p.metrics, reference_only=p.reference_only,
        )
        for p in cat_a
    ]
    res_missing_cpu_w = optimizer.solve(Request(uses=("gaming",), resolution="1080p", budget_lkr=500000), no_cpu_power_cat)
    assert res_missing_cpu_w.status == "infeasible" and res_missing_cpu_w.blocking

    # 5. Verified real catalogue (Shop A, post-manual-entry) solves optimally with zero rule violations
    real_a = data_loader.load_catalogue("shop_a", "real")
    res_real = optimizer.solve(
        Request(uses=("gaming",), resolution="1080p", budget_lkr=500000),
        real_a,
        max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME,
    )
    assert res_real.status == "optimal" and res_real.build is not None
    assert all(r.status in {"pass", "warning"} for r in rules.check_build(res_real.build))


def test_soft_locks_and_autofix_changes_explanation(sample_cats) -> None:
    cat_a = sample_cats["shop_a"]
    by_name = {p.name: p for p in cat_a}

    req = Request(uses=("gaming",), resolution="1080p", budget_lkr=500000, storage_mode="ssd_only")
    base = optimizer.solve(req, cat_a, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    assert base.status == "optimal" and base.build is not None

    # 1. Locking a valid part keeps it unchanged
    locked_cpu = by_name["SYN AMD Ryzen S5 7600"]
    res_lock = optimizer.solve(req, cat_a, locks={"cpu": locked_cpu}, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    assert res_lock.status == "optimal" and res_lock.build is not None
    assert res_lock.build.parts["cpu"].part_id == locked_cpu.part_id
    assert res_lock.changes == ()

    # 2. Auto-fix: edit motherboard to an AM4 DDR4 board while locking an AM5 CPU + DDR5 RAM
    am4_mobo = by_name["SYN MSI B550 TOMAHAWK-S"]
    ddr5_ram = by_name["SYN G.Skill Flare-S 32GB (2x16GB) DDR5 6000"]
    res_fix = optimizer.solve(
        req,
        cat_a,
        locks={"cpu": locked_cpu, "ram": ddr5_ram},
        edited={"motherboard": am4_mobo},
        max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME,
    )
    assert res_fix.status == "optimal" and res_fix.build is not None
    # Edited motherboard is kept, conflicting CPU and RAM are replaced with compatible AM4/DDR4 parts
    assert res_fix.build.parts["motherboard"].part_id == am4_mobo.part_id
    assert res_fix.build.parts["cpu"].specs["socket"] == "AM4"
    assert res_fix.build.parts["ram"].specs["ddr_generation"] == "DDR4"
    assert all(r.status in ("pass", "warning") for r in rules.check_build(res_fix.build))
    assert any("cpu changed" in c and "R1" in c for c in res_fix.changes)
    assert any("ram changed" in c and "R2" in c for c in res_fix.changes)
