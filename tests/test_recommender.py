"""Comprehensive tests for src/recommender.py (Step 10: two-shop rule, budgets, what-if, fix, fallback)."""
from __future__ import annotations

import math

import pytest

from src import config, data_loader, optimizer, recommender, rules
from src.models import Build, Part, Request, SolveResult


@pytest.fixture(scope="module")
def sample_cats():
    return {
        "shop_a": data_loader.load_catalogue("shop_a", "sample"),
        "shop_b": data_loader.load_catalogue("shop_b", "sample"),
    }


def _dummy_solve(shop: str, price: int, suit: float) -> SolveResult:
    p = Part(
        part_id=f"{shop}:cpu:0001", slot="cpu", shop=shop,  # type: ignore[arg-type]
        name="Dummy", brand="AMD", price_lkr=price, price_date="2026-11-14", specs={},
    )
    b = Build(shop=shop, storage_mode="ssd_only", parts={"cpu": p})  # type: ignore[arg-type]
    return SolveResult(status="optimal", build=b, suitability=suit)


# ---------------------------------------------------------------------------
# Two-shop rule across 0%, 2%, 5% tolerances and tie-breaks (Section 12 / 22.6)
# ---------------------------------------------------------------------------
def test_two_shop_rule_tolerances_0_2_5_pct() -> None:
    # Case 1: rel_diff = |0.80 - 0.83| / 0.83 = 3.61%
    # Shop A cheaper (300k), Shop B higher suitability (0.83 vs 0.80 at 350k)
    res_36 = {
        "shop_a": _dummy_solve("shop_a", 300000, 0.80),
        "shop_b": _dummy_solve("shop_b", 350000, 0.83),
    }
    assert recommender.choose_shop(res_36, tolerance=0.00)[0] == "shop_b"  # 3.61% > 0% -> higher suit
    assert recommender.choose_shop(res_36, tolerance=0.02)[0] == "shop_b"  # 3.61% > 2% -> higher suit
    assert recommender.choose_shop(res_36, tolerance=0.05)[0] == "shop_a"  # 3.61% <= 5% -> lower price

    # Case 2: rel_diff = |0.80 - 0.79| / 0.80 = 1.25%
    # Shop B cheaper (290k), Shop A slightly higher suitability (0.80 vs 0.79 at 310k)
    res_125 = {
        "shop_a": _dummy_solve("shop_a", 310000, 0.80),
        "shop_b": _dummy_solve("shop_b", 290000, 0.79),
    }
    assert recommender.choose_shop(res_125, tolerance=0.00)[0] == "shop_a"  # 1.25% > 0% -> higher suit
    assert recommender.choose_shop(res_125, tolerance=0.02)[0] == "shop_b"  # 1.25% <= 2% -> lower price
    assert recommender.choose_shop(res_125, tolerance=0.05)[0] == "shop_b"  # 1.25% <= 5% -> lower price


def test_two_shop_rule_ties_and_infeasible_branches() -> None:
    # Equal price within tolerance -> higher suitability wins
    eq_price = {
        "shop_a": _dummy_solve("shop_a", 300000, 0.80),
        "shop_b": _dummy_solve("shop_b", 300000, 0.81),
    }
    assert recommender.choose_shop(eq_price, tolerance=0.02)[0] == "shop_b"

    # Full tie (same price & same suitability) -> Shop A chosen
    full_tie = {
        "shop_a": _dummy_solve("shop_a", 300000, 0.80),
        "shop_b": _dummy_solve("shop_b", 300000, 0.80),
    }
    chosen, reason = recommender.choose_shop(full_tie, tolerance=0.02)
    assert chosen == "shop_a" and "tie" in reason.lower()

    # Only Shop B feasible -> Shop B chosen with explanation of why Shop A failed
    infeas = SolveResult(status="infeasible", build=None, suitability=None, blocking=("Budget too low.",))
    chosen_one, reason_one = recommender.choose_shop({"shop_a": infeas, "shop_b": _dummy_solve("shop_b", 300000, 0.75)})
    assert chosen_one == "shop_b" and "Budget too low" in reason_one

    # Neither shop feasible -> chosen_shop is None
    chosen_none, reason_none = recommender.choose_shop({"shop_a": infeas, "shop_b": infeas})
    assert chosen_none is None and "Neither shop" in reason_none


# ---------------------------------------------------------------------------
# Full recommend() on sample catalogues: no mixed shops, populated panels
# ---------------------------------------------------------------------------
def test_recommend_full_population_and_never_mixes_shops(sample_cats) -> None:
    req = Request(uses=("gaming",), resolution="1080p", budget_lkr=450000, storage_mode="ssd_only")
    rec = recommender.recommend(req, sample_cats, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)

    assert rec.chosen_shop in ("shop_a", "shop_b")
    assert rec.choice_reason
    for shop in ("shop_a", "shop_b"):
        res = rec.results_by_shop[shop]
        assert res.status == "optimal" and res.build is not None
        # Never mixes shops
        assert res.build.shop == shop
        assert all(p.shop == shop for p in res.build.parts.values())
        # All Recommendation panels populated (R1-R13)
        assert len(rec.rules_by_shop[shop]) == 13
        assert all(r.status in ("pass", "warning") for r in rec.rules_by_shop[shop])
        assert rec.peak_w_by_shop[shop] > 0
        assert rec.psu_load_by_shop[shop][1] in ("green", "amber", "red")
        assert rec.recommended_psu_w_by_shop[shop] in config.STANDARD_PSU_SIZES_W
        assert shop in rec.balance_by_shop
        assert rec.balance_by_shop[shop][0] in ("balanced", "gpu_limits", "cpu_limits")
        assert rec.price_dates[shop] in ("2026-11-14", "2026-11-16")

    # Office build (no GPU) should not populate balance_by_shop
    req_off = Request(uses=("office",), resolution=None, budget_lkr=250000, storage_mode="ssd_only")
    rec_off = recommender.recommend(req_off, sample_cats, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    assert rec_off.chosen_shop in ("shop_a", "shop_b")
    assert rec_off.balance_by_shop == {}


def test_recommend_partial_shop_missing_still_works(sample_cats) -> None:
    req = Request(uses=("office",), resolution=None, budget_lkr=250000, storage_mode="ssd_only")
    rec = recommender.recommend(
        req,
        {"shop_a": sample_cats["shop_a"], "shop_b": []},
        max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME,
    )
    assert rec.chosen_shop == "shop_a"
    assert rec.results_by_shop["shop_b"].status == "infeasible"


# ---------------------------------------------------------------------------
# budget_list & what_if (Section 11.7 & 22.6)
# ---------------------------------------------------------------------------
def test_budget_list_and_storage_mode_minimums(sample_cats) -> None:
    req_ssd = Request(uses=("gaming",), resolution="1080p", budget_lkr=500000, storage_mode="ssd_only")
    req_mixed = Request(uses=("gaming",), resolution="1080p", budget_lkr=500000, storage_mode="ssd_hdd")

    b_ssd = recommender.budget_list(req_ssd, sample_cats, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    b_mixed = recommender.budget_list(req_mixed, sample_cats, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    mins = recommender.storage_mode_minimums(req_ssd, sample_cats, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)

    assert b_ssd and b_mixed
    assert mins["ssd_only"] is not None and mins["ssd_hdd"] is not None
    assert mins["ssd_hdd"] > mins["ssd_only"]

    expected_start_ssd = int(math.ceil(mins["ssd_only"] / config.BUDGET_START_ROUNDING_LKR) * config.BUDGET_START_ROUNDING_LKR)
    expected_start_mixed = int(math.ceil(mins["ssd_hdd"] / config.BUDGET_START_ROUNDING_LKR) * config.BUDGET_START_ROUNDING_LKR)
    assert b_ssd[0] == expected_start_ssd
    assert b_mixed[0] == expected_start_mixed
    assert b_mixed[0] >= b_ssd[0]
    assert b_ssd[-1] == config.BUDGET_MAX_LKR
    assert b_ssd == sorted(set(b_ssd))
    # Verify growing steps match BUDGET_STEPS (10k < 500k, 25k < 1.5M, 100k <= 3M)
    assert 500000 in b_ssd and 525000 in b_ssd and 1500000 in b_ssd and 1600000 in b_ssd


def test_what_if_advances_budget_and_never_lowers_best_performance_suitability(sample_cats) -> None:
    req = Request(uses=("gaming",), resolution="1080p", budget_lkr=350000, storage_mode="ssd_only", style="best_performance")
    base = recommender.recommend(req, sample_cats, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    nxt = recommender.what_if(req, sample_cats, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)

    assert nxt.request.budget_lkr == 360000  # next 10k step above 350k
    assert base.chosen_shop is not None and nxt.chosen_shop is not None
    for shop in ("shop_a", "shop_b"):
        s_base = base.results_by_shop[shop].suitability
        s_nxt = nxt.results_by_shop[shop].suitability
        assert s_base is not None and s_nxt is not None
        assert s_nxt >= s_base - 1e-6


# ---------------------------------------------------------------------------
# fix_build (Section 11.5) & ssd_only_fallback (Section 11.7)
# ---------------------------------------------------------------------------
def test_fix_build_same_shop_same_mode_and_lists_changes(sample_cats) -> None:
    cat_a = sample_cats["shop_a"]
    by_name_a = {p.name: p for p in cat_a}

    req = Request(uses=("gaming",), resolution="1080p", budget_lkr=550000, storage_mode="ssd_hdd")
    base_res = optimizer.solve(req, cat_a, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    assert base_res.build is not None
    base_build = base_res.build

    # Pick a class-2+ motherboard of a DIFFERENT socket than the current build's CPU to force an auto-fix
    cur_sock = base_build.parts["cpu"].specs["socket"]
    other_mobo = next(
        p for p in cat_a
        if p.slot == "motherboard" and p.specs["socket"] != cur_sock and int(p.specs.get("board_class") or 0) >= 2
    )

    fixed = recommender.fix_build(
        base_build,
        edited={"motherboard": other_mobo},
        req=req,
        catalogue=cat_a,
        max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME,
    )
    assert fixed.status == "optimal" and fixed.build is not None
    assert fixed.build.shop == "shop_a"
    assert fixed.build.storage_mode == "ssd_hdd" and "hdd" in fixed.build.parts
    assert fixed.build.parts["motherboard"].part_id == other_mobo.part_id
    assert all(r.status in ("pass", "warning") for r in rules.check_build(fixed.build))
    assert any("cpu changed" in c and "R1" in c for c in fixed.changes)

    # Cross-shop edit must raise ValueError
    mobo_b = next(p for p in sample_cats["shop_b"] if p.slot == "motherboard")
    with pytest.raises(ValueError, match="cannot mix shops"):
        recommender.fix_build(base_build, {"motherboard": mobo_b}, req, cat_a)


def test_ssd_only_fallback_labelled_and_never_presented_as_mixed(sample_cats) -> None:
    # Remove all cases with verified 3.5" bays from both shops -> ssd_hdd infeasible, ssd_only feasible
    no_35 = {
        shop: [
            p for p in cat
            if not (p.slot == "case" and p.specs.get("drive_bays_3_5") is not None and int(p.specs["drive_bays_3_5"]) >= 1)
        ]
        for shop, cat in sample_cats.items()
    }
    req_mixed = Request(uses=("office",), resolution=None, budget_lkr=250000, storage_mode="ssd_hdd")
    rec_mixed = recommender.recommend(req_mixed, no_35, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    assert rec_mixed.chosen_shop is None  # ssd_hdd truly infeasible

    fb = recommender.ssd_only_fallback(req_mixed, no_35, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    assert fb is not None and fb.build is not None
    assert fb.build.storage_mode == "ssd_only"
    assert "hdd" not in fb.build.parts
    assert any("SSD-only fallback" in c for c in fb.changes)
    assert all(r.status in ("pass", "warning") for r in rules.check_build(fb.build))

    # Already ssd_only -> returns None
    req_ssd = Request(uses=("office",), resolution=None, budget_lkr=250000, storage_mode="ssd_only")
    assert recommender.ssd_only_fallback(req_ssd, no_35) is None
