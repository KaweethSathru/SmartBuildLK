"""Unit and live real-catalogue tests for the Gaming RAM target and the shared RAM credit curve."""
from __future__ import annotations

import pytest

from src import config, data_loader, explain, optimizer, recommender, scoring
from src.models import Request


# ---------------------------------------------------------------------------
# 1. Unit tests for scoring.ram_target_for_request and suitability(..., req=...)
# ---------------------------------------------------------------------------
def test_ram_target_for_request_rules() -> None:
    # The target never depends on the budget (a moving target lowered scores for bigger budgets)
    assert scoring.ram_target_for_request(Request(("gaming",), "1080p", 350000)) == 32
    assert scoring.ram_target_for_request(Request(("gaming",), "1080p", 449999)) == 32
    assert scoring.ram_target_for_request(Request(("gaming",), "1080p", 450000)) == 32
    assert scoring.ram_target_for_request(Request(("gaming",), "1080p", 650000)) == 32
    # 1440p and 4K Gaming -> always 32 GB (ceiling, never 64 GB in gaming suitability)
    assert scoring.ram_target_for_request(Request(("gaming",), "1440p", 350000)) == 32
    assert scoring.ram_target_for_request(Request(("gaming",), "1440p", 875000)) == 32
    assert scoring.ram_target_for_request(Request(("gaming",), "4K", 1200000)) == 32
    # Non-gaming uses keep exact USE_PROFILES base targets
    assert scoring.ram_target_for_request(Request(("office",), None, 600000)) == 16
    assert scoring.ram_target_for_request(Request(("education",), None, 600000)) == 16
    assert scoring.ram_target_for_request(Request(("general",), None, 600000)) == 16
    assert scoring.ram_target_for_request(Request(("video_editing",), None, 400000)) == 32
    assert scoring.ram_target_for_request(Request(("programming",), None, 400000)) == 32
    # Backwards-compatible targets_for(uses) unchanged
    assert scoring.targets_for(("gaming",)) == (16, 1000)


def test_ram_credit_curve_values_and_shape() -> None:
    # 32 GB target: 8 GB earns nothing, 16 GB most of the credit, nothing extra above the target
    assert [scoring.ram_credit(gb, 32) for gb in (4, 8, 16, 24, 32, 64)] == pytest.approx([0.0, 0.0, 0.65, 0.825, 1.0, 1.0])
    # 16 GB target (office, education, general): plain ratio, unchanged
    assert [scoring.ram_credit(gb, 16) for gb in (4, 8, 16, 32)] == pytest.approx([0.25, 0.5, 1.0, 1.0])
    # Every RAM target in use has a curve that ends at full credit on the target
    targets = {p["ram_target_gb"] for p in config.USE_PROFILES.values()} | {config.GAMING_HIGH_RES_RAM_TARGET_GB}
    for target in targets:
        assert config.RAM_CREDIT_CURVES[target][-1] == (target, 1.0)


def test_suitability_req_matches_optimizer_and_preserves_backwards_compat() -> None:
    cat_b = data_loader.load_catalogue("shop_b", "real")
    req_1440 = Request(("gaming",), "1440p", 875000, style="best_performance")
    res = optimizer.solve(req_1440, cat_b, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    assert res.status == "optimal" and res.build is not None and res.suitability is not None

    # Optimizer's reported suitability matches scoring.suitability(..., req=req)
    assert res.suitability == pytest.approx(scoring.suitability(res.build, req_1440.uses, req=req_1440), abs=1e-6)

    # On a 16 GB build at 1440p, req=req_1440 scores 0.035 lower than req=None (0.65 vs 1.0 on 0.10 RAM weight)
    ram_16 = next(p for p in cat_b if p.slot == "ram" and p.specs["ddr_generation"] == "DDR5" and p.specs["capacity_gb"] == 16)
    b16 = type(res.build)(shop=res.build.shop, storage_mode=res.build.storage_mode, parts={**res.build.parts, "ram": ram_16})
    s_base = scoring.suitability(b16, req_1440.uses)
    s_req = scoring.suitability(b16, req_1440.uses, req=req_1440)
    assert s_base - s_req == pytest.approx(0.035, abs=1e-6)


# ---------------------------------------------------------------------------
# 2. Live real-catalogue integration tests
# ---------------------------------------------------------------------------
def test_real_1440p_and_4k_builds_700k_875k_1m_select_32gb_ddr5() -> None:
    """LKR 700k, 875k, and 1,000k real 1440p/4K Gaming builds select 32 GB DDR5 with consistent explanations."""
    cats = {
        "shop_a": data_loader.load_catalogue("shop_a", "real"),
        "shop_b": data_loader.load_catalogue("shop_b", "real"),
    }
    cases = [
        Request(("gaming",), "1440p", 700000, style="best_performance"),
        Request(("gaming",), "1440p", 875000, style="best_performance"),
        Request(("gaming",), "1440p", 1000000, style="best_performance"),
        Request(("gaming",), "4K", 875000, style="best_performance"),
        Request(("gaming",), "4K", 1000000, style="best_performance"),
    ]
    for req in cases:
        rec = recommender.recommend(req, cats, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
        assert rec.chosen_shop is not None
        build = rec.results_by_shop[rec.chosen_shop].build
        assert build is not None
        ram = build.parts["ram"]
        assert ram.specs["capacity_gb"] == 32, f"Expected 32 GB at {req.resolution} LKR {req.budget_lkr:,}, got {ram.name}"
        assert ram.specs["ddr_generation"] == "DDR5"
        assert all(r.status in ("pass", "warning") for r in rec.rules_by_shop[rec.chosen_shop])

        text = "\n".join(explain.explain(rec))
        assert "Memory target was raised to 32 GB" in text
        assert f"LKR {ram.price_lkr:,}" in text

    # Determinism check on 1440p 1,000k
    req_det = Request(("gaming",), "1440p", 1000000, style="best_performance")
    r1 = recommender.recommend(req_det, cats, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    r2 = recommender.recommend(req_det, cats, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    assert r1.chosen_shop == r2.chosen_shop
    assert {s: p.part_id for s, p in r1.results_by_shop[r1.chosen_shop].build.parts.items()} == {  # type: ignore[union-attr]
        s: p.part_id for s, p in r2.results_by_shop[r2.chosen_shop].build.parts.items()  # type: ignore[union-attr]
    }


def test_real_tight_450k_525k_builds_preserve_cpu_gpu_on_16gb() -> None:
    """Tight LKR 450k-525k Gaming builds stay on 16 GB (never 8 GB, never 32 GB) and explain the trade-off."""
    cats = {
        "shop_a": data_loader.load_catalogue("shop_a", "real"),
        "shop_b": data_loader.load_catalogue("shop_b", "real"),
    }
    for budget in (450000, 475000, 525000):
        req = Request(("gaming",), "1080p", budget, style="best_performance")
        rec = recommender.recommend(req, cats, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
        assert rec.chosen_shop is not None
        build = rec.results_by_shop[rec.chosen_shop].build
        assert build is not None
        assert build.parts["ram"].specs["capacity_gb"] == 16
        text = "\n".join(explain.explain(rec))
        assert "Memory target was raised to 32 GB" in text
        assert "prioritise processor and graphics card performance" in text


def test_real_4k_1m_and_1_5m_keep_32gb_without_gpu_downgrade() -> None:
    """Snapshot-1 regression: 4K best_performance at LKR 1M keeps RTX 5070 + 32 GB and at LKR 1.5M keeps RTX 5080 + 32 GB."""
    s1_dir = config.active_processed_dir(config.DEFAULT_SNAPSHOT_ID)
    cats = {
        "shop_a": data_loader.load_catalogue_from_path(s1_dir / "catalogue_shop_a.csv"),
        "shop_b": data_loader.load_catalogue_from_path(s1_dir / "catalogue_shop_b.csv"),
    }
    req_1m = Request(("gaming",), "4K", 1000000, style="best_performance")
    rec_1m = recommender.recommend(req_1m, cats, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    assert rec_1m.chosen_shop is not None
    b_1m = rec_1m.results_by_shop[rec_1m.chosen_shop].build
    assert b_1m is not None
    assert "5070" in b_1m.parts["gpu"].name.upper()
    assert b_1m.parts["ram"].specs["capacity_gb"] == 32

    req_15m = Request(("gaming",), "4K", 1500000, style="best_performance")
    rec_15m = recommender.recommend(req_15m, cats, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    assert rec_15m.chosen_shop is not None
    b_15m = rec_15m.results_by_shop[rec_15m.chosen_shop].build
    assert b_15m is not None
    assert "5080" in b_15m.parts["gpu"].name.upper()
    assert "9800X3D" in b_15m.parts["cpu"].name.upper()
    assert b_15m.parts["ram"].specs["capacity_gb"] == 32
